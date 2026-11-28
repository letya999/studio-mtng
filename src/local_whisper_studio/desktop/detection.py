from __future__ import annotations

import csv
import json
import secrets
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from urllib.parse import urlsplit

from .google import save_secret, secret
from .obs import OBS

MEET = "Google Meet"
WINDOWS_APPS = {
    "slack.exe": "Slack",
    "zoom.exe": "Zoom",
    "telemost.exe": "Yandex Telemost",
    "yandextelemost.exe": "Yandex Telemost",
}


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
    )
    if platform == "Zoom":
        leave += ("leave", "end", "выйти", "завершить")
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
    return any(label.startswith(leave) for label in labels) and any(
        any(word in label for word in media) for label in labels
    )


def windows_calls(active: set[str]) -> dict[str, bool]:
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
    found = dict.fromkeys(active, False)
    if not ids:
        return found
    with ui.UIAutomationInitializerInThread():
        for window in ui.GetRootControl().GetChildren():
            platform = ids.get(window.ProcessId)
            if platform not in active or found[platform]:
                continue
            if platform == "Zoom" and window.Name.casefold() in {"zoom", "zoom workplace"}:
                continue
            controls: list[str] = []
            queue = [(window, 0)]
            while queue and len(controls) < 90:
                control, depth = queue.pop(0)
                if control.ControlTypeName in {"ButtonControl", "MenuItemControl"}:
                    controls.append(control.Name)
                if depth < 7 and len(queue) < 900:
                    queue.extend((child, depth + 1) for child in control.GetChildren())
            found[platform] = call_controls(controls, platform)
    return found


class Detection:
    def __init__(self, settings: Callable, obs: OBS, emit: Callable) -> None:
        self.settings, self.obs, self.emit = settings, obs, emit
        self.key = ""
        self.bridge: ThreadingHTTPServer | None = None
        self.lock = Lock()
        self.tabs: dict[str, tuple[float, str]] = {}
        self.last: dict[str, tuple[bool, float]] = {}
        self.active: set[str] = set()
        self.owned: set[str] = set()
        self.thread = Thread(target=self._poll, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def pair(self) -> str:
        with self.lock:
            if not self.key:
                self.key = secret("meet-pairing") or secrets.token_urlsafe(32)
                save_secret("meet-pairing", self.key)
            if self.bridge is None:
                self._serve()
            return self.key

    def _serve(self) -> None:
        detection = self

        class Signal(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_POST(self) -> None:
                token = self.headers.get("Authorization", "").removeprefix("Bearer ")
                if self.path != "/meet" or not secrets.compare_digest(token, detection.key):
                    self.send_error(403)
                    return
                try:
                    size = int(self.headers["Content-Length"])
                    if not 0 < size <= 4096:
                        raise ValueError
                    body = json.loads(self.rfile.read(size))
                    url = body["url"]
                    parts = urlsplit(url)
                    if (
                        parts.scheme != "https"
                        or parts.netloc != "meet.google.com"
                        or not isinstance(body["active"], bool)
                    ):
                        raise ValueError
                    clean = f"https://meet.google.com{parts.path}"
                    tab = str(body["tab"])[:80]
                    with detection.lock:
                        if body["active"]:
                            detection.tabs[tab] = (time.monotonic(), clean)
                        else:
                            detection.tabs.pop(tab, None)
                except (ValueError, KeyError, TypeError):
                    self.send_error(400)
                    return
                self.send_response(204)
                self.end_headers()

        self.bridge = ThreadingHTTPServer(("127.0.0.1", 17654), Signal)
        Thread(target=self.bridge.serve_forever, daemon=True).start()

    def _poll(self) -> None:
        while True:
            time.sleep(2)
            modes = self.settings().get("detectors", {})
            now = time.monotonic()
            values = {}
            url = ""
            if modes.get(MEET) in {"auto", "observe"}:
                if self.bridge is None:
                    try:
                        self.pair()
                    except Exception as exc:
                        self.emit("failure", {"message": str(exc)})
                        time.sleep(10)
                with self.lock:
                    self.tabs = {k: v for k, v in self.tabs.items() if now - v[0] < 12}
                    if self.tabs:
                        url = next(iter(self.tabs.values()))[1]
                values[MEET] = bool(url)
            native = {
                k
                for k, v in modes.items()
                if k in WINDOWS_APPS.values() and v in {"auto", "observe"}
            }
            if sys.platform == "win32" and native:
                with suppress(Exception):
                    values.update(windows_calls(native))
            for app, present in values.items():
                self._sample(app, present, now, modes[app], url if app == MEET else "")

    def _sample(self, app: str, present: bool, now: float, mode: str, url: str) -> None:
        before, since = self.last.get(app, (not present, now))
        if before != present:
            self.last[app] = (present, now)
            return
        if present and app not in self.active and now - since >= 4:
            self.active.add(app)
            self.emit("detected", {"id": app, "review": True})
            if mode == "auto" and self.settings().get("capture_backend", "native") == "obs":
                try:
                    if self.obs.begin(app, url):
                        self.owned.add(app)
                except Exception as exc:
                    self.emit("failure", {"message": str(exc)})
        if not present and app in self.active and now - since >= 12:
            if app in self.owned:
                try:
                    self.obs.stop(automatic=app)
                except Exception as exc:
                    self.emit("failure", {"message": str(exc)})
                    self.last[app] = (False, now)
                    return
                self.owned.discard(app)
            self.active.discard(app)
            self.emit("detected", {"id": app, "review": False})
