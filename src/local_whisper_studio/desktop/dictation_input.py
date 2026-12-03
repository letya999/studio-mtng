from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass
from ntpath import basename
from typing import Protocol


@dataclass(frozen=True)
class FocusedField:
    window: int
    focus: int
    element: tuple[int, ...]


class InputBackend(Protocol):
    def focused_field(self) -> FocusedField | None: ...
    def insert(self, text: str, target: FocusedField) -> str: ...


class DictationInput:
    def __init__(
        self,
        backend: InputBackend | None,
        pin: bool = True,
        previous_target: FocusedField | None = None,
    ):
        self.backend = backend
        self.target = backend.focused_field() if backend and pin else None
        self.separator = " " if self.target is not None and self.target == previous_target else ""
        self.written = ""
        self.blocked = False

    @property
    def sent(self) -> str:
        return self.separator + self.written if self.written else ""

    def update(self, text: str, *, final: bool = False, stable: int = 0) -> dict:
        # Keep the last word in the widget while the model can still extend it.
        boundary = len(text) if final else max(stable, text.rfind(" "))
        confirmed, draft = text[:boundary], text[boundary:]
        return {"confirmed": confirmed, "draft": draft, "target": self.deliver(confirmed)}

    def deliver(self, confirmed: str) -> str:
        if self.backend is None:
            return "unsupported"
        if self.target is None:
            return "noField"
        if self.blocked or not confirmed.startswith(self.written):
            self.blocked = True
            return "blocked"
        if self.backend.focused_field() != self.target:
            return "paused"
        delta = confirmed[len(self.written) :]
        if not delta:
            return "ready"
        chunk = delta if self.written else self.separator + delta
        status = self.backend.insert(chunk, self.target)
        if status == "ready":
            self.written = confirmed
        if status == "blocked":
            self.blocked = True  # Partial SendInput success may have entered text. Never retry it.
        return status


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
        if not info.focus or info.flags & 0x1E:
            return None
        return window, info.focus

    def focused_field(self) -> FocusedField | None:
        import uiautomation as ui
        from comtypes import COMError

        native = self.native_focus()
        if native is None:
            return None
        try:
            control = ui.GetFocusedControl()
            if (
                not control
                or not control.HasKeyboardFocus
                or not control.IsEnabled
                or control.IsPassword
                or control.ControlType
                not in (ui.ControlType.EditControl, ui.ControlType.DocumentControl)
            ):
                return None
            value = control.GetPattern(ui.PatternId.ValuePattern)
            if value is not None:
                if value.IsReadOnly:
                    return None
            else:
                text = control.GetPattern(ui.PatternId.TextPattern)
                if (
                    not text
                    or text.DocumentRange.GetAttributeValue(ui.TextAttributeId.IsReadOnlyAttribute)
                    is not False
                ):
                    return None
            element = tuple(control.GetRuntimeId())
            if element and self.native_focus() == native:
                return FocusedField(*native, element)
        except (COMError, OSError):
            pass
        return None

    def insert(self, text: str, target: FocusedField) -> str:
        if "\0" in text:
            return "blocked"
        if self.native_focus() != (target.window, target.focus):
            return "paused"
        if any(
            self.user32.GetAsyncKeyState(key) & 0x8000 for key in (0x10, 0x11, 0x12, 0x5B, 0x5C)
        ):
            return "paused"
        class_name = ctypes.create_unicode_buffer(64)
        self.user32.GetClassNameW(target.focus, class_name, len(class_name))
        if class_name.value == "RichEditD2DPT":
            # Notepad can drop VK_PACKET keystrokes after its Find bar closes.
            buffer = ctypes.create_unicode_buffer(text)
            result = ctypes.c_size_t()
            if self.focused_field() != target:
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
        if self.focused_field() != target:
            return "paused"
        sent = self.user32.SendInput(len(inputs), inputs, ctypes.sizeof(Input))
        return "ready" if sent == len(inputs) else "blocked"


def windows_input() -> WindowsInput | None:
    return WindowsInput() if sys.platform == "win32" else None
