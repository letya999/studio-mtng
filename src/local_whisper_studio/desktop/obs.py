from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime, timedelta
from ipaddress import ip_address
from pathlib import Path, PureWindowsPath
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import monotonic, sleep
from uuid import uuid4

from .calendar import utc
from .store import Record


def auth_response(password: str, salt: str, challenge: str) -> str:
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


def obs_host(value: str) -> str:
    host = value.strip().lower()
    try:
        return str(ip_address(host.removeprefix("[").removesuffix("]")))
    except ValueError:
        if re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", host):
            return host
        raise ValueError("Enter an OBS host name or IP address, without a port or URL.") from None


def local_obs(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def obs_endpoint(host: str, port: int) -> str:
    address = f"[{host}]" if ":" in host else host
    return f"ws://{address}:{port}"


def connect_obs(host: str, port: int, password: str):
    import websocket

    socket = websocket.create_connection(obs_endpoint(host, port), timeout=3)
    try:
        hello = json.loads(socket.recv())
        if hello["op"] != 0:
            raise RuntimeError("The endpoint did not send an OBS WebSocket greeting.")
        identify = {"rpcVersion": 1, "eventSubscriptions": 1 << 6}
        if auth := hello["d"].get("authentication"):
            if not password:
                raise RuntimeError(
                    "Enter the WebSocket password from OBS Tools → WebSocket Server Settings."
                )
            identify["authentication"] = auth_response(password, auth["salt"], auth["challenge"])
        socket.send(json.dumps({"op": 1, "d": identify}))
        reply = socket.recv()
        if not reply or json.loads(reply)["op"] != 2:
            raise RuntimeError("OBS refused authentication. Check the WebSocket password.")
        return socket
    except BaseException:
        socket.close()
        raise


def obs_binary(configured: str = "") -> Path | None:
    defaults = {
        "win32": [
            Path("C:/Program Files/obs-studio/bin/64bit/obs64.exe"),
            Path("C:/Program Files (x86)/obs-studio/bin/64bit/obs64.exe"),
        ],
        "darwin": [Path("/Applications/OBS.app/Contents/MacOS/OBS")],
    }
    if configured:
        path = Path(configured)
        return path if path.is_file() else None
    for candidate in defaults.get(sys.platform, []):
        if candidate.is_file():
            return candidate
    entry = shutil.which("obs64" if sys.platform == "win32" else "obs")
    return Path(entry) if entry else None


class OBS:
    def __init__(
        self,
        config: Callable,
        password: Callable,
        finished: Callable,
        remember: Callable,
        report: Callable | None = None,
    ) -> None:
        self.config = config
        self.password = password
        self.finished = finished
        self.remember = remember
        self.report = report
        self.ready = Event()
        self.lock = Lock()
        self.control = Lock()
        self.socket = None
        self.waiting: dict[str, Queue] = {}
        self.recording = False
        self.record_clock: tuple[float, float | None] = (0.0, None)
        self.started = ""
        self.mode = "obs"
        self.url = ""
        self.capture_id: str | None = None
        self.metadata: Record = {}
        self.problem = ""
        self.refresh = Event()
        self.closed = Event()
        self.thread = Thread(target=self._listen, daemon=True)
        self.launched = None

    def start(self) -> None:
        self.thread.start()

    def reconnect(self) -> None:
        self.refresh.set()

    def close(self) -> None:
        self.closed.set()
        self.refresh.set()

    def status(self) -> Record:
        elapsed, anchor = self.record_clock
        return {
            "connected": self.ready.is_set(),
            "recording": self.recording,
            "paused": self.recording and anchor is None,
            "elapsed": elapsed + (monotonic() - anchor if anchor is not None else 0),
            "started": self.started,
            "origin": self.mode,
            "capture_id": self.capture_id,
            "metadata": self.metadata,
            "problem": self.problem,
            "binary": str(obs_binary(self.config().get("obs_path", "")) or ""),
        }

    def prepare(self) -> None:
        if self.ready.is_set():
            return
        settings = self.config()
        host = settings.get("obs_host", "127.0.0.1")
        if not local_obs(host):
            if not self.ready.wait(5):
                raise RuntimeError(f"Connect to the OBS WebSocket server at {host} first.")
            return
        path = obs_binary(settings.get("obs_path", ""))
        if path is None:
            raise RuntimeError("Install OBS Studio or select its executable in Settings.")
        if self.launched is None or self.launched.poll() is not None:
            kwargs = (
                {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
            )
            self.launched = subprocess.Popen(
                [str(path), "--minimize-to-tray"],
                cwd=path.parent,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **kwargs,
            )
        if not self.ready.wait(16):
            raise RuntimeError("Enable OBS WebSocket in Tools and check the port and password.")

    def begin(
        self, origin: str = "obs", url: str = "",
        capture_id: str | None = None, metadata: Record | None = None,
    ) -> bool:
        with self.control:
            self.prepare()
            if self.request("GetRecordStatus")["outputActive"]:
                return False
            self.mode, self.url = origin, url
            self.capture_id, self.metadata = capture_id, dict(metadata or {})
            self.request("StartRecord")
            deadline = monotonic() + 6
            while monotonic() < deadline:
                if self.request("GetRecordStatus")["outputActive"]:
                    return True
                sleep(0.2)
            self.mode, self.url = "obs", ""
            self.capture_id, self.metadata = None, {}
            raise RuntimeError(
                "OBS did not start recording. Open OBS and check its recording settings "
                "and output folder."
            )

    def stop(self, automatic: str | None = None, capture_id: str | None = None) -> None:
        with self.control:
            if automatic is not None and self.mode != automatic:
                return
            if capture_id is not None and self.capture_id != capture_id:
                return
            self.request("StopRecord")

    def pause(self, capture_id: str, paused: bool) -> None:
        with self.control:
            if not self.recording or self.capture_id != capture_id:
                raise RuntimeError("This OBS recording has ended.")
            state = self.request("GetRecordStatus")
            if state["outputActive"] and state["outputPaused"] != paused:
                self.request("PauseRecord" if paused else "ResumeRecord")
            self._resync()

    @staticmethod
    def test(host: str, port: int, password: str) -> Record:
        try:
            with closing(connect_obs(host, port, password)) as socket:
                socket.send(
                    json.dumps(
                        {
                            "op": 6,
                            "d": {"requestType": "GetVersion", "requestId": "studio-test"},
                        }
                    )
                )
                deadline = monotonic() + 4
                while monotonic() < deadline:
                    reply = json.loads(socket.recv())
                    data = reply["d"]
                    if reply["op"] == 7 and data.get("requestId") == "studio-test":
                        if data["requestStatus"]["result"]:
                            return data["responseData"]
                        break
        except ConnectionRefusedError:
            raise RuntimeError(
                f"No WebSocket server is listening at {host}:{port}. "
                "Open OBS Tools → WebSocket Server Settings, check the port, and restart OBS "
                "if the server failed to start."
            ) from None
        except Exception as exc:
            raise RuntimeError(f"Cannot connect to OBS at {host}:{port}. {exc}") from None
        raise RuntimeError(f"OBS at {host}:{port} did not answer the version check.")

    def request(self, name: str, parameters: Record | None = None) -> Record:
        key = uuid4().hex
        queue: Queue = Queue(maxsize=1)
        with self.lock:
            if self.socket is None or not self.ready.is_set():
                raise RuntimeError("Connect to OBS WebSocket first.")
            self.waiting[key] = queue
            try:
                self.socket.send(
                    json.dumps(
                        {
                            "op": 6,
                            "d": {
                                "requestType": name,
                                "requestId": key,
                                "requestData": parameters or {},
                            },
                        }
                    )
                )
            except BaseException:
                self.waiting.pop(key, None)
                raise
        try:
            response = queue.get(timeout=8)
        except Empty as exc:
            raise RuntimeError(f"OBS did not respond to {name}") from exc
        finally:
            with self.lock:
                self.waiting.pop(key, None)
        if response is None:
            raise RuntimeError("OBS disconnected before responding.")
        status = response["requestStatus"]
        if not status["result"]:
            raise RuntimeError(status.get("comment") or f"OBS could not execute {name}")
        return response.get("responseData", {})

    def _listen(self) -> None:
        import websocket

        while not self.closed.is_set():
            socket = None
            try:
                settings = self.config()
                host = settings.get("obs_host", "127.0.0.1")
                socket = connect_obs(host, settings.get("obs_port", 4455), self.password())
                self.socket = socket
                self.problem = ""
                self.ready.set()
                Thread(target=self._resync, daemon=True).start()
                while not self.refresh.is_set():
                    try:
                        raw = socket.recv()
                    except websocket.WebSocketTimeoutException:
                        continue
                    if not raw:
                        break
                    self._message(json.loads(raw))
            except (
                OSError,
                ValueError,
                RuntimeError,
                KeyError,
                websocket.WebSocketException,
            ) as exc:
                self.problem = str(exc)
            finally:
                self.ready.clear()
                with self.lock:
                    self.socket = None
                    for queue in self.waiting.values():
                        if queue.empty():
                            queue.put_nowait(None)
                if socket:
                    socket.close()
            self.refresh.wait(2)
            self.refresh.clear()

    def _resync(self) -> None:
        try:
            state = self.request("GetRecordStatus")
        except (OSError, RuntimeError):
            return
        self.recording = state["outputActive"]
        self.record_clock = (
            state.get("outputDuration", 0) / 1000,
            monotonic() if self.recording and not state.get("outputPaused") else None,
        )
        if self.recording and not self.started:
            elapsed = state.get("outputDuration", 0) / 1000
            self.started = utc(datetime.now(UTC) - timedelta(seconds=elapsed))
            active = self.config().get("active_recording") or {}
            self.capture_id = active.get("capture_id")
            self.metadata = active.get("metadata") or {}
            self.remember({"obs_last_started": self.started})
        if not self.recording and self.started:
            self.started = ""
            self.mode = "obs"

    def _message(self, message: Record) -> None:
        data = message["d"]
        if message["op"] == 7:
            with self.lock:
                queue = self.waiting.get(data["requestId"])
                if queue is not None and queue.empty():
                    queue.put_nowait(data)
            return
        if message["op"] != 5 or data.get("eventType") != "RecordStateChanged":
            return
        event = data["eventData"]
        if event["outputState"] == "OBS_WEBSOCKET_OUTPUT_STARTED":
            self.started = utc(datetime.now(UTC))
            self.record_clock = (0.0, monotonic())
            self.recording = True
            self.remember({"obs_last_started": self.started})
        if event["outputState"] == "OBS_WEBSOCKET_OUTPUT_PAUSED":
            elapsed, anchor = self.record_clock
            if anchor is not None:
                self.record_clock = (elapsed + monotonic() - anchor, None)
        if event["outputState"] == "OBS_WEBSOCKET_OUTPUT_RESUMED":
            elapsed, anchor = self.record_clock
            if anchor is None:
                self.record_clock = (elapsed, monotonic())
        if event["outputState"] == "OBS_WEBSOCKET_OUTPUT_STOPPED":
            self.recording = False
            started = (
                self.started or self.config().get("obs_last_started") or utc(datetime.now(UTC))
            )
            try:
                if path := event.get("outputPath"):
                    settings = self.config()
                    if not local_obs(settings.get("obs_host", "127.0.0.1")):
                        shared = settings.get("obs_recordings", "")
                        name = PureWindowsPath(path).name
                        if shared and name:
                            path = str(Path(shared) / name)
                        elif not Path(path).is_file():
                            raise FileNotFoundError(
                                "OBS saved the file remotely. Set the shared recordings folder."
                            )
                    self.finished(
                        path, started, self.mode, self.url,
                        capture_id=self.capture_id, metadata=self.metadata,
                    )
                    self.remember({"active_recording": None})
            except OSError as exc:
                self.problem = str(exc)
                if self.report:
                    self.report("failure", {"message": self.problem})
            finally:
                self.started, self.mode, self.url = "", "obs", ""
                self.capture_id, self.metadata = None, {}
