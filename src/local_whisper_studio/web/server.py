"""Browser-specific routes. The desktop processing protocol keeps bearer auth."""
from __future__ import annotations

import json
import mimetypes
import re
import shutil
from base64 import b64decode, b64encode
from http.cookies import SimpleCookie
from pathlib import Path

from ..desktop.processing_auth import LoginBusy
from ..desktop.processing_server import Handler, ProcessingServer
from ..desktop.remote import CHUNK, digest
from .archive import Archive, identifier
from .repository import Conflict

COOKIE = "__Host-studio"
UPLOAD = re.compile(r"/api/upload/([a-f0-9]{32})/(\d{1,12})/(\d{1,12})")
MEDIA = re.compile(r"/media/([a-f0-9]{32})/(audio|original)")
TYPES = {"webm": "video/webm", "mp4": "video/mp4", "mov": "video/quicktime",
         "mkv": "video/x-matroska", "mp3": "audio/mpeg", "wav": "audio/wav",
         "flac": "audio/flac", "ogg": "audio/ogg", "m4a": "audio/mp4", "aac": "audio/aac"}


class WebServer(ProcessingServer):
    def __init__(self, port, root, account, repo, public, *, host="127.0.0.1", integrations=None):
        super().__init__(port, root, account=account, host=host, handler=WebHandler)
        self.public = public
        self.integrations = integrations
        self.profile = getattr(integrations, "profile", None)
        self.detector = self.dictation_model = self.dictation_key = None
        self.archive = Archive(self, repo)
        self.archive.worker.start()

    def server_close(self):
        if hasattr(self, "archive"):
            self.archive.closed.set()
            self.archive.wake.set()
            self.archive.worker.join(timeout=5)
        super().server_close()

    def dictate(self, data):
        import numpy as np

        from ..desktop.dictation_input import DictationGlossary, dictation_terms, validate_languages
        from ..desktop.dictation_models import catalog, model_path
        from ..desktop.dictation_stream import CpuModel, start_recognition
        from ..settings import MODELS_DIR

        pcm = np.frombuffer(b64decode(data["pcm"], validate=True), dtype="<f4")
        if not 0 < pcm.size <= 16_000 * 11 or not np.isfinite(pcm).all():
            raise ValueError
        glossary = DictationGlossary(dictation_terms(data.get("dictionary", "")))
        validate_languages(data.get("language", ""), data.get("languages", []))
        with self.live_lock:
            available = catalog(MODELS_DIR)
            ready = [key for key, model in available.items()
                     if model.role == "dictation" and model.ready(model_path(MODELS_DIR, key))]
            name = data.get("model") or (ready[0] if ready else None)
            if name not in ready:
                raise ValueError("Dictation model unavailable")

            def load(key):
                if key == ready[0]:
                    self.load_live_model()
                    return self.live_model
                if key != self.dictation_key:
                    self.dictation_model = CpuModel(
                        model_path(MODELS_DIR, key), available[key], from_bytes=True,
                    )
                    self.dictation_key = key
                return self.dictation_model

            phrase, _, self.detector = start_recognition(
                MODELS_DIR, available, name, data, self.detector, load,
            )
            phrase.feed(pcm)
            return "".join(glossary.split(phrase.finish(), final=True, stable=0))

    def upload(self, match, body):
        key, offset, total = match.groups()
        offset, total = int(offset), int(total)
        if not 0 < total <= 64 * 1024**3:
            raise ValueError("Invalid length")
        part = self.root / (key + ".upload")
        with self.files:
            size = part.stat().st_size if part.exists() else 0
            if body:
                if offset != size or size + len(body) > total:
                    raise Conflict
                if shutil.disk_usage(self.root).free < len(body) + 1024**3:
                    raise OSError("Insufficient space")
                with part.open("ab") as stream:
                    stream.write(body)
                size += len(body)
            if size == total:
                sha = digest(part)
                part.replace(self.root / (sha + ".video"))
                return {"offset": size, "original": sha}
            return {"offset": size}


class WebHandler(Handler):
    server: WebServer

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "script-src 'self' 'wasm-unsafe-eval'; base-uri 'none'; "
                         "object-src 'none'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data:; media-src 'self' blob:")
        super().end_headers()

    def cookie(self):
        cookie = SimpleCookie()
        cookie.load(self.headers.get("Cookie", ""))
        return cookie[COOKIE].value if COOKIE in cookie else ""

    def result(self, status, value, cookie=None):
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        if cookie is not None:
            self.send_header("Set-Cookie", f"{COOKIE}={cookie}; HttpOnly; Secure; "
                             f"SameSite=Strict; Path=/; Max-Age={3600 if cookie else 0}")
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_POST(self):
        if not self.path.startswith("/api/"):
            return super().do_POST()
        account = self.server.account
        browser = self.headers.get("X-Studio") == "web"
        try:
            login = browser and self.path == "/api/login"
            if not login and not (account.valid(self.cookie()) if browser else self.authorized()):
                return self.result(401, {})
            size = int(self.headers.get("Content-Length", "-1"))
            limit = 4096 if login else CHUNK
            if browser and self.path == "/api/previewStudioPlugin":
                limit = 16 * 1024**2 + 1024
            if not 0 <= size <= limit or self.headers.get("Transfer-Encoding"):
                return self.result(413, {})
            body = self.rfile.read(size)
            if len(body) != size:
                raise ValueError
            if login:
                token = account.login(json.loads(body))
                return self.result(200, {}, token) if token else self.result(401, {})
            if self.path == "/api/logout" and browser:
                account.logout(self.cookie())
                return self.result(200, {}, "")
            if match := UPLOAD.fullmatch(self.path):
                return self.result(200, self.server.upload(match, body))
            data = json.loads(body)
            action = self.path.removeprefix("/api/")
            if action == "diagnostics" and browser:
                with self.server.archive.log_lock:
                    entries = list(self.server.archive.journal)
                return self.result(200, entries)
            if action == "refreshModelCatalog" and browser:
                self.server.archive.refresh_models()
                return self.result(200, {})
            if action == "dictate" and browser:
                return self.result(200, self.server.dictate(data))
            if action == "live" and browser:
                if not isinstance(data, dict) or not isinstance(data.get("args"), dict):
                    raise ValueError
                return self.result(200, self.server.live(
                    identifier(data["session"]), data["method"], data["args"],
                ))
            if action == "listen" and not browser:
                item = self.server.archive.repo.get(identifier(data["id"]))
                path = self.server.archive.media(item["audio"], "audio")
                offset = data["offset"]
                if type(offset) is not int or not 0 <= offset < path.stat().st_size:
                    raise ValueError
                with path.open("rb") as source:
                    source.seek(offset)
                    chunk = b64encode(source.read(512 * 1024)).decode()
                    return self.result(200, {"chunk": chunk, "end": source.tell(),
                                             "size": path.stat().st_size})
            integrations = self.server.integrations
            if integrations and action in ("drive", "events", "summarize"):
                result = integrations.run(self.server.archive, action, data)
            else:
                if browser and self.server.profile:
                    result = self.server.profile.dispatch(self.server.archive, action, data)
                else:
                    result = self.server.archive.command(action, data)
                if action == "list" and integrations:
                    result["services"] = integrations.services()
        except LoginBusy:
            return self.result(429, {})
        except Conflict:
            return self.result(409, {})
        except (KeyError, TypeError, ValueError, OverflowError):
            return self.result(400, {})
        except Exception as exc:
            self.server.archive.log("request.failed", error=exc, status=503)
            print("Web request failed", type(exc).__name__, flush=True)
            return self.result(503, {})
        if not browser and isinstance(result, list):
            result = {"items": result}
        self.result(200, result)

    def do_GET(self):
        try:
            if self.server.profile and self.path.partition("?")[0] in {
                "/api/oauth", "/api/calendar/oauth",
            }:
                if self.server.profile.callback.accept(self.path):
                    return self.result(200, {"message": "Return to Studio Meeting."})
                return self.result(400, {})
            if self.path == "/ready":
                self.server.archive.repo.pending()
                return self.result(200 if self.server.archive.worker.is_alive() else 503, {})
            if self.path == "/":
                return self.send_file(self.server.public / "index.html", "text/html; charset=utf-8")
            if re.fullmatch(r"/assets/[\w.-]+\.(?:js|css|png|woff2|svg)", self.path):
                file = self.server.public / self.path[1:]
                return self.send_file(file, mimetypes.guess_type(file)[0])
            if match := MEDIA.fullmatch(self.path):
                if not self.server.account.valid(self.cookie()):
                    return self.result(401, {})
                key, kind = match.groups()
                item = self.server.archive.repo.get(key)
                path = self.server.archive.media(item[kind], kind)
                ext = "flac" if kind == "audio" else item["ext"]
                return self.send_file(path, TYPES[ext], ext)
        except (KeyError, ValueError, FileNotFoundError):
            pass
        except (BrokenPipeError, ConnectionResetError):
            return
        self.result(404, {})

    def send_file(self, path: Path, mime, ext=""):
        size = path.stat().st_size
        start, end = 0, size - 1
        partial = self.headers.get("Range")
        if partial:
            match = re.fullmatch(r"bytes=(\d{1,14})-(\d{0,14})", partial)
            if not match:
                return self.result(416, {})
            start = int(match[1])
            end = min(end, int(match[2] or end))
            if start > end:
                return self.result(416, {})
        with path.open("rb") as stream:
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Accept-Ranges", "bytes")
            if ext:
                self.send_header("Content-Disposition", f'inline; filename="meeting.{ext}"')
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            left = end - start + 1
            self.send_header("Content-Length", str(left))
            self.end_headers()
            stream.seek(start)
            while left:
                block = stream.read(min(256 * 1024, left))
                if not block:
                    break
                self.wfile.write(block)
                left -= len(block)
