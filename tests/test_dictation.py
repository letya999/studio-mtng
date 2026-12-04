import ctypes
from hashlib import sha256
from pathlib import Path

import numpy as np

from local_whisper_studio.desktop import dictation_stream
from local_whisper_studio.desktop.dictation_input import DictationInput, FocusedField, WindowsInput
from local_whisper_studio.desktop.dictation_models import Artifact, DictationModel
from local_whisper_studio.desktop.dictation_stream import transcript


def test_dictation_model_download_verifies_pinned_artifacts(tmp_path, monkeypatch):
    data = b"model"
    artifact = Artifact("encoder.onnx", len(data), sha256(data).hexdigest())
    model = DictationModel(
        "Streaming", "int8", "owner/model", "pinned", "export", {"encoder": artifact}
    )
    requests = []

    def download(
        repo: str,
        name: str,
        *,
        subfolder: str,
        revision: str,
        local_dir: Path,
        force_download: bool,
    ):
        requests.append((repo, name, subfolder, revision, force_download))
        target = local_dir / subfolder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    monkeypatch.setattr("huggingface_hub.hf_hub_download", download)
    path = tmp_path / "models"
    assert not model.ready(path)
    model.install(path)
    model.install(path)
    assert model.ready(path)
    assert requests == [("owner/model", "encoder.onnx", "export", "pinned", False)]
    (path / artifact.name).write_bytes(b"wrong")
    model.install(path)
    assert requests[-1] == ("owner/model", "encoder.onnx", "export", "pinned", True)
    assert artifact.verified(path / artifact.name)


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
    _, cancelled = next(requests)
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
    assert [command["method"] for command, _ in requests] == ["cancel"]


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


def test_notepad_native_edit_requires_an_enabled_writable_field(monkeypatch):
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
    monkeypatch.setattr(backend, "window_class", lambda window: "RichEditD2DPT")
    monkeypatch.setattr(backend, "native_focus", lambda: (20, 40))
    assert backend.focused_field() == FocusedField(20, 40, (40,))
    for rejected_style in (0, 0x50000800, 0x50000020):
        backend.user32.style = rejected_style
        assert backend.focused_field() is None
    backend.user32.style = 0x50000000
    backend.user32.enabled = False
    assert backend.focused_field() is None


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
    assert frames_by_phrase[0] == [3200]
    assert phrases.feed(quiet) == ("Первая", 0)
    assert phrases.feed(quiet) == ("Первая", 0)
    assert phrases.feed(quiet) == ("Первая.", len("Первая."))
    assert phrases.feed(speech) == ("Первая. Вторая", len("Первая."))
    assert frames_by_phrase[1] == [3200]
    assert phrases.finish() == "Первая. Вторая."
