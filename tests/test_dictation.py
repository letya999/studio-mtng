import ctypes
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from local_whisper_studio.desktop import dictation_models, dictation_stream
from local_whisper_studio.desktop.dictation_input import (
    DictationGlossary,
    DictationInput,
    FocusedField,
    WindowsInput,
    dictation_terms,
)
from local_whisper_studio.desktop.dictation_models import (
    MANIFEST,
    DictationModel,
    catalog,
    import_package,
    refresh_packages,
)
from local_whisper_studio.desktop.dictation_stream import Recognition, transcript
from local_whisper_studio.desktop.windows_clipboard import WindowsClipboard


def model_fixture(version: str = "1") -> DictationModel:
    names = {"frontend": "frontend.onnx", "encoder": "encoder.onnx", "decoder": "decoder.onnx",
             "joint": "joint.onnx", "config": "config.json", "tokens": "tokens.txt"}
    return DictationModel.model_validate({
        "id": "streaming-test", "version": version, "label": "Streaming test",
        "adapter": "gigaam-rnnt-streaming", "languages": ["ru", "en"], "quantization": "int8",
        "repo": "owner/model", "revision": "1" * 40, "subfolder": "export",
        "artifacts": {
            key: {"name": name, "bytes": len(name), "sha256": sha256(name.encode()).hexdigest()}
            for key, name in names.items()
        },
    })


def test_dictation_model_download_verifies_pinned_artifacts(tmp_path, monkeypatch):
    model = model_fixture()
    artifact = model.artifacts["encoder"]
    requests = []

    def download(
        repo: str,
        name: str,
        *,
        subfolder: str,
        revision: str,
        local_dir: Path,
        token: bool,
    ):
        requests.append((repo, name, subfolder, revision, token))
        target = local_dir / subfolder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(name.encode())
        return target

    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    monkeypatch.setattr(dictation_models, "validate_cpu", lambda *_: None)
    path = tmp_path / "models"
    assert not model.ready(path)
    model.install(path)
    model.install(path)
    assert model.ready(path)
    assert requests == [
        ("owner/model", file.name, "export", "1" * 40, False) for file in model.artifacts.values()
    ]
    (path / artifact.name).write_bytes(b"wrong")
    model.install(path)
    assert artifact.verified(path / artifact.name)


def test_catalog_keeps_verified_version_if_next_package_cannot_load(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    models = tmp_path / "models"

    def prepare(version):
        model = model_fixture(version)
        (source / MANIFEST).write_text(model.model_dump_json(), encoding="utf-8")
        for file in model.artifacts.values():
            (source / file.name).write_bytes(file.name.encode())

    def validate(model, stage):
        assert model.ready(stage)
        if model.version == "2":
            raise ValueError("Not compatible with the CPU")

    monkeypatch.setattr("local_whisper_studio.desktop.dictation_models.validate_cpu", validate)
    prepare("1")
    key = import_package(models, folder=str(source))
    prepare("2")
    with pytest.raises(ValueError, match="compatible with the CPU"):
        import_package(models, folder=str(source))
    assert catalog(models)[key].version == "1"
    assert "streaming-test--2" not in catalog(models)
    (source / "encoder.onnx").write_bytes(b"encoder.xxx")
    with pytest.raises(ValueError, match="Missing or invalid package file"):
        import_package(models, folder=str(source))


def test_catalog_refresh_lists_new_version_without_installing(tmp_path, monkeypatch):
    url = "https://public.example.test/studio-model.json"
    installed = tmp_path / "imported" / "streaming-test--1"
    installed.mkdir(parents=True)
    (installed / MANIFEST).write_text(model_fixture().model_dump_json(), encoding="utf-8")
    (installed / dictation_models.ORIGIN).write_text(url, encoding="utf-8")
    monkeypatch.setattr(dictation_models, "fetch_manifest", lambda _: model_fixture("2"))
    refresh_packages(tmp_path)
    rows = catalog(tmp_path)
    assert rows["streaming-test--1"].version == "1"
    assert rows["streaming-test--2"].version == "2"
    assert not (tmp_path / "imported" / "streaming-test--2").exists()


def test_stream_text_keeps_the_partially_decoded_utf8_character_until_its_next_token():
    vocab = {0: "▁Голос", 1: "▁", 2: "<0xD0>", 3: "<0xAF>", 4: "."}
    assert transcript([0, 1, 2], vocab) == "Голос"
    assert transcript([0, 1, 2, 3, 4], vocab) == "Голос Я."


def test_live_dictation_inserts_only_confirmed_words_and_resumes_only_in_the_original_field():
    original = FocusedField(20, 40, (12, 100))

    class Input:
        active = original
        writes: list[tuple[str, FocusedField]] = []

        def focused_field(self):
            return self.active

        def insert(self, text, target, cancelled):
            if self.active != target or cancelled():
                return "paused"
            self.writes.append((text, target))
            return "ready"

    backend = Input()
    session = DictationInput(backend)
    assert session.update("Первая фра") == {
        "confirmed": "Первая",
        "draft": " фра",
        "target": "ready",
    }
    backend.active = FocusedField(20, 40, (12, 101))
    assert session.update("Первая фраза готова")["target"] == "paused"
    assert backend.writes == [("Первая", original)]
    backend.active = original
    assert session.update("Первая фраза готова")["target"] == "ready"
    assert session.update("Первая фраза готова.", final=True)["draft"] == ""
    assert backend.writes == [("Первая", original), (" фраза", original), (" готова.", original)]

    continued = DictationInput(backend, previous_target=original)
    assert continued.update("Вторая часть.", final=True)["target"] == "ready"
    assert backend.writes[-1] == (" Вторая часть.", original)

    backend.active = FocusedField(20, 40, (12, 101))
    switched = DictationInput(backend, previous_target=original)
    assert switched.update("Здесь другая фраза.", final=True)["target"] == "ready"
    assert backend.writes[-1] == ("Здесь другая фраза.", backend.active)


def test_cancel_interrupts_insertion_while_the_worker_is_busy(monkeypatch):
    from threading import Event

    from local_whisper_studio.desktop.dictation_stream import dictation_requests

    release = Event()
    field = FocusedField(20, 40, (12, 100))

    def commands():
        yield '{"id":1,"method":"pin"}'
        assert release.wait(3)
        yield '{"id":2,"method":"cancel"}'

    monkeypatch.setattr("sys.stdin", commands())
    requests = dictation_requests()
    _, cancelled, paused = next(requests)
    backend = WindowsInput.__new__(WindowsInput)

    class User32:
        def GetAsyncKeyState(self, key):
            return 0

        def GetClassNameW(self, window, name, length):
            name.value = "RichEditD2DPT"

        def SendMessageTimeoutW(self, *args):
            raise AssertionError("A cancelled session must not type into the original field")

    backend.user32 = User32()
    monkeypatch.setattr(backend, "native_focus", lambda: (field.window, field.focus))
    monkeypatch.setattr(backend, "focused_field", lambda: field)
    turn = DictationInput(backend, cancelled=cancelled.is_set)

    def slow_focus():
        release.set()
        assert cancelled.wait(3)
        return field

    monkeypatch.setattr(backend, "focused_field", slow_focus)
    assert turn.update("Последние слова.", final=True)["target"] == "paused"
    assert turn.sent == ""
    assert not paused.is_set()
    assert [command["method"] for command, _, _ in requests] == ["cancel"]


def test_slow_field_delivery_never_blocks_recognition_or_types_after_stop():
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from local_whisper_studio.desktop.dictation_input import StreamingDelivery

    entered = Event()
    release = Event()
    cancelled = Event()
    field = FocusedField(20, 40, (12, 100))
    writes = []

    class Input:
        def focused_field(self):
            return field

        def insert(self, text, target, should_cancel):
            entered.set()
            assert release.wait(3)
            if should_cancel():
                return "paused"
            writes.append(text)
            return "ready"

    with ThreadPoolExecutor(max_workers=1) as executor:
        delivery = StreamingDelivery(DictationInput(Input(), cancelled=cancelled.is_set), executor)
        try:
            delivery.update("Проверка диктовки")
            assert entered.wait(3)
            pending = delivery.pending
            assert delivery.update("Проверка диктовки в Блокноте")["confirmed"] == (
                "Проверка диктовки в"
            )
            assert delivery.pending is pending
            cancelled.set()
            assert delivery.update("Проверка диктовки в Блокноте.", final=True)["draft"] == ""
        finally:
            release.set()
    assert writes == []


def test_stop_delivery_pauses_streaming_without_cancelling_final_text(monkeypatch):
    from threading import Event

    release = Event()

    def commands():
        yield '{"id":1,"method":"pin"}'
        yield '{"id":2,"method":"stopDelivery"}'
        yield '{"id":3,"method":"finish"}'
        assert release.wait(3)

    monkeypatch.setattr("sys.stdin", commands())
    requests = dictation_stream.dictation_requests()
    try:
        _, cancelled, paused = next(requests)
        assert next(requests)[0]["method"] == "stopDelivery"
        assert paused.is_set()
        assert not cancelled.is_set()
        assert next(requests)[0]["method"] == "finish"
        assert not cancelled.is_set()
    finally:
        release.set()
        list(requests)


@pytest.mark.parametrize("state", ["original", "another", "cancelled", "draft"])
def test_finish_delivers_one_word_or_keeps_it_in_the_draft(state):
    from concurrent.futures import ThreadPoolExecutor

    from local_whisper_studio.desktop.dictation_input import StreamingDelivery

    original = FocusedField(20, 40, (12, 100))
    writes = []

    class Input:
        focused = original

        def focused_field(self):
            return self.focused

        def insert(self, text, target, cancelled):
            if self.focused != target or cancelled():
                return "paused"
            writes.append(text)
            return "ready"

    backend = Input()
    with ThreadPoolExecutor(max_workers=1) as executor:
        delivery = StreamingDelivery(
            DictationInput(backend, pin=state != "draft", cancelled=lambda: True), executor,
        )
        assert delivery.update("Проверка")["draft"] == "Проверка"
        if state == "another":
            backend.focused = FocusedField(20, 40, (12, 102))
        result = delivery.finish("Проверка.", lambda: state == "cancelled")
        assert result["confirmed"] == "Проверка."
        assert result["inserted"] is (state == "original")
        assert writes == (["Проверка."] if state == "original" else [])


@pytest.mark.parametrize("window_class", ["RichEditD2DPT", "Edit"])
def test_native_edit_requires_an_enabled_writable_field(monkeypatch, window_class):
    class User32:
        style = 0x50000000
        enabled = True

        def GetWindowLongW(self, window, index):
            assert (window, index) == (40, -16)
            return self.style

        def IsWindowEnabled(self, window):
            return self.enabled

    backend = WindowsInput.__new__(WindowsInput)
    backend.user32 = User32()
    monkeypatch.setattr(backend, "window_class", lambda window: window_class)
    monkeypatch.setattr(backend, "native_focus", lambda: (20, 40))
    assert backend.focused_field() == FocusedField(20, 40, (40,))
    for rejected_style in (0, 0x50000800, 0x50000020):
        backend.user32.style = rejected_style
        assert backend.focused_field() is None
    backend.user32.style = 0x50000000
    backend.user32.enabled = False
    assert backend.focused_field() is None


def test_windows_terminal_accepts_only_the_focused_console_pane(monkeypatch):
    import sys
    from types import SimpleNamespace

    host = SimpleNamespace(NativeWindowHandle=20, GetParentControl=lambda: None)
    bridge = SimpleNamespace(NativeWindowHandle=25, GetParentControl=lambda: host)
    control = SimpleNamespace(
        ControlType=1, ClassName="TermControl", Name="", HasKeyboardFocus=True, IsEnabled=True,
        IsPassword=False, GetRuntimeId=lambda: [42, 12, 4, 2],
        NativeWindowHandle=0, GetParentControl=lambda: bridge, AutomationId="",
    )
    read_only = SimpleNamespace(GetAttributeValue=lambda _: False)
    def pattern_value(pattern):
        if control.ClassName == "TermControl":
            raise AssertionError("Terminal recognition should not query document patterns")
        if pattern == 2:
            return SimpleNamespace(DocumentRange=read_only, GetSelection=lambda: [])
        return None

    control.GetPattern = pattern_value
    ui = SimpleNamespace(
        GetFocusedControl=lambda: control,
        ControlType=SimpleNamespace(TextControl=1, EditControl=2, DocumentControl=3),
        PatternId=SimpleNamespace(ValuePattern=1, TextPattern=2),
        TextAttributeId=SimpleNamespace(IsReadOnlyAttribute=1),
    )
    monkeypatch.setitem(sys.modules, "uiautomation", ui)
    monkeypatch.setitem(sys.modules, "comtypes", SimpleNamespace(COMError=OSError))
    backend = WindowsInput.__new__(WindowsInput)
    writes = []

    def send_input(count, inputs, _size):
        writes.extend((entry.value.keyboard.scan, entry.value.keyboard.flags) for entry in inputs)
        return count

    backend.user32 = SimpleNamespace(GetAsyncKeyState=lambda _key: 0, SendInput=send_input)
    monkeypatch.setattr(backend, "native_focus", lambda: (20, 40))
    monkeypatch.setattr(backend, "window_class", lambda _: "CASCADIA_HOSTING_WINDOW_CLASS")
    monkeypatch.setattr(backend, "window_app", lambda _: "WindowsTerminal.exe")
    target = backend.focused_field()
    assert target == FocusedField(20, 0, (42, 12, 4, 2), terminal=True)
    monkeypatch.setattr(backend, "native_focus", lambda: (20, 0))
    assert backend.focused_field() == target
    assert backend.insert("Я", target, lambda: False) == "ready"
    assert writes == [(ord("Я"), 4), (ord("Я"), 6)]
    host.NativeWindowHandle = 30
    assert backend.focused_field() is None
    host.NativeWindowHandle = 20
    control.GetRuntimeId = lambda: [42, 12, 5, 2]
    assert backend.focused_field() == FocusedField(20, 0, (42, 12, 5, 2), terminal=True)
    assert backend.insert("Я", target, lambda: False) == "paused"
    assert len(writes) == 2
    control.ClassName = "TextBlock"
    assert backend.focused_field() is None
    control.ClassName = "TermControl"
    monkeypatch.setattr(backend, "window_app", lambda _: "notepad.exe")
    assert backend.focused_field() is None
    control.ControlType = ui.ControlType.DocumentControl
    control.ClassName = "Text Area"
    control.AutomationId = "Text Area"
    monkeypatch.setattr(backend, "window_class", lambda _: "ConsoleWindowClass")
    assert backend.focused_field() == FocusedField(20, 0, (42, 12, 5, 2), terminal=True)
    control.AutomationId = "Find"
    assert backend.focused_field() is None
    monkeypatch.setattr(backend, "native_focus", lambda: (20, 40))
    control.ClassName = "xterm-helper-textarea"
    control.ControlType = ui.ControlType.EditControl
    monkeypatch.setattr(backend, "window_app", lambda _: "Code.exe")
    assert backend.focused_field().terminal_method == "ctrl-v"
    control.ClassName = "monaco-editor"
    assert not backend.focused_field().terminal
    control.ClassName = ""
    control.Name = "Terminal 1, PowerShell"
    assert backend.focused_field().terminal
    control.IsPassword = True
    assert backend.focused_field() is None


@pytest.mark.parametrize("switch_window", [False, True])
def test_dictation_waits_for_terminal_pane_only_in_original_window(monkeypatch, switch_window):
    from local_whisper_studio.desktop import dictation_input

    target = FocusedField(20, 0, (42, 12, 4, 2), terminal=True)
    new_target = FocusedField(30, 0, (42, 12, 5, 2), terminal=True)
    native = iter([(20, 0), (30, 50) if switch_window else (20, 40)])
    candidates = iter([None, new_target if switch_window else target])
    backend = WindowsInput.__new__(WindowsInput)
    monkeypatch.setattr(backend, "native_focus", lambda: next(native))
    monkeypatch.setattr(backend, "focused_field", lambda: next(candidates))
    monkeypatch.setattr(backend, "window_class", lambda _: "CASCADIA_HOSTING_WINDOW_CLASS")
    monkeypatch.setattr(dictation_input, "monotonic", lambda: 0)
    monkeypatch.setattr(dictation_input, "sleep", lambda _: None)

    captured = backend.capture_field((20, 0), lambda: False)

    if switch_window:
        assert captured is None
        assert next(candidates) == new_target
    else:
        assert captured == target


def test_editability_follows_the_selection_in_a_mixed_document():
    from types import SimpleNamespace

    read_only = SimpleNamespace(GetAttributeValue=lambda _: True)
    writable = SimpleNamespace(GetAttributeValue=lambda _: False)
    selection = [writable]
    text = SimpleNamespace(DocumentRange=read_only, GetSelection=lambda: selection)
    ui = SimpleNamespace(
        ControlType=SimpleNamespace(EditControl=1, DocumentControl=2),
        PatternId=SimpleNamespace(ValuePattern=1, TextPattern=2),
        TextAttributeId=SimpleNamespace(IsReadOnlyAttribute=1),
    )
    control = SimpleNamespace(
        ControlType=2, GetPattern=lambda pattern: text if pattern == 2 else None,
    )
    assert WindowsInput.editable_control(control, ui)
    selection.append(read_only)
    assert not WindowsInput.editable_control(control, ui)


@pytest.mark.parametrize("shortcut", ["ctrl-v", "ctrl-shift-v"])
def test_terminal_pastes_one_line_without_delivering_to_another_pane(shortcut):
    original = FocusedField(20, 40, (42, 12, 4, 2), terminal=True)
    other = FocusedField(20, 40, (42, 12, 5, 2), terminal=True)
    pasted = []

    class Terminal:
        active = original

        def focused_field(self):
            return self.active

        def paste(self, text, target, cancelled, method):
            if self.active != target or cancelled():
                return "paused"
            pasted.append((method, text))
            return "ready"

    backend = Terminal()
    turn = DictationInput(backend, method=shortcut)
    assert turn.deliver("Тест\r\nnext\x1b") == "ready"
    assert pasted == [(shortcut, "Тест  next ")]
    backend.active = other
    assert turn.deliver("Тест\r\nnext\x1b again") == "paused"
    assert len(pasted) == 1


def test_windows_terminal_dictates_unicode_without_accessing_the_clipboard():
    original = FocusedField(20, 40, (42, 12, 4, 2), terminal=True)
    written = []

    class Terminal:
        active = original

        def focused_field(self):
            return self.active

        def insert(self, text, target, cancelled):
            if self.active != target or cancelled():
                return "paused"
            written.append(text)
            return "ready"

        def paste(self, *_args):
            pytest.fail("Direct dictation should work even if the clipboard contains a screenshot")

    backend = Terminal()
    turn = DictationInput(backend)
    assert turn.deliver("Проверка\nCLI\x1b") == "ready"
    assert turn.deliver("Проверка\nCLI\x1b ещё") == "ready"
    backend.active = FocusedField(20, 40, (42, 12, 5, 2), terminal=True)
    assert turn.deliver("Проверка\nCLI\x1b ещё слово") == "paused"
    assert written == ["Проверка CLI ", " ещё"]


def test_notepad_rich_edit_inserts_directly_and_never_retries_an_uncertain_write(monkeypatch):
    field = FocusedField(20, 40, (12, 100))
    writes = []

    class User32:
        def GetAsyncKeyState(self, key):
            return 0

        def GetClassNameW(self, window, name, length):
            name.value = "RichEditD2DPT"

        def SendMessageTimeoutW(self, window, message, undo, address, flags, timeout, result):
            writes.append((window, message, undo, ctypes.wstring_at(address)))
            return len(writes) == 1

        def SendInput(self, *args):
            raise AssertionError("A Rich Edit delivery must not be retried as keystrokes")

    backend = WindowsInput.__new__(WindowsInput)
    backend.user32 = User32()
    monkeypatch.setattr(backend, "native_focus", lambda: (field.window, field.focus))
    monkeypatch.setattr(backend, "focused_field", lambda: field)
    turn = DictationInput(backend)
    assert turn.update("Первая.", final=True)["target"] == "ready"
    assert turn.update("Первая. Вторая.", final=True)["target"] == "blocked"
    assert turn.update("Первая. Вторая.", final=True)["target"] == "blocked"
    assert writes == [(40, 0x00C2, 1, "Первая."), (40, 0x00C2, 1, " Вторая.")]


def test_pause_confirms_last_word_and_next_phrase_gets_a_fresh_decoder(monkeypatch):
    frames_by_phrase = []

    class FakeStream:
        def __init__(self, model):
            self.number = len(frames_by_phrase)
            frames_by_phrase.append([])

        def feed(self, frames):
            frames_by_phrase[self.number].append(len(frames))
            return ("Первая", "Вторая")[self.number]

        def finish(self):
            return ("Первая.", "Вторая.")[self.number]

    monkeypatch.setattr(dictation_stream, "Stream", FakeStream)
    phrases = dictation_stream.Utterances(None)
    quiet = np.zeros(3200, dtype=np.float32)
    speech = np.full(3200, 0.06, dtype=np.float32)
    for _ in range(4):
        assert phrases.feed(quiet) == ("", 0)
    assert phrases.feed(speech) == ("Первая", 0)
    assert frames_by_phrase[0] == [9600]
    assert phrases.feed(quiet) == ("Первая", 0)
    assert phrases.feed(quiet) == ("Первая", 0)
    assert phrases.feed(quiet) == ("Первая.", len("Первая."))
    assert phrases.feed(speech) == ("Первая. Вторая", len("Первая."))
    assert frames_by_phrase[1] == [4800]
    assert phrases.finish() == "Первая. Вторая."


def test_auto_language_selects_only_when_both_passes_agree(monkeypatch):
    class Decoder:
        def __init__(self, model):
            self.model = model

        def feed(self, samples):
            return self.model, len(samples)

    monkeypatch.setattr(dictation_stream, "Utterances", Decoder)
    samples = np.full(56_000, 0.05, dtype=np.float32)
    for results, expected in [(["en", "ru"], "ru"), (["en", "en"], "en")]:
        codes = iter(results)
        recognition = Recognition(
            "ru", "ru", ["ru", "en"], lambda _, codes=codes: next(codes), lambda x: x,
        )
        assert recognition.feed(samples[:24_000]) == ("", 0)
        assert recognition.feed(samples[24_000:]) == (expected, len(samples))
        assert recognition.language == expected


@pytest.mark.parametrize("user_copies", [False, True])
def test_paste_restores_all_formats_only_if_user_did_not_copy_again(monkeypatch, user_copies):
    original = {13: b"original", 0xC001: b"formatted text"}
    current = original.copy()
    sequence = 1
    owner = 0
    changed = False

    class User32:
        def CreateWindowExW(self, *_):
            return 1

        def DestroyWindow(self, *_):
            return True

        def OpenClipboard(self, *_):
            return True

        def CloseClipboard(self):
            nonlocal sequence, changed
            if changed:
                sequence += 1
                changed = False
            return True

        def GetClipboardSequenceNumber(self):
            return sequence

        def GetClipboardOwner(self):
            return owner

    board = WindowsClipboard.__new__(WindowsClipboard)
    board.user32 = User32()
    board.snapshot = lambda: list(current.items())
    board.allocate = dict
    board.free = lambda _: None

    def replace(contents):
        nonlocal owner, current, changed
        owner = 1
        changed = True
        current = contents.copy()
        contents.clear()

    board.replace = replace
    monkeypatch.setattr("local_whisper_studio.desktop.windows_clipboard.sleep", lambda _: None)

    def deliver(unchanged):
        nonlocal owner, sequence
        assert unchanged()
        assert current == {13: "spoken\0".encode("utf-16-le")}
        if user_copies:
            replace({13: b"new clipboard"})
            owner = 2
            sequence += 1
        return "ready"

    assert board.paste("spoken", deliver) == "ready"
    assert current == ({13: b"new clipboard"} if user_copies else original)
def test_dictionary_holds_a_partially_recognized_term_before_insertion():
    rules = dictation_terms("ю ай = UI\nстудия митинг = Studio Meeting\nартьом = Артём")
    glossary = DictationGlossary(rules)
    assert glossary.split("Проверим студия ми", False, 0) == ("Проверим ", "студия ми")
    assert glossary.split("Проверим студия митинг", False, 0) == ("Проверим ", "Studio Meeting")
    assert glossary.split("Проверим студия митинг сегодня", False, 0) == (
        "Проверим Studio Meeting", " сегодня",
    )
    assert glossary.split("Ю ай от артьом", True, 0) == ("UI от Артём", "")
