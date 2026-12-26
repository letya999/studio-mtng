from __future__ import annotations

import csv
import ctypes
import json
import re
import secrets
import subprocess
import sys
import time
from collections import deque
from collections.abc import Callable
from ctypes import wintypes
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Lock, Thread
from uuid import uuid4

from .calendar import conference_reference
from .google import save_secret, secret

MEET = "Google Meet"
WINDOWS_APPS = {
    "slack.exe": "Slack",
    "zoom.exe": "Zoom",
    "telemost.exe": "Yandex Telemost",
    "yandextelemost.exe": "Yandex Telemost",
    "ms-teams.exe": "Microsoft Teams",
    "msteams.exe": "Microsoft Teams",
    "teams.exe": "Microsoft Teams",
}
CLIENTS = frozenset([MEET, *WINDOWS_APPS.values()])
MODES = {"off", "observe", "auto"}
BROWSER_CLIENTS = frozenset({MEET, "Zoom", "Yandex Telemost", "Slack"})
SHARING_CONTROL = re.compile(
    r"^(?:stop (?:presenting|(?:screen )?shar(?:e|ing))|ид[её]т демонстрация|"
    r"(?:остановить|завершить|прекратить) (?:демонстрацию|показ|трансляцию))(?:$|[\s:.,(])",
    re.IGNORECASE,
)


def call_controls(names: list[str], platform: str) -> bool:
    labels = [name.casefold().strip() for name in names]
    leave = (
        "leave meeting",
        "leave call",
        "leave huddle",
        "end meeting",
        "покинуть встречу",
        "покинуть звонок",
        "выйти из звонка",
        "завершить встречу",
        "завершить звонок",
        "покинуть аудиовстречу",
        "выйти из аудиовстречи",
        "выйти из встречи",
        "покинуть видеовстречу",
        "выйти из видеовстречи",
        "завершить видеовстречу",
        "повесить трубку",
    )
    short = ()
    if platform in {"Zoom", "Yandex Telemost"}:
        short = ("leave", "end", "выйти", "завершить")
    if platform == "Microsoft Teams":
        short = ("leave", "hang up", "выйти")
    media = (
        "mute",
        "unmute",
        "microphone",
        "microphone off",
        "turn camera",
        "микрофон",
        "звук",
        "видео",
        "camera",
    )
    return any(label.startswith(leave) or label in short for label in labels) and any(
        any(word in label for word in media) for label in labels
    )


def windows_calls(active: set[str]) -> dict[str, tuple[str, str, bool | None]]:
    import uiautomation as ui

    result = subprocess.run(
        ["tasklist", "/FO", "CSV", "/NH"],
        capture_output=True,
        text=True,
        errors="replace",
        creationflags=subprocess.CREATE_NO_WINDOW,
        check=True,
        timeout=5,
    )
    ids = {
        int(row[1]): WINDOWS_APPS[row[0].casefold()]
        for row in csv.reader(result.stdout.splitlines())
        if len(row) >= 2 and row[1].isdecimal() and row[0].casefold() in WINDOWS_APPS
    }
    found = {}
    if not ids:
        return found
    windows = []
    user32 = ctypes.windll.user32

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def collect(handle: int, _: int) -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(pid))
        platform = ids.get(pid.value)
        if platform in active and user32.IsWindowVisible(wintypes.HWND(handle)):
            windows.append((handle, pid.value, platform))
        return True

    user32.EnumWindows(collect, 0)
    with ui.UIAutomationInitializerInThread():
        for handle, pid, platform in windows:
            key = f"native:{platform}:{pid}:{handle}"
            window = (
                None if user32.IsIconic(wintypes.HWND(handle)) else ui.ControlFromHandle(handle)
            )
            if window is None:
                found[key] = (platform, "", None)
                continue
            controls: list[str] = []
            queue = deque([(window, 0)])
            visited = 0
            while queue and len(controls) < 160 and visited < 1200:
                control, depth = queue.popleft()
                visited += 1
                if control.ControlTypeName in {"ButtonControl", "MenuItemControl"}:
                    controls.append(control.Name)
                if depth < 11 and len(queue) < 900:
                    queue.extend((child, depth + 1) for child in control.GetChildren())
            joined = call_controls(controls, platform)
            waiting = any(label.casefold().startswith((
                "join now", "join meeting", "ask to join", "rejoin",
                "подключиться", "присоединиться",
            )) for label in controls)
            if any(SHARING_CONTROL.match(label.strip()) for label in controls):
                # A separate presentation toolbar can outlive the regular meeting window.
                found[f"native:{platform}:{pid}:sharing"] = (platform, "", None)
            if joined or waiting:
                # Native clients sometimes expose the meeting number in the window name.
                match = re.search(r"(?<!\d)(?:\d[ -]?){8,14}\d(?!\d)", window.Name)
                reference = re.sub(r"\D", "", match[0]) if match and platform != "Slack" else ""
                found[key] = (platform, reference, joined)
    return found


class Detection:
    def __init__(self, settings: Callable, emit: Callable, offer: Callable | None = None) -> None:
        self.settings, self.emit = settings, emit
        self.offer = offer
        self.key = ""
        self.bridge: ThreadingHTTPServer | None = None
        self.lock = Lock()
        self.tabs: dict[str, tuple[float, str, str, bool]] = {}
        self.calls: dict[str, dict] = {}
        self.browser_signal = Event()
        self.closed = Event()
        self.chrome_seen = -float("inf")
        self.recording_call = ""
        self.capture_active = False
        self.thread = Thread(target=self._poll, daemon=True)

    def start(self) -> None:
        self.thread.start()
        if sys.platform == "win32":
            Thread(target=self._poll_windows, daemon=True).start()

    def close(self) -> None:
        self.closed.set()
        with self.lock:
            bridge, self.bridge = self.bridge, None
        if bridge:
            bridge.shutdown()
            bridge.server_close()

    def pair(self) -> str:
        with self.lock:
            if not self.key:
                self.key = secret("meet-pairing") or secrets.token_urlsafe(32)
                save_secret("meet-pairing", self.key)
            if self.bridge is None and not self.closed.is_set():
                self._serve()
            return self.key

    def chrome_connected(self) -> bool:
        with self.lock:
            return time.monotonic() - self.chrome_seen < 75

    def browser_capture(self, id: str = "", active: bool = False) -> None:
        with self.lock:
            self.recording_call = id
            self.capture_active = active

    def browser_call(self, tab: str) -> dict:
        with self.lock:
            signal = self.tabs.get(tab)
            if signal is None or not signal[3] or time.monotonic() - signal[0] >= 75:
                return {"state": "waiting"}
            _, client, reference, _ = signal
            call = self.calls.get(f"browser:{client}:{reference or tab}")
            if not call or call["state"] != "active":
                return {"state": "checking"}
            id = call["id"]
            if self.capture_active:
                return {"state": "recording" if id == self.recording_call else "busy", "id": id}
        state = "ready" if self.offer and self.offer(id) else "off"
        return {"state": state, "id": id}

    def _serve(self, port: int = 17654) -> None:
        detection = self

        class Signal(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_POST(self) -> None:
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if (self.path not in {"/meet", "/meet/status", "/meet/state", "/meet/open"}
                    or not token or not secrets.compare_digest(token, detection.key)
                ):
                    self.send_error(403)
                    return
                if self.path == "/meet/status":
                    with detection.lock:
                        detection.chrome_seen = time.monotonic()
                    self.send_response(204)
                    self.end_headers()
                    return
                try:
                    size = int(self.headers["Content-Length"])
                    if not 0 < size <= 4096:
                        raise ValueError
                    body = json.loads(self.rfile.read(size))
                    tab = body["tab"]
                    if not isinstance(tab, str) or not re.fullmatch(r"[\w:-]{1,80}", tab, re.ASCII):
                        raise ValueError
                    if self.path in {"/meet/state", "/meet/open"}:
                        with detection.lock:
                            detection.chrome_seen = time.monotonic()
                        result = detection.browser_call(tab)
                        if self.path == "/meet/open":
                            if result["state"] not in {"ready", "recording"}:
                                self.send_error(409)
                                return
                            detection.emit("browserCallRequested", {
                                "id": result["id"], "recording": result["state"] == "recording",
                            })
                        payload = json.dumps({"state": result["state"]}).encode()
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    if not isinstance(body["url"], str):
                        raise ValueError
                    client, reference = conference_reference(body["url"])
                    if (
                        client not in BROWSER_CLIENTS
                        or (client == MEET and not reference)
                        or not isinstance(body["active"], bool)
                    ):
                        raise ValueError
                    with detection.lock:
                        detection.chrome_seen = time.monotonic()
                        previous = detection.tabs.get(tab)
                        if body["active"] or previous and previous[1:3] == (client, reference):
                            detection.tabs[tab] = (
                                time.monotonic(), client, reference, body["active"],
                            )
                            detection.browser_signal.set()
                except (ValueError, KeyError, TypeError):
                    self.send_error(400)
                    return
                self.send_response(204)
                self.end_headers()

        self.bridge = ThreadingHTTPServer(("127.0.0.1", port), Signal)
        Thread(target=self.bridge.serve_forever, daemon=True).start()

    def _poll(self) -> None:
        restore_pairing = True
        while not self.closed.is_set():
            self.browser_signal.wait(2)
            self.browser_signal.clear()
            values = {}
            browser = self._watched(BROWSER_CLIENTS)
            if (browser or restore_pairing) and self.bridge is None:
                try:
                    if browser or secret("meet-pairing"):
                        self.pair()
                except Exception as exc:
                    self.emit("failure", {"message": str(exc)})
                    time.sleep(10)
            restore_pairing = False
            with self.lock:
                now = time.monotonic()
                self.tabs = {k: v for k, v in self.tabs.items() if now - v[0] < 75}
                for tab, (_, client, reference, joined) in self.tabs.items():
                    if client not in browser:
                        continue
                    key = f"browser:{client}:{reference or tab}"
                    if joined or key not in values:
                        values[key] = (client, reference, joined)
            self.sample(values, time.monotonic(), source="browser:")

    def _poll_windows(self) -> None:
        while not self.closed.wait(2):
            native = self._watched(frozenset(WINDOWS_APPS.values()))
            try:
                values = windows_calls(native) if native else {}
            except Exception:
                # A failed accessibility scan cannot confirm that a known call ended.
                continue
            self.sample(values, time.monotonic(), source="native:")

    def _watched(self, clients: frozenset[str]) -> set[str]:
        settings = self.settings()
        modes = settings.get("detectors", {})
        watch_all = any(mode != "off" for mode in settings.get("calendar_detectors", {}).values())
        tracking = {call["client"] for call in self.snapshot()
                    if call["state"] in {"active", "reconnecting"}}
        return {client for client in clients
                if watch_all or client in tracking or modes.get(client) in {"auto", "observe"}}

    def snapshot(self) -> list[dict]:
        with self.lock:
            return [dict(call) for call in self.calls.values()]

    def sample(
        self, values: dict[str, tuple[str, str, bool | None]], now: float, *, source: str = "",
    ) -> None:
        changes = []
        with self.lock:
            for key in self.calls.keys() | values.keys():
                if not key.startswith(source):
                    continue
                call = self.calls.get(key)
                before = call["state"] if call else ""
                value = values.get(key)
                if not call:
                    client, reference, _ = values[key]
                    if value and value[2] is None:
                        continue
                    call = self.calls[key] = {
                        "id": uuid4().hex, "client": client, "reference": reference,
                        "started": "", "state": "waiting", "since": now,
                    }
                if before == "ended":
                    del self.calls[key]
                    continue
                if value is None and source == "native:" and call["started"]:
                    toolbar = values.get(f"{key.rpartition(':')[0]}:sharing")
                    if toolbar:
                        value = (toolbar[0], "", True)
                if value and value[2] is None:
                    if before == "reconnecting":
                        call["since"] = now
                    continue
                if value and value[1] and not call["reference"]:
                    call["reference"] = value[1]
                if value and value[2]:
                    if before in {"active", "reconnecting"}:
                        state = "active"
                    elif source == "browser:" or (before == "joining" and now - call["since"] >= 2):
                        state = "active"
                        call["started"] = datetime.now(UTC).isoformat()
                    else:
                        state = "joining"
                elif before == "active" or before == "reconnecting" and now - call["since"] < (
                    75 if source == "native:" and value is None else 12
                ):
                    state = "reconnecting"
                elif before == "reconnecting":
                    state = "ended"
                elif value:
                    state = "waiting"
                else:
                    del self.calls[key]
                    continue
                if before != state:
                    call.update(state=state, since=now)
                    if state in {"active", "reconnecting", "ended"}:
                        changes.append({"id": call["id"], "state": state})
        for change in changes:
            self.emit("detected", change)
