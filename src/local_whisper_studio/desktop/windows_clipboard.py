from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import wintypes as w
from time import sleep


class WindowsClipboard:
    def __init__(self, user32):
        self.user32 = user32
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        for library, name, args, result in (
            (user32, "CreateWindowExW", (
                w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
            ), w.HWND),
            (user32, "DestroyWindow", (w.HWND,), w.BOOL),
            (user32, "OpenClipboard", (w.HWND,), w.BOOL),
            (user32, "CloseClipboard", (), w.BOOL),
            (user32, "EmptyClipboard", (), w.BOOL),
            (user32, "EnumClipboardFormats", (w.UINT,), w.UINT),
            (user32, "GetClipboardSequenceNumber", (), w.DWORD),
            (user32, "GetClipboardOwner", (), w.HWND),
            (user32, "GetClipboardData", (w.UINT,), w.HANDLE),
            (user32, "SetClipboardData", (w.UINT, w.HANDLE), w.HANDLE),
            (self.kernel32, "GlobalAlloc", (w.UINT, ctypes.c_size_t), w.HGLOBAL),
            (self.kernel32, "GlobalSize", (w.HGLOBAL,), ctypes.c_size_t),
            (self.kernel32, "GlobalLock", (w.HGLOBAL,), w.LPVOID),
            (self.kernel32, "GlobalUnlock", (w.HGLOBAL,), w.BOOL),
            (self.kernel32, "GlobalFree", (w.HGLOBAL,), w.HGLOBAL),
        ):
            function = getattr(library, name)
            function.argtypes, function.restype = args, result

    def snapshot(self) -> list[tuple[int, bytes]]:
        formats = []
        current = total = 0
        while True:
            ctypes.set_last_error(0)
            current = self.user32.EnumClipboardFormats(current)
            if not current:
                if ctypes.get_last_error():
                    raise OSError("The clipboard formats could not be read.")
                return formats
            if current in {2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E} or 0x200 <= current < 0xC000:
                raise ValueError("The current clipboard contains a format that cannot be restored.")
            handle = self.user32.GetClipboardData(current)
            size = self.kernel32.GlobalSize(handle) if handle else 0
            total += size
            if not size or total > 32 * 1024 * 1024:
                raise ValueError("The current clipboard contents cannot be safely restored.")
            address = self.kernel32.GlobalLock(handle)
            if not address:
                raise OSError("The clipboard could not be read.")
            try:
                formats.append((current, ctypes.string_at(address, size)))
            finally:
                self.kernel32.GlobalUnlock(handle)

    def allocate(self, formats: list[tuple[int, bytes]]) -> dict[int, int]:
        handles = {}
        try:
            for format_id, data in formats:
                handle = self.kernel32.GlobalAlloc(0x2, len(data))
                if not handle:
                    raise MemoryError("The clipboard could not be prepared.")
                handles[format_id] = handle
                address = self.kernel32.GlobalLock(handle)
                if not address:
                    raise OSError("The clipboard could not be prepared.")
                ctypes.memmove(address, data, len(data))
                self.kernel32.GlobalUnlock(handle)
            return handles
        except Exception:
            self.free(handles)
            raise

    def free(self, handles: dict[int, int]) -> None:
        for handle in handles.values():
            self.kernel32.GlobalFree(handle)

    def replace(self, handles: dict[int, int]) -> None:
        if not self.user32.EmptyClipboard():
            raise OSError("The clipboard is busy.")
        for format_id, handle in list(handles.items()):
            if self.user32.SetClipboardData(format_id, handle):
                del handles[format_id]
            else:
                raise OSError("The clipboard could not be updated.")

    def restore(
        self, owner: int, owns_clipboard: Callable[[], bool], before: dict[int, int],
    ) -> bool:
        for _ in range(8):
            if not owns_clipboard():
                return True
            if self.user32.OpenClipboard(owner):
                try:
                    if owns_clipboard():
                        self.replace(before)
                    return True
                finally:
                    self.user32.CloseClipboard()
            sleep(0.025)
        return False

    def paste(self, text: str, deliver: Callable[[Callable[[], bool]], str]) -> str:
        owner = self.user32.CreateWindowExW(
            0, "STATIC", None, 0, 0, 0, 0, 0, None, None, None, None,
        )
        if not owner:
            return "blocked"
        before, replacement = {}, {}
        try:
            if not self.user32.OpenClipboard(owner):
                return "paused"
            try:
                before = self.allocate(self.snapshot())
                replacement = self.allocate([(13, (text + "\0").encode("utf-16-le"))])
                try:
                    self.replace(replacement)
                except OSError:
                    self.replace(before)
                    return "blocked"
            finally:
                self.user32.CloseClipboard()
            sequence = self.user32.GetClipboardSequenceNumber()

            def owns_clipboard() -> bool:
                return (self.user32.GetClipboardOwner() == owner
                        and self.user32.GetClipboardSequenceNumber() == sequence)

            try:
                result = deliver(owns_clipboard)
                if result in {"ready", "blocked"}:
                    # SendInput queues the paste for the destination's message loop.
                    sleep(0.15)
            finally:
                restored = self.restore(owner, owns_clipboard, before)
            return result if restored else "blocked"
        except (OSError, ValueError, MemoryError):
            return "blocked"
        finally:
            self.free(replacement)
            self.free(before)
            self.user32.DestroyWindow(owner)
