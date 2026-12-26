from __future__ import annotations

import math
import re
import shutil
import subprocess
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread

from ..desktop.processing_server import MODELS
from ..desktop.remote import digest
from ..diarization import assign_speaker_turns
from ..settings import DEFAULT_MODEL
from ..storage import transcript_from_dict, transcript_to_dict
from .repository import Conflict, Repository

FORMATS = {
    "webm": "matroska", "mkv": "matroska", "mp4": "mov", "mov": "mov", "m4a": "mov",
    "wav": "wav", "mp3": "mp3", "flac": "flac", "ogg": "ogg", "aac": "aac",
}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Invalid meeting")
    return value


def text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError("Invalid text")
    return value.strip()


def lines(values):
    if not isinstance(values, list) or not 0 < len(values) <= 100_000:
        raise ValueError("Missing transcript")
    result = []
    for row in values:
        start, end = row["start"], row["end"]
        if not all(type(t) in (float, int) and math.isfinite(t) for t in (start, end)) or not (
            0 <= start <= end <= 604800
        ):
            raise ValueError("Invalid timestamp")
        result.append({"start": start, "end": end, "speaker": text(row["speaker"], 256),
                       "text": text(row["text"], 50_000)})
    return result


def highlights(segments):
    """Extract verbatim lines about decisions or action items without external providers."""
    candidates = [s["text"].strip() for s in segments if s["text"].strip()]
    pattern = re.compile(
        r"решил|договорил|задач|срок|нужно|итог|сдела|decid|agreed|action|will", re.I,
    )
    important = [s for s in candidates if pattern.search(s)]
    chosen = list(dict.fromkeys(important or candidates))
    return "\n".join("- " + s for s in chosen[:8])[:32_000]


class Archive:
    def __init__(self, server, repo: Repository):
        self.server = server
        self.repo = repo
        self.wake = Event()
        self.closed = Event()
        self.worker = Thread(target=self.work, daemon=True)
        self.progress = {}

    def media(self, key, kind):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid file")
        path = self.server.root / (key + (".flac" if kind == "audio" else ".video"))
        if not path.is_file():
            raise ValueError("Missing media")
        return path

    def register(self, data):
        key = identifier(data["id"])
        audio = data.get("audio", "")
        original = data.get("original", "")
        ext = data.get("ext", "")
        if audio:
            self.media(audio, "audio")
        if original:
            self.media(original, "video")
        if (not audio and not original) or (original and ext not in FORMATS):
            raise ValueError("Invalid source")
        try:
            existing = self.repo.get(key)
        except KeyError:
            pass
        else:
            if existing["original"] != original or (audio and existing["audio"] != audio):
                raise Conflict
            return existing
        model = data.get("model", DEFAULT_MODEL)
        speakers = data.get("speakers", 0)
        if model not in MODELS or type(speakers) is not int or not -1 <= speakers <= 30:
            raise ValueError("Invalid model or speaker count")
        title = text(data["title"], 500)
        if not title:
            raise ValueError("Missing title")
        started = datetime.fromisoformat(data["started"]) if data.get("started") else (
            datetime.now(UTC)
        )
        row = self.repo.save({
            "id": key, "title": title, "started": started.astimezone(UTC).isoformat(),
            "model": model, "speakers": speakers, "state": "queued", "revision": 0,
            "audio": audio, "original": original, "ext": ext if original else "",
            "segments": [], "summary": "", "duration": 0, "edited": False,
        })
        self.wake.set()
        return row

    def command(self, action, data):
        if not isinstance(data, dict):
            raise ValueError("Expected object")
        if action == "list":
            meetings = self.repo.list()
            for row in meetings:
                row["progress"] = self.progress.get(row["id"], 0)
            return {"meetings": meetings, "free": shutil.disk_usage(self.server.root).free}
        if action == "register":
            return self.register(data)
        key = identifier(data["id"])
        row = self.repo.get(key)
        if action == "get":
            return row
        if action == "sync":
            if row["edited"] or row["audio"] != data["audio"]:
                raise Conflict
            row["segments"] = lines(data["segments"])
            row["title"] = text(data["title"], 500) or row["title"]
            row["duration"] = max(s["end"] for s in row["segments"])
            row["state"] = "ready"
            summary = text(data.get("summary", ""), 1_048_576)
            row["summary"] = summary or highlights(row["segments"])
            row["excerpt"] = not summary
            return self.repo.save(row)
        if data.get("revision") != row["revision"]:
            raise Conflict
        if action == "retry" and row["state"] == "failed":
            result = self.repo.save({**row, "state": "queued"})
            self.wake.set()
            return result
        if action == "save" and row["state"] == "ready":
            updated = lines(data["segments"])
            if [(s["start"], s["end"]) for s in updated] != [
                (s["start"], s["end"]) for s in row["segments"]
            ]:
                raise ValueError("Timing changed")
            return self.repo.save({
                **row, "title": text(data["title"], 500) or row["title"],
                "segments": updated, "summary": text(data["summary"], 1_048_576), "edited": True,
                "excerpt": row.get("excerpt", False) and data["summary"] == row["summary"],
            })
        raise ValueError("Invalid action")

    def convert(self, row):
        source = self.media(row["original"], "video")
        with TemporaryDirectory(dir=self.server.root) as folder:
            output = Path(folder) / "audio.flac"
            subprocess.run([
                "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file",
                "-f", FORMATS[row["ext"]], "-i", str(source), "-vn", "-ac", "1",
                "-ar", "16000", "-map_metadata", "-1", "-sample_fmt", "s16", str(output),
            ], check=True, timeout=3600, stderr=subprocess.DEVNULL)
            key = digest(output)
            output.replace(self.server.root / (key + ".flac"))
            return self.repo.save({**row, "audio": key})

    def compute(self, row, speakers):
        while not self.closed.is_set():
            result = self.server.process(row["audio"], row["model"], speakers)
            if "progress" not in result:
                return result
            self.progress[row["id"]] = result["progress"]
            self.closed.wait(.5)
        raise InterruptedError

    def process(self, row):
        if not row["audio"]:
            row = self.convert(row)
        raw = self.compute(row, 0)
        if row["speakers"]:
            doc = transcript_from_dict(raw)
            assign_speaker_turns(doc.segments, self.compute(row, row["speakers"])["turns"])
            raw = transcript_to_dict(doc)
        segments = lines(raw["segments"])
        self.repo.save({**row, "state": "ready", "duration": raw["duration"],
                        "segments": segments, "summary": highlights(segments), "excerpt": True})

    def work(self):
        while not self.closed.is_set():
            self.wake.clear()
            try:
                key = self.repo.pending()
                if not key:
                    self.wake.wait(10)
                    continue
                row = self.repo.get(key)
                if row["state"] not in ("queued", "running"):
                    continue
                row = self.repo.save({**row, "state": "running"})
                try:
                    self.process(row)
                except Conflict:
                    pass
                except Exception:
                    if not self.closed.is_set():
                        item = self.repo.get(key)
                        if item["state"] == "running":
                            with suppress(Conflict):
                                self.repo.save({**item, "state": "failed"})
                finally:
                    self.progress.pop(key, None)
            except Exception as exc:
                print("Queue unavailable", type(exc).__name__, flush=True)
                self.closed.wait(5)
