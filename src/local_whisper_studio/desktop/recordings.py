from __future__ import annotations

import contextlib
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import NAMESPACE_URL, uuid4, uuid5

from ..audio import (
    media_duration,
)
from ..settings import SUPPORTED_EXTENSIONS
from ..storage import transcript_from_dict
from .calendar import infer_media_interval, utc
from .media_files import (
    material_name,
    media_fingerprint,
    media_stem,
    rename_material,
)
from .store import Record

if TYPE_CHECKING:
    from .jobs import Jobs


class Recordings:
    def __init__(self, jobs: Jobs) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.emit = jobs.emit

    def _metadata_fields(self, metadata: Record) -> Record:
        fields: Record = {}
        event_key = metadata.get("event_key")
        if isinstance(event_key, str) and event_key and not event_key.startswith("local:"):
            try:
                event = self.store.record("events", event_key)
            except ValueError:
                event = {}
            for key in ("description", "attendees", "attendee_contacts", "meeting_url"):
                if event.get(key) not in (None, ""):
                    fields[key] = event[key]
            if event.get("title"):
                fields["title"] = event["title"]
        limits = {"title": 160, "description": 32000, "meeting_url": 2048, "event_key": 40}
        for key, limit in limits.items():
            value = metadata.get(key)
            if isinstance(value, str) and len(value) <= limit and (value or key == "event_key"):
                fields[key] = value or None
        people = metadata.get("attendees")
        if isinstance(people, list) and len(people) <= 100:
            fields["attendees"] = [str(person)[:160] for person in people]
        fields["summary_requested"] = int(metadata.get("summarize") is True)
        if type(metadata.get("diarize")) is bool:
            fields["diarize"] = int(metadata["diarize"])
        return fields

    def _auto_queue(self, id: str) -> None:
        with contextlib.suppress(ValueError, KeyError):
            self.jobs.queue(id, {"model": self.store.settings().get("model")})

    def native_finished(self, id: str) -> Record:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        try:
            return self.store.job(id)
        except ValueError:
            pass
        directory = self.jobs.paths.recordings_dir / id
        source = directory / "source.webm"
        metadata = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
        started = datetime.fromisoformat(metadata["started"])
        ended = datetime.fromtimestamp(source.stat().st_mtime, UTC)
        fields = self._metadata_fields(metadata.get("metadata") or {})
        title = fields.pop("title", None) or (
            "Screen recording" if metadata["mode"] == "screen" else "Microphone recording"
        )
        added = self.store.add_job(
            id=id, source=str(source), started=utc(started), ended=utc(max(started, ended)),
            title=title, origin="native", capture_id=id, capture_state="complete", **fields,
        )
        if added:
            with contextlib.suppress(OSError):
                self.name_native_source(self.store.job(id))
            self._auto_queue(id)
            self.emit("recorded", {"id": id})
        return self.store.job(id)

    def name_native_source(self, job: Record) -> str:
        source = Path(job["source"])
        if job["origin"] != "native" or job["capture_state"] != "complete":
            return str(source)
        if not re.fullmatch(r"[a-f0-9]{32}", job["id"]):
            return str(source)
        folder = self.jobs.paths.recordings_dir.resolve() / job["id"]
        target = rename_material(source, material_name(job, source.suffix, "video"), folder)
        if target.name != source.name:
            try:
                self.store.patch(job["id"], source=str(target))
            except Exception:
                target.rename(source)
                raise
        return str(target)

    def native_interrupted(self, id: str) -> Record:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Invalid recording ID.")
        try:
            return self.store.job(id)
        except ValueError:
            pass
        directory = self.jobs.paths.recordings_dir / id
        source = directory / "source.webm.part"
        metadata = json.loads((directory / "capture.json").read_text(encoding="utf-8"))
        started = datetime.fromisoformat(metadata["started"])
        ended = datetime.fromtimestamp(source.stat().st_mtime, UTC)
        fields = self._metadata_fields(metadata.get("metadata") or {})
        title = fields.pop("title", None) or "Interrupted recording"
        added = self.store.add_job(
            id=id, source=str(source), started=utc(started), ended=utc(max(started, ended)),
            title=title, origin="native", capture_id=id, capture_state="incomplete",
            state="failed",
            error="The recording file was not closed before studio-mtng stopped. "
                  "The partial file was kept; retry transcription or delete the recording.",
            **fields,
        )
        if added:
            self.emit("recorded", {"id": id})
        return self.store.job(id)

    def remember_duration(self, job: Record, duration: float) -> None:
        updates = {"audio_duration": duration}
        if job["origin"] == "file" and job["started"] == job["ended"]:
            end = datetime.fromisoformat(job["ended"])
            updates["started"] = utc(end - timedelta(seconds=duration))
        self.store.patch(job["id"], **updates)
        job.update(updates)

    @staticmethod
    def media_path(job: Record) -> Path | None:
        for value in (job.get("source"), job.get("renamed_to")):
            if value:
                path = Path(value)
                if path.is_file():
                    return path
        return None

    def _fingerprint_job(self, job: Record) -> str | None:
        path = self.media_path(job)
        if not path:
            return None
        try:
            fingerprint = media_fingerprint(path)
        except OSError:
            return None
        self.store.backfill_fingerprint(job["id"], fingerprint)
        job["fingerprint"] = fingerprint
        return fingerprint

    def _find_fingerprint(self, fingerprint: str) -> Record | None:
        existing = self.store.find_fingerprint(fingerprint)
        if existing:
            return existing
        try:
            size = int(fingerprint.split(":", 1)[0])
        except (ValueError, IndexError):
            return None
        for job in self.store.jobs():
            if job.get("fingerprint"):
                continue
            path = self.media_path(job)
            try:
                if not path or path.stat().st_size != size:
                    continue
            except OSError:
                continue
            if self._fingerprint_job(job) == fingerprint:
                return self.store.job(job["id"])
        return None

    def backfill_fingerprints(self) -> None:
        for job in self.store.jobs():
            if not job.get("fingerprint"):
                self._fingerprint_job(job)

    @staticmethod
    def inspect_media(media: str) -> Record:
        source = Path(media).expanduser().resolve(strict=True)
        if not source.is_file() or source.suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError("Choose a supported audio or video file")
        duration = media_duration(source)
        started, ended, dated = infer_media_interval(source, duration)
        return {
            "path": str(source), "name": source.name, "started": started, "ended": ended,
            "duration": duration, "dated": dated, "fingerprint": media_fingerprint(source),
        }

    def import_media_once(
        self, media: str, meeting: Record | None = None, batch_id: str | None = None
    ) -> tuple[Record, bool]:
        info = self.inspect_media(media)
        source = Path(info["path"])
        existing = self._find_fingerprint(info["fingerprint"]) or self.store.find_source(
            info["path"]
        )
        if existing:
            if not existing.get("fingerprint"):
                self.store.patch(existing["id"], fingerprint=info["fingerprint"])
                existing["fingerprint"] = info["fingerprint"]
            return existing, False
        job_id = uuid4().hex
        fields = {} if meeting is None else {
            "event_key": meeting["id"], "description": meeting["description"],
            "attendees": meeting["attendees"], "meeting_url": meeting.get("meeting_url", ""),
            "attendee_contacts": meeting.get("attendee_contacts", []),
        }
        self.store.add_job(
            id=job_id,
            source=info["path"],
            title=(meeting or {}).get("title") or source.stem,
            started=info["started"],
            ended=info["ended"],
            origin="file",
            audio_duration=info["duration"],
            fingerprint=info["fingerprint"],
            batch_id=batch_id,
            capture_state="complete",
            **fields,
        )
        return self.store.job(job_id), True

    def import_media(self, media: str, meeting: Record | None = None) -> Record:
        return self.import_media_once(media, meeting)[0]

    def locate_source(self, id: str, media: str) -> Record:
        job = self.store.job(id)
        info = self.inspect_media(media)
        if job.get("fingerprint") and job["fingerprint"] != info["fingerprint"]:
            raise ValueError("Choose the same recording file. Its contents do not match.")
        self.store.patch(
            id,
            source=info["path"],
            renamed_to=None,
            fingerprint=info["fingerprint"],
            error=None,
            audio_duration=job["audio_duration"] or info["duration"],
        )
        return self.store.job(id)

    def obs_finished(
        self, media: str, started: str, origin: str, url: str = "",
        capture_id: str | None = None, metadata: Record | None = None,
    ) -> None:
        source = Path(media).resolve(strict=True)
        stat = source.stat()
        duration = media_duration(source)
        file_start, file_end, dated = infer_media_interval(source, duration)
        if dated:
            started, ended = file_start, file_end
        else:
            ended = utc(datetime.now(UTC))
        if self.store.find_source(str(source)):
            return
        job_id = capture_id if capture_id and re.fullmatch(r"[a-f0-9]{32}", capture_id) else None
        job_id = job_id or uuid5(NAMESPACE_URL, f"{source}/{stat.st_size}/{stat.st_mtime_ns}").hex
        fields = self._metadata_fields(metadata or {})
        if url and not fields.get("meeting_url"):
            fields["meeting_url"] = url
        title = fields.pop("title", None) or source.stem
        added = self.store.add_job(
            id=job_id,
            source=str(source),
            title=title,
            started=started,
            ended=ended,
            origin=origin,
            audio_duration=duration,
            capture_id=capture_id,
            capture_state="complete",
            **fields,
        )
        if added:
            self._auto_queue(job_id)
            self.emit("recorded", {"id": job_id})

    def import_history(self, directory: str) -> int:
        imported = 0
        for file in Path(directory).resolve(strict=True).glob("*/transcript.json"):
            try:
                raw = json.loads(file.read_text(encoding="utf-8"))
                transcript = transcript_from_dict(raw)
                source = Path(transcript.source_path)
                date = utc(datetime.fromtimestamp(file.stat().st_mtime, UTC))
                job_id = uuid5(NAMESPACE_URL, str(file)).hex
                if self.store.add_job(
                    id=job_id,
                    source=str(source),
                    title=source.stem or file.parent.name,
                    started=date,
                    ended=date,
                    origin="history",
                    state="ready",
                    progress=1,
                    result=str(file.with_suffix(".md"))
                    if file.with_suffix(".md").is_file()
                    else "",
                    model=transcript.model_name,
                ):
                    job = self.store.job(job_id)
                    base = self.jobs.paths.outputs_dir / job_id
                    base.mkdir(parents=True, exist_ok=True)
                    (base / "speech.json").write_text(
                        json.dumps(raw, ensure_ascii=False), encoding="utf-8"
                    )
                    result = self.jobs.transcripts.publish(job, raw)
                    self.store.patch(job_id, result=result, stem=media_stem(job))
                    imported += 1
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return imported
