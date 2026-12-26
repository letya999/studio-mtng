from __future__ import annotations

import hashlib
import json
import re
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


def configure(store, *, url: str = "", token: str = "", video: bool = False,
              days: int = 0, live: bool = False) -> None:
    if url == "":
        store.save_settings({"processing": {}})
        return
    if type(video) is not bool or type(live) is not bool or type(days) is not int or not (
        days == 0 or video and 1 <= days <= 365
    ):
        raise ValueError("Choose valid server options and a retention period in days.")
    server = Remote(url, token)
    try:
        if server.request("/health").get("protocol") != 1:
            raise ValueError("The server does not support this version.")
    except Offline as exc:
        raise ValueError("Cannot reach the processing server. Check its address.") from exc
    if token:
        save_secret("processing:" + server.url, token)
    store.save_settings({"processing": {
        "url": server.url, "video": video, "days": days, "live": live,
    }})


class Remote:
    def __init__(self, url: str, token: str = ""):
        self.url = origin(url)
        self.token = secret("processing:" + self.url) if token == "" else token
        if not isinstance(self.token, str) or not re.fullmatch(r"[!-~]{32,256}", self.token):
            raise ValueError("Enter a server key of 32–256 printable ASCII characters.")

    def request(self, path: str, data: dict | bytes = b"", timeout: int = 20) -> dict:
        url = urlsplit(self.url)
        connection = HTTPSConnection if url.scheme == "https" else HTTPConnection
        body = data if isinstance(data, bytes) else json.dumps(data, allow_nan=False).encode()
        try:
            with closing(connection(url.hostname, url.port, timeout=timeout)) as client:
                client.request("POST", path, body, {"Authorization": "Bearer " + self.token})
                response = client.getresponse()
                if response.status in (502, 503, 504, 429):
                    raise Offline
                if response.status == 401:
                    raise ValueError("Check the processing server key in Settings.")
                if response.status != 200:
                    raise ValueError(f"Processing server returned HTTP {response.status}.")
                raw = response.read(MAX_RESULT + 1)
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
