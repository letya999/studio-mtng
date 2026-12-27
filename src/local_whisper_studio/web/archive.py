from __future__ import annotations

import math
import re
import shutil
import subprocess
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4

from ..desktop.meeting_data import merged_lines
from ..desktop.model_manager import model_catalog
from ..desktop.processing_server import MODELS
from ..desktop.remote import digest
from ..diarization import assign_speaker_turns
from ..settings import DEFAULT_MODEL, MODELS_DIR
from ..storage import transcript_from_dict, transcript_to_dict
from . import workspace
from .repository import Conflict, Repository
from .workspace import metadata, text

FORMATS = {
    "webm": "matroska", "mkv": "matroska", "mp4": "mov", "mov": "mov", "m4a": "mov",
    "wav": "wav", "mp3": "mp3", "flac": "flac", "ogg": "ogg", "aac": "aac",
}


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{32}", value):
        raise ValueError("Invalid meeting")
    return value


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
        segment = {"start": start, "end": end, "speaker": text(row["speaker"], 256),
                   "text": text(row["text"], 50_000)}
        if row.get("person_id"):
            segment["person_id"] = identifier(row["person_id"])
        if row.get("speaker_id"):
            segment["speaker_id"] = text(row["speaker_id"], 256)
        result.append(segment)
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
        self.stages = {}
        self.journal = deque(maxlen=2000)
        self.log_lock = Lock()
        self.merge_lock = Lock()
        self.log("server.started")
        self.refresh_models()

    def refresh_models(self):
        fields = ("id", "role", "ready", "bytes", "languages", "label", "quantization",
                  "version", "quality")
        self.models = [{k: m[k] for k in fields if k in m} for m in model_catalog(MODELS_DIR)]

    def log(self, event, *, error=None, **details):
        # Only controlled event names and technical metadata, never request or error text.
        if error:
            details["errorType"] = type(error).__name__
        with self.log_lock:
            self.journal.appendleft({
                "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
                "source": "system", "event": event, "level": "error" if error else "info",
                "details": details,
            })

    def stage(self, row, name):
        key = row["id"]
        self.stages[key] = name
        self.progress[key] = 0
        self.log("jobStage", job=key, stage=name, model=row.get("model", ""))

    def media(self, key, kind):
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid file")
        path = self.server.root / (key + (".flac" if kind == "audio" else ".video"))
        if not path.is_file():
            raise ValueError("Missing media")
        return path

    def publish(self, row, data):
        if (row["edited"] or row["audio"] != data.get("audio", "")
                or row["state"] in {"trash", "cancelled"}):
            raise Conflict
        segments = lines(data["segments"])
        summary = text(data["summary"] if row.get("imported") else data.get("summary", ""),
                       1_048_576)
        updated = {
            **row, **metadata(data, row), "title": text(data["title"], 500) or row["title"],
            "state": "ready", "segments": segments, "duration": max(s["end"] for s in segments),
            "summary": summary or highlights(segments), "excerpt": not summary,
        }
        return row if updated == row else self.repo.save(updated)

    def register(self, data, *, imported=False):
        key = identifier(data["id"])
        audio = data.get("audio", "")
        original = data.get("original", "")
        ext = data.get("ext", "")
        text_only = imported and data.get("text_only") is True
        if text_only and (audio != "" or original != ""):
            raise ValueError("Text-only imports cannot include media.")
        if imported and not text_only and not audio:
            raise ValueError("Missing audio")
        if audio:
            self.media(audio, "audio")
        if original:
            self.media(original, "video")
        if (not text_only and not audio and not original) or (original and ext not in FORMATS):
            raise ValueError("Invalid source")
        try:
            existing = self.repo.get(key)
        except KeyError:
            pass
        else:
            if existing["original"] != original or (audio and existing["audio"] != audio):
                raise Conflict
            if imported:
                if not existing.get("imported") or existing["state"] != "ready":
                    raise Conflict
                return self.publish(existing, data)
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
        item = {
            "id": key, "title": title, "started": started.astimezone(UTC).isoformat(),
            "model": model, "speakers": speakers, "state": "queued", "revision": 0,
            "audio": audio, "original": original, "ext": ext if original else "",
            "segments": [], "summary": "", "duration": 0, "edited": False, **metadata(data, {}),
        }
        if item["event"] and "tags" not in data:
            with self.repo.transaction() as run:
                item["tags"] = workspace.tag_state(run)["events"].get(item["event"], [])
        if imported:
            return self.publish({**item, "imported": True}, data)
        row = self.repo.save(item)
        self.wake.set()
        return row

    def command(self, action, data):
        if not isinstance(data, dict):
            raise ValueError("Expected object")
        if action == "list":
            meetings = self.repo.list()
            for row in meetings:
                row["progress"] = self.progress.get(row["id"], 0)
                if row["state"] == "running":
                    row["stage"] = self.stages.get(row["id"])
            with self.repo.transaction() as run:
                events = workspace.records(run, "calendar")
                tags = workspace.tag_state(run)
            return {"meetings": meetings, "free": shutil.disk_usage(self.server.root).free,
                    "events": events, "tagState": tags, "models": self.models,
                    "defaultModel": DEFAULT_MODEL}
        if action == "mergeRecordings":
            if not self.merge_lock.acquire(blocking=False):
                raise Conflict
            try:
                return self.merge(data)
            finally:
                self.merge_lock.release()
        if action in workspace.COMMANDS:
            return workspace.command(self.repo, action, data)
        if action == "import":
            return self.register(data, imported=True)
        if action == "register":
            return self.register(data)
        key = identifier(data["id"])
        row = self.repo.get(key)
        if action == "get":
            return row
        if action == "sync":
            return self.publish(row, data)
        if type(data.get("revision")) is not int or data["revision"] != row["revision"]:
            raise Conflict
        state = row["state"]
        if action == "cancel" and state in {"queued", "running"}:
            return self.repo.save({**row, "state": "cancelled"})
        if action == "trash" and state in {"cancelled", "failed", "ready"}:
            return self.repo.save({**row, "previous": state, "state": "trash"})
        if action == "restore" and state == "trash":
            return self.repo.save({**row, "state": row["previous"]})
        if action == "reprocess" and state == "ready" and (row["audio"] or row["original"]):
            return self.register({
                **row, "id": uuid4().hex, "model": data["model"], "speakers": data["speakers"],
            })
        if action == "versions":
            with self.repo.transaction() as run:
                return [v for v, in run(
                    "SELECT revision FROM revisions WHERE id=? ORDER BY revision DESC", (key,),
                ).fetchall()]
        if action == "revert" and state == "ready":
            import json
            with self.repo.transaction() as run:
                saved = run("SELECT info, content FROM revisions WHERE id=? AND revision=?",
                            (key, data["version"])).fetchone()
            if not saved:
                raise ValueError
            return self.repo.save({**json.loads(saved[0]), **json.loads(saved[1]),
                                   "edited": True, "revision": row["revision"]})
        if action == "retry" and state in {"failed", "cancelled"}:
            row.pop("failedStage", None)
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
                **row, **metadata(data, row), "title": text(data["title"], 500) or row["title"],
                "segments": updated, "summary": text(data["summary"], 1_048_576), "edited": True,
                "excerpt": row.get("excerpt", False) and data["summary"] == row["summary"],
            })
        raise ValueError("Invalid action")

    def merge(self, data):
        ids = data["ids"]
        if not isinstance(ids, list) or len(ids) != 2 or ids[0] == ids[1]:
            raise ValueError
        title = workspace.required(data["title"], 300)
        parts = [self.repo.get(identifier(key)) for key in ids]
        if any(p["state"] != "ready" or not p["audio"] for p in parts):
            raise ValueError
        if data["revisions"] != [p["revision"] for p in parts]:
            raise Conflict
        segments, groups = [], {}
        ffmpeg = ["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-protocol_whitelist", "file"]
        pcm = ["-f", "s16le", "-ar", "16000", "-ac", "1"]
        with TemporaryDirectory(dir=self.server.root) as folder:
            raw = Path(folder) / "combined.pcm"
            output = Path(folder) / "combined.flac"
            # Measure decoded samples. A transcript can end before the audio does.
            with raw.open("wb") as stream:
                for part in parts:
                    source = self.media(part["audio"], "audio")
                    start = stream.tell()
                    offset = start / 32000
                    limit = min(604800 * 32000 - stream.tell(),
                                (shutil.disk_usage(folder).free - 1024**3 - stream.tell()) // 2)
                    if limit <= 0:
                        raise ValueError
                    subprocess.run([
                        *ffmpeg, "-f", "flac", "-i", str(source), "-map", "0:a:0",
                        *pcm, "-fs", str(limit), "pipe:1",
                    ], check=True, stdout=stream, stderr=subprocess.DEVNULL, timeout=180)
                    duration = stream.tell() / 32000
                    if duration <= offset or stream.tell() - start >= limit:
                        raise ValueError
                    segments.extend(merged_lines(
                        part["id"], part["segments"], offset, duration, groups,
                    ))
            segments = lines(segments)
            subprocess.run([*ffmpeg, *pcm, "-i", str(raw), str(output)], check=True,
                           stderr=subprocess.DEVNULL, timeout=180)
            if not all(self.repo.current(p) for p in parts):
                raise Conflict
            audio = digest(output)
            output.replace(self.server.root / (audio + ".flac"))
        events = {p["event"] for p in parts if p.get("event")}
        result = self.repo.save({
            "id": uuid4().hex, "title": title, "started": min(p["started"] for p in parts),
            "model": parts[0]["model"], "speakers": 0, "state": "ready", "revision": 0,
            "audio": audio, "original": "", "ext": "", "segments": segments,
            "duration": duration, "summary": highlights(segments), "excerpt": True,
            "edited": True, "event": events.pop() if len(events) == 1 else "",
            "tags": [], "notes": "", "attendees": parts[0].get("attendees", ""),
        })
        self.log("recordingsMerged", job=result["id"])
        return {"id": result["id"]}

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
            if not self.repo.current(row):
                raise Conflict
        raise InterruptedError

    def transcribe(self, row):
        self.stage(row, "transcribe")
        raw = self.compute(row, 0)
        if row["speakers"]:
            self.stage(row, "diarize")
            doc = transcript_from_dict(raw)
            assign_speaker_turns(doc.segments, self.compute(row, row["speakers"])["turns"])
            raw = transcript_to_dict(doc)
        segments = lines(raw["segments"])
        self.repo.save({**row, "state": "ready", "duration": raw["duration"],
                        "segments": segments, "summary": highlights(segments), "excerpt": True})

    def process(self, key):
        row = self.repo.get(key)
        if row["state"] not in ("queued", "running"):
            return
        row = self.repo.save({**row, "state": "running"})
        started = monotonic()
        try:
            if not row["audio"]:
                self.stage(row, "extract")
                row = self.convert(row)
            self.transcribe(row)
            self.log("transcribed", job=key, model=row["model"],
                     durationMs=round((monotonic() - started) * 1000))
        except Conflict:
            self.log("queueInterrupted", job=key, stage=self.stages.get(key))
            raise
        except Exception as exc:
            if not self.closed.is_set():
                stage = self.stages.get(key, "transcribe")
                self.repo.save({**row, "state": "failed", "failedStage": stage})
                self.log("jobFailed", job=key, stage=stage, error=exc,
                         durationMs=round((monotonic() - started) * 1000))
        finally:
            self.stages.pop(key, None)
            self.progress.pop(key, None)

    def work(self):
        while not self.closed.is_set():
            self.wake.clear()
            try:
                key = self.repo.pending()
                if not key:
                    self.wake.wait(10)
                    continue
                self.process(key)
            except Conflict:
                # A cancellation or another worker owns the newer revision.
                continue
            except Exception as exc:
                print("Queue unavailable", type(exc).__name__, flush=True)
                self.closed.wait(5)
