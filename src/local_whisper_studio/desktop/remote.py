from __future__ import annotations

import hashlib
import json
import re
import ssl
import subprocess
import time
from contextlib import closing
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlsplit

from ..audio import NO_WINDOW
from ..diarization import assign_speaker_turns
from ..storage import transcript_from_dict, transcript_to_dict
from .credentials import save_secret, secret
from .processing_auth import validate_login

CHUNK = 4 * 1024 * 1024
MAX_RESULT = 64 * 1024 * 1024


class Offline(Exception):
    """Transport failure. Keep the job in the persistent queue."""


def origin(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"https?://[a-zA-Z0-9.\-:\[\]]+/?", value):
        raise ValueError("Enter the HTTPS server address without a path.")
    url = urlsplit(value)
    if not url.hostname or url.port == 0 or (
        url.scheme != "https" and url.hostname not in {"127.0.0.1", "::1", "localhost"}
    ):
        raise ValueError("Use HTTPS outside this computer.")
    return value.rstrip("/").lower()


def digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def configure(store, *, url: str = "", username: str = "", password: str = "",
              token: str = "", video: bool = False, days: int = 0, live: bool = False,
              archive: bool = False, text_only: bool = False) -> None:
    if url == "":
        store.save_settings({"processing": {}})
        return
    if type(video) is not bool or type(live) is not bool or type(days) is not int or not (
        days == 0 or video and 1 <= days <= 365
    ):
        raise ValueError("Choose valid server options and a retention period in days.")
    if type(text_only) is not bool or (text_only and (video or live or not archive)):
        raise ValueError("Text sync requires the archive and local processing.")
    server = Remote(url, token, username=username, password=password)
    if type(archive) is not bool or (archive and not username):
        raise ValueError("Sign in to use the meeting archive.")
    try:
        if server.request("/health").get("protocol") != 1:
            raise ValueError("The server does not support this version.")
        if archive:
            server.request("/api/list", {})
    except Offline as exc:
        raise ValueError("Cannot reach the processing server. Check its address.") from exc
    if password or token:
        save_secret(server.credential_name, password or token)
    settings = {"url": server.url, "video": video, "days": days, "live": live}
    if username:
        settings["username"] = username
    if archive:
        settings["archive"] = True
    if text_only:
        settings["text_only"] = True
    store.save_settings({"processing": settings})


class Unauthorized(ValueError):
    pass


class ArchiveConflict(ValueError):
    pass


class Remote:
    @classmethod
    def for_target(cls, target: dict) -> Remote:
        return cls(target["url"], username=target.get("username", ""))

    def __init__(self, url: str, token: str = "", *, username: str = "", password: str = ""):
        self.url = origin(url)
        self.username = username
        self.context = None
        if username or password:
            if token or not isinstance(username, str) or not username:
                raise ValueError("Enter the server username and password.")
            self.credential_name = f"processing-login:{self.url}:{username}"
            self.password = password or secret(self.credential_name)
            validate_login(username, self.password)
            self.token = ""
            if self.url.startswith("https://"):
                # Private deployments can provision a trusted PEM for this origin only.
                pem = secret("processing-tls:" + self.url)
                self.context = ssl.create_default_context(cadata=pem or None)
        else:
            # Existing jobs and optional Chat Completions agents can use a legacy key.
            self.credential_name = "processing:" + self.url
            self.token = token or secret(self.credential_name)
            if not isinstance(self.token, str) or not re.fullmatch(r"[!-~]{32,256}", self.token):
                raise ValueError("Enter the server username and password.")

    def _login(self) -> None:
        result = self._post("/login", {"username": self.username, "password": self.password}, 20)
        token = result.get("token")
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise ValueError("Invalid server session.")
        self.token = token

    def request(self, path: str, data: dict | bytes = b"", timeout: int = 20) -> dict:
        renew = bool(self.username and self.token)
        if not self.token:
            self._login()
        try:
            return self._post(path, data, timeout)
        except Unauthorized:
            if not renew:
                raise
            self._login()
            return self._post(path, data, timeout)

    def _post(self, path: str, data: dict | bytes, timeout: int) -> dict:
        url = urlsplit(self.url)
        body = data if isinstance(data, bytes) else json.dumps(data, allow_nan=False).encode()
        headers = {} if path == "/login" else {"Authorization": "Bearer " + self.token}
        try:
            connection = (
                HTTPSConnection(url.hostname, url.port, timeout=timeout, context=self.context)
                if url.scheme == "https"
                else HTTPConnection(url.hostname, url.port, timeout=timeout)
            )
            with closing(connection) as client:
                client.request("POST", path, body, headers)
                response = client.getresponse()
                if response.status in (502, 503, 504, 429):
                    raise Offline
                if response.status == 409:
                    raise ArchiveConflict("This meeting was edited in the server archive.")
                if response.status == 401:
                    if self.username:
                        raise Unauthorized("Check the server username and password in Settings.")
                    raise Unauthorized("Check the processing server key in Settings.")
                if response.status != 200:
                    raise ValueError(f"Processing server returned HTTP {response.status}.")
                raw = response.read(MAX_RESULT + 1)
        except ssl.SSLCertVerificationError as exc:
            raise ValueError("The processing server certificate is not trusted.") from exc
        except (OSError, HTTPException) as exc:
            raise Offline from exc
        if len(raw) > MAX_RESULT:
            raise ValueError("The server result is too large.")
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError("Invalid server response.")
        return result

    def upload(self, source: Path, kind: str, progress) -> str:
        size = source.stat().st_size
        key = digest(source)
        route = f"/files/{kind}/{key}"
        reply = self.request(route, timeout=90)
        minimum = 0
        with source.open("rb") as stream:
            while "sha256" not in reply:
                offset = reply.get("offset")
                if type(offset) is not int or not minimum <= offset < size:
                    raise ValueError("Invalid upload offset.")
                progress(offset / size)
                stream.seek(offset)
                chunk = stream.read(CHUNK)
                if not chunk:
                    raise ValueError("The source changed during upload.")
                minimum = offset + len(chunk)
                reply = self.request(f"{route}/{offset}/{size}", chunk, timeout=90)
        if reply["sha256"] != key:
            raise ValueError("Server checksum mismatch. The original has been kept.")
        progress(1)
        return key

    def compute(self, audio: str, model: str, speakers: int, progress) -> dict:
        while True:
            result = self.request("/process", {
                "audio": audio, "model": model, "speakers": speakers,
            })
            if "progress" not in result:
                return result
            value = result["progress"]
            if not isinstance(value, (int, float)) or not 0 <= value <= 1:
                raise ValueError("Invalid server progress.")
            progress(value)
            time.sleep(2)

    def transcribe(self, audio: Path, source: Path, job: dict, progress, store):
        target = job["remote"]
        flac = audio.with_suffix(".flac.part")
        try:
            subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-y", "-i", str(audio),
                "-f", "flac", str(flac),
            ], check=True, creationflags=NO_WINDOW, stderr=subprocess.DEVNULL)
            target["audio"] = self.upload(
                flac, "audio", lambda p: progress(.04 + p * .08, "upload"),
            )
        finally:
            flac.unlink(missing_ok=True)
        if target["video"] and source.suffix.lower() in {".webm", ".mp4", ".mkv", ".mov"}:
            target["original"] = self.upload(
                source, "video", lambda p: progress(.12 + p * .22, "upload"),
            )
            target["verified"] = time.time()
        store.patch(job["id"], expected="running", remote=target)
        if target.get("archive"):
            self.request("/api/register", {
                "id": job["id"], "title": job["title"], "started": job["started"],
                "audio": target["audio"], "original": target.get("original", ""),
                "ext": source.suffix.lower()[1:], "model": job["model"],
                "speakers": (job.get("speaker_count") or -1) if job.get("diarize") else 0,
            })
        result = self.compute(
            target["audio"], job["model"], 0, lambda p: progress(.34 + p * .57, "transcribe"),
        )
        doc = transcript_from_dict(result)
        if doc.model_name != job["model"]:
            raise ValueError("The processing server returned the wrong model.")
        doc.source_path = str(audio)
        doc.metadata = {"engine": "onnx-asr", "word_timestamps": "recording"}
        return doc

    def diarize(self, job, prior, progress):
        result = self.compute(
            job["remote"]["audio"], job["model"], job["speaker_count"] or -1, progress,
        )
        turns = result["turns"]
        doc = transcript_from_dict(prior)
        assign_speaker_turns(doc.segments, turns)
        doc.metadata["speaker_turns"] = turns
        return transcript_to_dict(doc)
