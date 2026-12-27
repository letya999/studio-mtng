from __future__ import annotations

import ctypes
import json
import re
import sys
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from ctypes import wintypes
from dataclasses import dataclass
from ntpath import basename
from threading import Event
from time import monotonic, sleep
from typing import Protocol


@dataclass(frozen=True)
class FocusedField:
    window: int
    focus: int
    element: tuple[int, ...]
    terminal: bool = False
    terminal_method: str = "direct"


class InputBackend(Protocol):
    def focused_field(self) -> FocusedField | None: ...
    def insert(self, text: str, target: FocusedField, cancelled: Callable[[], bool]) -> str: ...
    def paste(
        self, text: str, target: FocusedField, cancelled: Callable[[], bool], method: str,
    ) -> str: ...


class DictationInput:
    def __init__(
        self,
        backend: InputBackend | None,
        pin: bool = True,
        previous_target: FocusedField | None = None,
        cancelled: Callable[[], bool] = lambda: False,
        method: str = "direct",
        target: FocusedField | None = None,
    ):
        self.backend = backend
        self.target = backend.focused_field() if backend and pin else target
        self.separator = " " if self.target is not None and self.target == previous_target else ""
        self.written = ""
        self.blocked = False
        self.cancelled = cancelled
        self.method = method
        self.checked_at = 0.0
        self.last_status = "ready"

    @property
    def sent(self) -> str:
        return self.separator + self.written if self.written else ""

    def update(self, text: str, *, final: bool = False, stable: int = 0) -> dict:
        confirmed, draft = partition_text(text, final, stable)
        return {"confirmed": confirmed, "draft": draft, "target": self.deliver(confirmed)}

    def deliver(self, confirmed: str, *, cancelled: Callable[[], bool] | None = None) -> str:
        cancelled = self.cancelled if cancelled is None else cancelled
        if self.backend is None:
            return "unsupported"
        if self.target is None:
            return "noField"
        if cancelled():
            return "paused"
        if self.blocked or not confirmed.startswith(self.written):
            self.blocked = True
            return "blocked"
        delta = confirmed[len(self.written) :]
        if not delta:
            if monotonic() - self.checked_at >= 0.35:
                focused = self.backend.focused_field() == self.target
                self.last_status = "ready" if focused else "paused"
                self.checked_at = monotonic()
            return self.last_status
        chunk = delta if self.written else self.separator + delta
        method = self.method
        if self.target.terminal:
            # Keep control characters and line breaks out of a shell's input buffer.
            chunk = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", chunk)
            if method == "direct":
                method = self.target.terminal_method
        status = (
            self.backend.insert(chunk, self.target, cancelled) if method == "direct"
            else self.backend.paste(chunk, self.target, cancelled, method)
        )
        self.last_status = status
        self.checked_at = monotonic()
        if status == "ready":
            self.written = confirmed
        if status == "blocked":
            self.blocked = True  # Partial SendInput success may have entered text. Never retry it.
        return status


def partition_text(text: str, final: bool, stable: int) -> tuple[str, str]:
    # Keep the last word in the widget while the model can still extend it.
    boundary = len(text) if final else max(stable, text.rfind(" "))
    return text[:boundary], text[boundary:]


def validate_languages(language: str, languages: list[str]) -> None:
    if not isinstance(language, str) or not re.fullmatch(r"(?:[a-z]{2,3}|auto)?", language):
        raise ValueError("Choose a valid dictation language.")
    if not isinstance(languages, list) or len(languages) > 12 or any(
        not isinstance(lang, str) or not re.fullmatch(r"[a-z]{2,3}", lang) for lang in languages
    ):
        raise ValueError("Use up to 12 two- or three-letter language codes.")


def dictation_terms(value: str) -> dict[str, str]:
    if not isinstance(value, str) or len(value) > 8000:
        raise ValueError("Use a dictionary of up to 8000 characters.")
    terms = {}
    for line in value.splitlines():
        if not line.strip():
            continue
        source, _, target = line.partition("=")
        source, target = source.strip(), target.strip()
        if not (0 < len(source) <= 80 and 0 < len(target) <= 80) or any(
            ord(character) < 32 for character in source + target
        ):
            raise ValueError("Write one recognized form = preferred spelling per line.")
        terms[source.casefold()] = target
    return terms


class DictationGlossary:
    def __init__(self, terms: dict[str, str]):
        self.terms = terms
        alternatives = sorted(terms, key=len, reverse=True)
        escaped = "|".join(map(re.escape, alternatives))
        self.pattern = (
            re.compile(rf"(?<!\w)(?:{escaped})(?!\w)", re.IGNORECASE) if escaped else None
        )
        self.longest = max(map(len, alternatives), default=0)

    def split(self, text: str, final: bool, stable: int) -> tuple[str, str]:
        confirmed, draft = partition_text(text, final, stable)
        if self.pattern is None:
            return confirmed, draft
        boundary = len(confirmed)
        # Hold an unfinished term until changing it cannot overwrite a committed insertion.
        for match in self.pattern.finditer(text, max(0, boundary - self.longest)):
            if match.start() < boundary < match.end():
                boundary = match.start()
                break
        if not final and boundary > stable:
            for match in re.compile(r"(?<!\w)\w").finditer(text, max(0, len(text) - self.longest)):
                start = match.start()
                suffix = text[start:].casefold()
                if stable <= start < boundary and any(key.startswith(suffix) for key in self.terms):
                    boundary = start
                    break

        def replace(match: re.Match) -> str:
            return self.terms.get(match[0].casefold(), match[0])

        return (self.pattern.sub(replace, text[:boundary]),
                self.pattern.sub(replace, text[boundary:]))


class StreamingDelivery:
    def __init__(self, insertion: DictationInput, executor: ThreadPoolExecutor):
        self.insertion = insertion
        self.executor = executor
        self.pending: Future[str] | None = None
        self.glossary = DictationGlossary({})
        self.status = (
            "ready" if insertion.target else "noField" if insertion.backend else "unsupported"
        )

    def update(self, text: str, *, final: bool = False, stable: int = 0) -> dict:
        confirmed, draft = self.glossary.split(text, final, stable)
        insertion = self.insertion
        if self.pending is not None and self.pending.done():
            try:
                self.status = self.pending.result()
            except Exception:
                self.status = "blocked"
                insertion.blocked = True
            self.pending = None
        if insertion.target and not insertion.cancelled() and not final and self.pending is None:
            # One Windows operation in flight. The next PCM update supplies the newest text.
            self.pending = self.executor.submit(insertion.deliver, confirmed)
        target = self.status
        if insertion.target and insertion.cancelled() and confirmed != insertion.written:
            target = "paused"
        return {"confirmed": confirmed, "draft": draft, "target": target,
                "inserted": bool(insertion.written)}

    def finish(self, text: str, cancelled: Callable[[], bool]) -> dict:
        result = self.update(text, final=True)
        insertion = self.insertion
        if insertion.target is None or cancelled():
            return result
        abandoned = Event()
        pending = self.pending

        def flush() -> str:
            if pending is not None and pending.exception() is not None:
                insertion.blocked = True
            return insertion.deliver(
                result["confirmed"], cancelled=lambda: abandoned.is_set() or cancelled(),
            )

        final = self.executor.submit(flush)
        try:
            result["target"] = final.result(timeout=0.85)
        except TimeoutError:
            abandoned.set()
            final.cancel()
            result["target"] = "paused"
        except Exception:
            result["target"] = "blocked"
        result["inserted"] = bool(insertion.written)
        return result


class GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("size", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("active", wintypes.HWND),
        ("focus", wintypes.HWND),
        ("capture", wintypes.HWND),
        ("menu", wintypes.HWND),
        ("move", wintypes.HWND),
        ("caret", wintypes.HWND),
        ("rect", wintypes.RECT),
    ]


class KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("virtual_key", wintypes.WORD),
        ("scan", wintypes.WORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.LONG),
        ("y", wintypes.LONG),
        ("data", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("extra", ctypes.c_size_t),
    ]


class InputValue(ctypes.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class Input(ctypes.Structure):
    _fields_ = [("kind", wintypes.DWORD), ("value", InputValue)]


class WindowsInput:
    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetGUIThreadInfo.argtypes = (wintypes.DWORD, ctypes.POINTER(GuiThreadInfo))
        self.user32.GetGUIThreadInfo.restype = wintypes.BOOL
        self.user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
        self.user32.GetAsyncKeyState.restype = ctypes.c_short
        self.user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
        self.user32.SendInput.restype = wintypes.UINT
        self.user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
        self.user32.GetClassNameW.restype = ctypes.c_int
        self.user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        self.user32.GetWindowLongW.restype = wintypes.LONG
        self.user32.IsWindowEnabled.argtypes = (wintypes.HWND,)
        self.user32.IsWindowEnabled.restype = wintypes.BOOL
        self.user32.SendMessageTimeoutW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
        )
        self.user32.SendMessageTimeoutW.restype = wintypes.LPARAM
        self.user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, wintypes.LPDWORD)
        self.user32.GetWindowThreadProcessId.restype = wintypes.DWORD
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        self.kernel32.OpenProcess.restype = wintypes.HANDLE
        self.kernel32.QueryFullProcessImageNameW.argtypes = (
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, wintypes.LPDWORD
        )
        self.kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        self.kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel32.CloseHandle.restype = wintypes.BOOL
        self.clipboard = None

    def window_app(self, window: int | None) -> str | None:
        pid = wintypes.DWORD()
        if not window or not self.user32.GetWindowThreadProcessId(window, ctypes.byref(pid)):
            return None
        process = self.kernel32.OpenProcess(0x1000, False, pid.value)
        if not process:
            return None
        try:
            path = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(path))
            if self.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
                return basename(path.value)
        finally:
            self.kernel32.CloseHandle(process)
        return None

    def native_focus(self) -> tuple[int, int] | None:
        window = self.user32.GetForegroundWindow()
        info = GuiThreadInfo(size=ctypes.sizeof(GuiThreadInfo))
        if not window or not self.user32.GetGUIThreadInfo(0, ctypes.byref(info)):
            return None
        if info.flags & 0x1E:
            return None
        return window, info.focus or 0

    def window_class(self, window: int) -> str:
        name = ctypes.create_unicode_buffer(64)
        self.user32.GetClassNameW(window, name, len(name))
        return name.value

    def capture_field(
        self, native: tuple[int, int], cancelled: Callable[[], bool],
    ) -> FocusedField | None:
        window, focus = native
        terminal = self.window_class(window) in {
            "CASCADIA_HOSTING_WINDOW_CLASS", "ConsoleWindowClass",
        }
        deadline = monotonic() + 0.3
        while not cancelled():
            current = self.native_focus()
            if current is None or current[0] != window or (not terminal and current != native):
                return None
            field = self.focused_field()
            if field and field.window == window and (field.focus == focus or not field.focus):
                return field if not cancelled() else None
            if not terminal or monotonic() >= deadline:
                return None
            sleep(0.03)
        return None

    def focused_field(self) -> FocusedField | None:
        native = self.native_focus()
        if native is None:
            return None
        window, focus = native
        if focus and self.window_class(focus).casefold() in {
            "edit", "richedit20w", "richedit50w", "richeditd2dpt",
        }:
            # This is a native edit window, so its HWND identifies the control.
            style = self.user32.GetWindowLongW(focus, -16)  # GWL_STYLE
            if not style or style & 0x0820:  # Read-only/password.
                return None
            if self.user32.IsWindowEnabled(focus) and self.native_focus() == native:
                return FocusedField(window, focus, (focus,))
            return None

        import uiautomation as ui
        from comtypes import COMError

        try:
            control = ui.GetFocusedControl()
            if (
                not control
                or not control.HasKeyboardFocus
                or not control.IsEnabled
                or control.IsPassword
            ):
                return None
            terminal_method = self.terminal_method(window, control, ui.ControlType)
            # These console panes are virtual UIA controls. Their host HWND can briefly be unset.
            virtual = terminal_method == "direct"
            if virtual and not self.belongs_to_window(control, window):
                return None
            if not focus and not virtual:
                return None
            if not terminal_method and not self.editable_control(control, ui):
                return None
            if terminal_method and control.ControlType == ui.ControlType.EditControl:
                value = control.GetPattern(ui.PatternId.ValuePattern)
                if value is not None and value.IsReadOnly:
                    return None
            element = tuple(control.GetRuntimeId())
            current = self.native_focus()
            if element and current and (current[0] == window if virtual else current == native):
                return FocusedField(
                    window, 0 if virtual else focus, element, bool(terminal_method),
                    terminal_method or "direct",
                )
        except (COMError, OSError):
            pass
        return None

    def terminal_method(self, window: int, control, types) -> str:
        if (control.ControlType == types.TextControl and control.ClassName == "TermControl"
                and self.window_class(window) == "CASCADIA_HOSTING_WINDOW_CLASS"
                and (self.window_app(window) or "").casefold() == "windowsterminal.exe"):
            return "direct"
        if (control.ControlType == types.DocumentControl and control.AutomationId == "Text Area"
                and self.window_class(window) == "ConsoleWindowClass"):
            return "direct"
        # Chromium may expose the accessible name without the textarea's CSS class.
        if (control.ControlType == types.EditControl
                and (control.ClassName == "xterm-helper-textarea"
                     or re.match(r"^(?:Terminal input\b|(?:Terminal|Терминал) \d+\b)",
                                 control.Name, re.IGNORECASE))
                and (self.window_app(window) or "").casefold() in {"code.exe", "codex.exe"}):
            return "ctrl-v"
        return ""

    @staticmethod
    def belongs_to_window(control, window: int) -> bool:
        for _ in range(12):
            if control is None:
                break
            if control.NativeWindowHandle == window:
                return True
            control = control.GetParentControl()
        return False

    @staticmethod
    def editable_control(control, ui) -> bool:
        if control.ControlType not in (ui.ControlType.EditControl, ui.ControlType.DocumentControl):
            return False
        value = control.GetPattern(ui.PatternId.ValuePattern)
        if value is not None:
            return not value.IsReadOnly
        text = control.GetPattern(ui.PatternId.TextPattern)
        if not text:
            return False
        attribute = ui.TextAttributeId.IsReadOnlyAttribute
        # A document can contain both protected text and writable fields.
        selection = text.GetSelection()
        if selection:
            return all(item.GetAttributeValue(attribute) is False for item in selection)
        document = text.DocumentRange
        return document is not None and document.GetAttributeValue(attribute) is False

    def insert(self, text: str, target: FocusedField, cancelled: Callable[[], bool]) -> str:
        if "\0" in text:
            return "blocked"
        native = self.native_focus()
        if not native or native[0] != target.window or (target.focus and native[1] != target.focus):
            return "paused"
        if any(
            self.user32.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12, 0x5B, 0x5C)
        ):
            return "paused"
        if self.window_class(target.focus) == "RichEditD2DPT":
            # Notepad can drop VK_PACKET keystrokes after its Find bar closes.
            buffer = ctypes.create_unicode_buffer(text)
            result = ctypes.c_size_t()
            if self.focused_field() != target or cancelled():
                return "paused"
            sent = self.user32.SendMessageTimeoutW(
                target.focus, 0x00C2, 1, ctypes.addressof(buffer), 0x22, 200, ctypes.byref(result)
            )
            return "ready" if sent else "blocked"
        units = text.encode("utf-16-le")
        inputs = (Input * len(units))()
        for i in range(0, len(units), 2):
            unit = int.from_bytes(units[i : i + 2], "little")
            inputs[i] = Input(1, InputValue(keyboard=KeyboardInput(0, unit, 4, 0, 0)))
            inputs[i + 1] = Input(1, InputValue(keyboard=KeyboardInput(0, unit, 6, 0, 0)))
        if self.focused_field() != target or cancelled():
            return "paused"
        sent = self.user32.SendInput(len(inputs), inputs, ctypes.sizeof(Input))
        return "ready" if sent == len(inputs) else "blocked"

    def paste(
        self, text: str, target: FocusedField, cancelled: Callable[[], bool], method: str,
    ) -> str:
        from .windows_clipboard import WindowsClipboard

        keys = {"ctrl-v": (0x11, 0x56), "ctrl-shift-v": (0x11, 0x10, 0x56),
                "shift-insert": (0x10, 0x2D)}[method]

        def focused() -> bool:
            return (
                not cancelled() and self.focused_field() == target and not cancelled()
                and not any(self.user32.GetAsyncKeyState(key) & 0x8000
                            for key in (0x10, 0x11, 0x12, 0x5B, 0x5C))
            )

        def deliver(clipboard_unchanged: Callable[[], bool]) -> str:
            events = [*(KeyboardInput(key, 0, int(key == 0x2D), 0, 0) for key in keys),
                      *(KeyboardInput(key, 0, 2 | int(key == 0x2D), 0, 0)
                        for key in reversed(keys))]
            inputs = (Input * len(events))(*(Input(1, InputValue(keyboard=key)) for key in events))
            if not focused() or not clipboard_unchanged() or cancelled():
                return "paused"
            sent = self.user32.SendInput(len(inputs), inputs, ctypes.sizeof(Input))
            if released := min(sent, len(inputs) - sent):
                releases = (Input * released)(*inputs[-released:])
                self.user32.SendInput(len(releases), releases, ctypes.sizeof(Input))
            return "ready" if sent == len(inputs) else "blocked"

        if "\0" in text or not focused():
            return "paused"
        if self.clipboard is None:
            self.clipboard = WindowsClipboard(self.user32)
        return self.clipboard.paste(text, deliver)


def windows_input() -> WindowsInput | None:
    return WindowsInput() if sys.platform == "win32" else None


def serve_shortcut() -> None:
    # Keep key release independent of model initialization and inference.
    backend = windows_input()
    for line in sys.stdin:
        request = {}
        try:
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("Invalid shortcut command.")
            request = message
            method = request["method"]
            if method == "watchRelease":
                key = request.get("args", {}).get("key")
                if backend is None or type(key) is not int or not 0x75 <= key <= 0x87:
                    raise ValueError("Choose a function key from F6 to F24.")
                expires = monotonic() + 120
                while backend.user32.GetAsyncKeyState(key) & 0x8000 and monotonic() < expires:
                    sleep(0.02)
            elif method != "ready":
                raise ValueError("Unknown shortcut command.")
            reply = {"id": request["id"], "result": None}
        except (KeyError, TypeError, ValueError) as error:
            reply = {"id": request.get("id"), "error": str(error)}
        print(json.dumps(reply), flush=True)
