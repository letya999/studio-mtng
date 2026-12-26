from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from ..audio import preview_filename
from .jobs import Jobs
from .media_files import material_name, md5_file, media_stem, rename_material
from .meeting_data import (
    attach_materials,
    validate_metadata,
)
from .store import Record
from .summaries import Summaries

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov"}


class Materials:
    def __init__(self, jobs: Jobs, summaries: Summaries, emit: Callable) -> None:
        self.jobs = jobs
        self.store = jobs.store
        self.paths = jobs.paths
        self.emit = emit
        self.summaries = summaries
        self.pending_material_names: set[str] = set()
        self.export_progress: Record = {}

    def link_meeting(self, id: str, metadata: Record) -> Record:
        with self.jobs.material_lock:
            return self._link_meeting(id, metadata)

    def _link_meeting(self, id: str, metadata: Record) -> Record:
        job = self.store.job(id)
        meeting_keys = {"title", "description", "attendees", "meeting_url", "event_key"}
        fields = validate_metadata({
            key: value for key, value in (metadata or {}).items() if key in meeting_keys
        })
        event_key = fields.get("event_key")
        if event_key == "local":
            event_key = f"local:{id}"
            fields["event_key"] = event_key
        event = self.store.record("events", event_key) if (
            event_key and not str(event_key).startswith("local:")
        ) else {}
        if event:
            for key in ("title", "description", "attendees", "meeting_url"):
                fields.setdefault(key, event.get(key) or ([] if key == "attendees" else ""))
        allowed = {"title", "description", "attendees", "meeting_url", "event_key"}
        patch = {key: value for key, value in fields.items() if key in allowed}
        if "event_key" in patch:
            patch["attendee_contacts"] = event.get("attendee_contacts", [])
        if "event_key" in patch and not patch["event_key"]:
            patch["event_key"] = None
        self.store.patch(id, **patch)
        current = self.store.job(id)
        if current["title"] != job["title"]:
            self.pending_material_names.add(id)
            try:
                self.refresh_material_names(id, strict=patch.keys() == {"title"})
            except (OSError, ValueError):
                self.store.patch(id, title=job["title"])
                self.pending_material_names.discard(id)
                raise
        if event_key and not str(event_key).startswith("local:"):
            self.store.copy_event_tags_to_recording(id, str(event_key))
        if event and current["diarization_state"] == "ready":
            profiles = self.jobs.transcripts.participant_profiles(
                current
            ) - self.jobs.transcripts.participant_profiles(job)
            if profiles and any(
                example["person_id"] in profiles
                for example in self.store.voice_examples(exclude=id, limit=1)
            ):
                with suppress(ValueError):
                    self.jobs.inference.recognize_speakers(id)
        return self.store.job(id)

    def refresh_material_names(self, id: str, *, strict: bool = False) -> None:
        if id not in self.pending_material_names:
            return
        try:
            if self.name_materials(self.store.job(id), refresh=True):
                self.pending_material_names.discard(id)
        except (OSError, ValueError) as error:
            if strict:
                raise
            self.emit("materialNamingFailed", {"id": id, "errorType": type(error).__name__})

    def finish_summary(self, id: str, token: str, markdown: str = "", error: str = "") -> Record:
        with self.jobs.material_lock:
            result = self.summaries.finish(id, token, markdown, error)
            if result["status"] == "cancelled":
                return result
            self.refresh_material_names(id)
            result = self.summaries.get(id) or result
        failed = result["status"] == "failed"
        agent = result.get("agent_id", "")
        self.emit("summaryFailed" if failed else "summaryReady", {
            "id": id, "stage": agent if agent.startswith("cli:") else "configured-agent",
            "message": result.get("error") if failed else None,
        })
        return result

    def prepare_summary(self, **fields) -> Record:
        with self.jobs.material_lock:
            return self.summaries.prepare(**fields)

    def name_materials(self, job: Record, *, refresh: bool = False) -> bool:
        id = job["id"]
        if (
            not re.fullmatch(r"[a-f0-9]{32}", id) or job["state"] == "running"
            or job["diarization_state"] == "running"
            or self.jobs.inference.recognition_pending(id)
            or any(upload["id"] == id for upload in self.export_progress.copy().values())
            or self.summaries._optional("meeting_summaries", id).get("status") == "running"
        ):
            return False
        recordings = self.paths.recordings_dir.resolve() / id
        outputs = self.paths.outputs_dir.resolve() / id
        stem = media_stem(job)
        changes: Record = {}
        moves: list[tuple[Path, Path]] = []

        def move(path: Path, name: str, root: Path) -> Path:
            target = rename_material(path, name, root)
            if target.name != path.name:
                moves.append((path, target))
            return target

        try:
            source = Path(job["source"])
            if job["origin"] == "native" and job["capture_state"] == "complete":
                source = move(source, material_name(job, source.suffix, "video"), recordings)
                if str(source) != job["source"]:
                    changes["source"] = str(source)
            result = Path(job["result"]) if job["result"] else None
            legacy = job["stem"]
            if (result and result.parent == outputs and result.is_file()
                    and (result.name != stem + ".md" or legacy != stem)):
                result = move(result, material_name(job, ".md", "transcript"), outputs)
                for ext in (".txt", ".json"):
                    old = outputs / ((legacy or Path(job["result"]).stem) + ext)
                    if old.name not in {"speech.json", "diarized.json"}:
                        move(old, stem + ext, outputs)
                changes.update(result=str(result), stem=stem)
            summary = self.summaries._optional("meeting_summaries", id)
            changed_summary = None
            if summary.get("path") and summary.get("status") == "ready":
                previous = Path(summary["path"])
                if previous.parent == outputs and previous.is_file():
                    target = move(previous, material_name(job, ".md", "summary"), outputs)
                    if target.name != previous.name:
                        changed_summary = {**summary, "path": str(target)}
                        if summary.get("output_path") == str(previous):
                            changed_summary["output_path"] = str(target)
            if (refresh or changes) and result and result.parent == outputs and result.is_file():
                speech = outputs / "speech.json"
                if speech.is_file():
                    raw = json.loads(speech.read_text(encoding="utf-8"))
                    self.jobs.transcripts.publish({**job, **changes}, raw)
            if changes or changed_summary:
                self.store.update_material_paths(id, changes, changed_summary)
        except Exception:
            for previous, target in reversed(moves):
                if not previous.exists():
                    target.rename(previous)
            raise
        return True

    def edit_transcript_line(self, id: str, **fields) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before editing the transcript.")
        self.jobs.transcripts.edit_transcript_line(id, **fields)

    def edit_transcript_lines(self, id: str, **fields) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before editing the transcript.")
        self.jobs.transcripts.edit_transcript_lines(id, **fields)

    def recognize_speakers(self, id: str) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before recognizing speakers.")
        self.jobs.inference.recognize_speakers(id)

    def remove_transcript(self, id: str) -> str | None:
        if any(upload["id"] == id for upload in list(self.export_progress.values())):
            raise ValueError("Wait for the export to finish before deleting the transcript.")
        return self.jobs.remove_transcript(id)

    def remove_recording(self, id: str, include_source: bool = False) -> list[str]:
        if type(include_source) is not bool:
            raise ValueError("Choose whether to remove the original file.")
        with self.jobs.material_lock:
            if any(item["id"] == id for item in self.export_progress.copy().values()):
                raise ValueError("Wait for the export to finish before deleting the recording.")
            if self.summaries._optional("meeting_summaries", id).get("status") == "running":
                raise ValueError("Cancel the recording’s summary before deleting it.")
            return self.jobs._delete_recording_when_idle(id, include_source)

    def materials(self, id: str) -> Record:
        job = self.store.job(id)
        jobs = [dict(job)]
        summaries = self.summaries.snapshot(jobs)
        attach_materials(jobs, [], summaries, self.store.records("uploads"))
        job = jobs[0]
        def local(value):
            return str(Path(value).resolve()) if value and Path(value).is_file() else None
        audio = self.paths.recordings_dir / id / "audio_16k_mono.wav"
        return {
            "id": id,
            "transcript_path": local(job.get("transcript_path")),
            "summary_path": local(job.get("summary_path")),
            "video_path": local(job.get("video_path")),
            "video_url": job.get("video_url") or None,
            "audio_path": str(audio.resolve()) if audio.is_file() else None,
        }

    def transcript(self, id: str) -> Record:
        content = self.jobs.transcripts.transcript(id)
        job = content["job"]
        with suppress(ValueError):
            capture_id = job.get("capture_id") or id
            content["meeting_panel"] = self.store.record("meeting_panels", capture_id)
        attach_materials(
            [job], [], self.summaries.snapshot([job]), self.store.records("uploads")
        )
        content["exports"] = []
        digest = None
        for row in self.store.records("uploads"):
            visible = any(row.get(k) for k in ("complete", "pending", "error"))
            if row.get("job") != id or not visible:
                continue
            fields = ("kind", "path", "url", "destination", "name", "pending", "error")
            export = {k: row[k] for k in fields if k in row}
            export["verified"] = all(
                row.get(field) for field in ("complete", "url", "file_id", "verified_digest")
            )
            if row.get("url") and row["kind"] == "transcript" and job.get("result"):
                path = Path(job["result"])
                if digest is None and path.is_file():
                    digest = md5_file(path)
                verified = row.get("verified_digest") or row.get("digest")
                export["stale"] = bool(digest and verified and digest != verified)
            content["exports"].append(export)
        content["audio"] = self.media(id) is not None
        content["source_available"] = Path(content["job"]["source"]).is_file()
        content["removable_video"] = self.removable_video(content["job"])
        return content

    @staticmethod
    def removable_video(job: Record) -> bool:
        path = Path(job["source"])
        return (
            job["origin"] != "history"
            and not path.is_symlink()
            and path.suffix.lower() in VIDEO_EXTENSIONS
            and path.is_file()
        )

    def media(self, id: str, preview: bool = False, track: int | None = None) -> str | None:
        self.store.job(id)
        if track is not None and (not isinstance(track, int) or not 0 <= track <= 15):
            raise ValueError("Choose an audio track between 1 and 16")
        name = preview_filename(track) if preview else "audio_16k_mono.wav"
        audio = self.paths.recordings_dir / id / name
        return str(audio) if audio.is_file() else None
