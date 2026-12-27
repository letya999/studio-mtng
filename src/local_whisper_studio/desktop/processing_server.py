"""Single-user processing service. Bind only to loopback behind a TLS proxy."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from getpass import getpass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from ..audio import NO_WINDOW
from ..diarization import apply_diarization
from ..settings import DEFAULT_QUANTIZATION, MODELS_DIR
from ..storage import transcript_from_dict, transcript_to_dict
from ..transcriber import transcribe_audio
from .credentials import save_secret, secret
from .dictation_models import bundled_catalog
from .processing_auth import Account, LoginBusy, create_account
from .remote import CHUNK, Remote, digest

FILE = re.compile(r"/files/(audio|video)/([a-f0-9]{64})(?:/(\d{1,12})/(\d{1,12}))?")
MODELS = bundled_catalog()[1]


class ProcessingServer(ThreadingHTTPServer):
    def __init__(self, port: int, root: Path, token: str = "", summary_url: str = "",
                 *, account: Account | None = None, host: str = "127.0.0.1", handler=None):
        if (not account or summary_url) and not re.fullmatch(r"[!-~]{32,256}", token):
            raise ValueError("Set up a processing login or a separate summary key.")
        self.account = account
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.token = token
        self.summary_url = summary_url
        self.files = Lock()
        self.lock = Lock()
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.pending = {}
        self.progress = {}
        self.live_lock = Lock()
        self.streams = {}
        self.live_model = None
        super().__init__((host, port), handler or Handler)

    def server_close(self):
        super().server_close()
        self.executor.shutdown(cancel_futures=True)

    def receive(self, match, body):
        kind, key, start, total = match.groups()
        path = self.root / (key + (".flac" if kind == "audio" else ".video"))
        part = path.with_name(path.name + ".part")
        with self.files:
            if path.is_file():
                if digest(path) != key:
                    raise ValueError("Stored file is damaged")
                return {"sha256": key}
            offset = part.stat().st_size if part.exists() else 0
            if start is None:
                if offset and digest(part) == key:
                    part.replace(path)
                    return {"sha256": key}
                return {"offset": offset}
            if not body or int(start) != offset or not (
                offset + len(body) <= int(total) <= 64 * 1024**3
            ):
                raise ValueError("Invalid offset")
            with part.open("ab") as output:
                output.write(body)
                output.flush()
                os.fsync(output.fileno())
            if offset + len(body) != int(total):
                return {"offset": offset + len(body)}
            if digest(part) != key:
                part.unlink()
                raise ValueError("Invalid checksum")
            part.replace(path)
            return {"sha256": key}

    def process(self, audio, model, speakers):
        if (not re.fullmatch(r"[a-f0-9]{64}", audio) or model not in MODELS
                or type(speakers) is not int or not -1 <= speakers <= 30):
            raise ValueError("Invalid inference request")
        source = self.root / (audio + ".flac")
        if not source.is_file():
            raise ValueError("Missing audio")
        stem = f"{audio}-{model.replace('/', '_')}"
        speech = self.root / f"{stem}-0.json"
        result = self.root / f"{stem}-{speakers}.json"
        with self.lock:
            task = self.pending.get(result)
            if task and task.done():
                del self.pending[result]
                self.progress.pop(result, None)
                task.result()
            if result.exists():
                return json.loads(result.read_text(encoding="utf-8"))
            if result not in self.pending:
                if len(self.pending) >= 16:
                    for stale, future in list(self.pending.items()):
                        if future.done():
                            del self.pending[stale]
                            self.progress.pop(stale, None)
                if len(self.pending) >= 16:
                    raise ValueError("Server busy")
                self.pending[result] = self.executor.submit(
                    self.infer, source, speech, result, model, speakers,
                )
            return {"progress": self.progress.get(result, 0)}

    def infer(self, source, speech, result, model, speakers):
        def progress(value, _):
            self.progress[result] = value

        with TemporaryDirectory(dir=self.root) as folder:
            audio = Path(folder) / "audio.wav"
            subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-f", "flac", "-i", str(source), "-ac", "1", "-ar", "16000", str(audio),
            ], check=True, creationflags=NO_WINDOW, stderr=subprocess.DEVNULL)
            if speakers:
                doc = transcript_from_dict(json.loads(speech.read_text(encoding="utf-8")))
                turns = []
                apply_diarization(doc.segments, audio, num_speakers=speakers,
                                  progress=progress, on_turns=turns.extend)
                data = {"turns": turns}
            else:
                doc = transcribe_audio(audio, model_name=model, quantization=DEFAULT_QUANTIZATION,
                                       progress=progress)
                doc.source_path = source.name
                data = transcript_to_dict(doc)
            temp = Path(folder) / "result.json"
            temp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            temp.replace(result)

    def load_live_model(self):
        from .dictation_models import catalog, model_path
        from .dictation_stream import CpuModel

        if self.live_model is None:
            models = catalog(MODELS_DIR)
            key = next(
                key for key, model in models.items()
                if model.role == "dictation" and model.ready(model_path(MODELS_DIR, key))
            )
            self.live_model = CpuModel(
                model_path(MODELS_DIR, key), models[key], from_bytes=True,
            )

    def live(self, session, method, args):
        from .dictation_stream import meeting_packet

        if not re.fullmatch(r"[a-f0-9]{32}", session):
            raise ValueError("Invalid session")
        with self.live_lock:
            if method == "meetingStop":
                self.streams.pop(session, None)
                return {}
            if method == "meetingStart":
                self.load_live_model()
                # Keep independent desktop and browser sessions, with bounded abandoned state.
                if session not in self.streams and len(self.streams) >= 4:
                    self.streams.pop(next(iter(self.streams)))
                self.streams[session] = {}
                return {}
            if method != "meetingAudio" or session not in self.streams:
                raise ValueError("No active session")
            track = self.streams.pop(session)
            self.streams[session] = track
            return meeting_packet(self.live_model, track, args)

    def summary(self, body):
        if not self.summary_url:
            raise ValueError("No summary provider configured")
        data = json.loads(body)
        messages = data["messages"]
        if (not isinstance(messages, list) or len(messages) != 2
                or [msg["role"] for msg in messages] != ["system", "user"]
                or not all(isinstance(msg["content"], str) for msg in messages)
                or not isinstance(data["model"], str)):
            raise ValueError("Invalid summary request")
        upstream = Remote(self.summary_url, self.token)
        upstream.token = secret("summary:" + upstream.url)
        return upstream.request("/v1/chat/completions", {
            "messages": [{"role": msg["role"], "content": msg["content"]} for msg in messages],
            "model": data["model"],
        }, timeout=140)


class Handler(BaseHTTPRequestHandler):
    server: ProcessingServer
    timeout = 30

    def log_message(self, *_):
        pass

    def authorized(self) -> bool:
        header = self.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or not header.isascii():
            return False
        token = header[7:]
        account = self.server.account
        if account and not (self.path == "/v1/chat/completions" and self.server.summary_url):
            return account.valid(token)
        return bool(self.server.token) and secrets.compare_digest(token, self.server.token)

    def do_POST(self):
        try:
            login = self.path == "/login" and self.server.account is not None
            if not login and not self.authorized():
                self.send_error(401)
                return
            size = int(self.headers.get("Content-Length", "-1"))
            limit = 4096 if login else CHUNK
            if not 0 <= size <= limit or self.headers.get("Transfer-Encoding"):
                self.send_error(413)
                return
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError("Truncated request")
            if login:
                token = self.server.account.login(json.loads(body))
                if not token:
                    self.send_error(401)
                    return
                reply = {"token": token}
            elif self.path == "/health":
                reply = {"protocol": 1}
            elif match := FILE.fullmatch(self.path):
                reply = self.server.receive(match, body)
            elif self.path == "/process":
                reply = self.server.process(**json.loads(body))
            elif self.path == "/live":
                reply = self.server.live(**json.loads(body))
            elif self.path == "/v1/chat/completions":
                reply = self.server.summary(body)
            else:
                self.send_error(404)
                return
            output = json.dumps(reply, ensure_ascii=False, allow_nan=False).encode()
        except LoginBusy:
            self.send_error(429)
            return
        except (ValueError, KeyError, TypeError):
            self.send_error(400)
            return
        except Exception as exc:
            print("Processing failed", type(exc).__name__, flush=True)
            self.send_error(500)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(output)))
        self.end_headers()
        with suppress(OSError):
            self.wfile.write(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8077)
    parser.add_argument("--set-login", metavar="USERNAME")
    parser.add_argument("--set-key", action="store_true", help="Set the summary or legacy key")
    parser.add_argument("--summary-url", default="")
    args = parser.parse_args()
    if not shutil.which("ffmpeg"):
        parser.error("Install FFmpeg first.")
    if args.set_login:
        password = getpass("Processing password (15–256 characters): ")
        if password != getpass("Repeat password: "):
            parser.error("Passwords do not match.")
        save_secret("processing-account", create_account(args.set_login, password))
    if args.set_key:
        token = getpass("Server key (32–256 characters): ")
        if not re.fullmatch(r"[!-~]{32,256}", token):
            parser.error("Use 32–256 printable ASCII characters without spaces.")
        save_secret("processing-server", token)
        if args.summary_url:
            from .remote import origin
            save_secret("summary:" + origin(args.summary_url), getpass("Summary API key: "))
    record = secret("processing-account")
    with ProcessingServer(
        args.port, args.files.resolve(), secret("processing-server"), args.summary_url,
        account=Account(record) if record else None,
    ) as server:
        print("Listening on", server.server_address, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
