from __future__ import annotations

import json
import os
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..audio import preview_filename
from ..settings import DEFAULT_MODEL, AppPaths
from .calendar import TRANSCRIPT_EXTENSIONS, candidates, meeting_files
from .detection import Detection
from .dictation_models import catalog as dictation_catalog
from .google import Google, save_secret, secret
from .jobs import Jobs, copy_safe, material_name, md5_file, media_stem, rename_material
from .obs import OBS, local_obs, obs_host
from .store import Record, Store
from .summaries import Summaries

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov"}


def password_key(host: str) -> str:
    return "obs-password" if local_obs(host) else f"obs-password:{host}"


def validate_zone(value: str) -> None:
    if value != "local":
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Enter an IANA time zone such as Europe/Moscow.") from None



def paths_for(data: Path) -> AppPaths:
    return AppPaths(
        root_dir=data.parent,
        data_dir=data,
        recordings_dir=Path(os.getenv("LWS_RECORDINGS_DIR", data / "recordings")),
        outputs_dir=Path(os.getenv("LWS_OUTPUTS_DIR", data / "outputs")),
        models_dir=Path(os.getenv("LWS_MODELS_DIR", data / "models")),
    )


def task_rows(jobs: list[Record], summaries: Record) -> list[Record]:
    rows = []
    for job in jobs:
        diarization = job.get("diarization_state") or "off"
        transcription_error = job.get("error") or job.get("diarization_error")
        transcription_active = job["state"] in {"queued", "running", "failed"}
        diarization_active = diarization in {"queued", "running", "failed"}
        if not (transcription_active or diarization_active):
            continue
        if job.get("capture_state") == "incomplete":
            action = "retry"
        elif diarization == "failed":
            action = "rediarize"
        elif job["state"] == "failed":
            action = "retry"
        elif job["state"] in {"queued", "running"}:
            action = "cancel"
        else:
            action = ""
        rows.append({
            "id": job["id"] + ":transcription", "job_id": job["id"], "kind": "transcription",
            "title": job["title"], "started": job["started"], "event_key": job.get("event_key"),
            "batch_id": job.get("batch_id"), "state": job["state"], "stage": job.get("stage"),
            "capture_state": job.get("capture_state") or "complete",
            "diarization_state": diarization,
            "diarization_progress": job.get("diarization_progress") or 0,
            "progress": job.get("progress") or 0,
            "audio_duration": job.get("audio_duration"),
            "audio_processed": job.get("audio_processed") or 0,
            "error": transcription_error, "result": job.get("result"),
            "result_available": bool(job.get("result")), "action": action,
        })
        summary = summaries.get(job["id"])
        state = (summary or {}).get("status") or (
            "pending" if job.get("summary_requested") else "not_started"
        )
        if state not in {"running", "failed", "pending"}:
            continue
        rows.append({
            "id": job["id"] + ":summary", "job_id": job["id"], "kind": "summary",
            "title": job["title"], "started": job["started"], "event_key": job.get("event_key"),
            "batch_id": job.get("batch_id"), "state": state, "stage": "summary",
            "progress": 0,
            "error": (summary or {}).get("error"),
            "result": (summary or {}).get("path"),
            "result_available": bool((summary or {}).get("available")),
            "action": "retry_summary" if state == "failed" else "",
        })
    return rows



def attach_materials(
    jobs: list[Record], events: list[Record], summaries: Record, uploads: list[Record]
) -> None:
    for job in jobs:
        video = [row for row in uploads if row.get("job") == job["id"]
                 and row.get("kind") == "video" and row.get("complete")]
        chosen = next((row for row in video if row.get("url")), video[0] if video else {})
        job["video_url"] = chosen.get("url")
        job["video_path"] = chosen.get("path") or (
            job["source"] if job.get("source") and Path(job["source"]).is_file() else None
        )
        job["transcript_path"] = job.get("result") if job.get("result") else None
        summary = summaries.get(job["id"], {})
        job["summary_path"] = summary.get("path") if summary.get("available") else None
    by_event: dict[str, list[Record]] = {}
    for job in jobs:
        if job.get("event_key"):
            by_event.setdefault(job["event_key"], []).append(job)
    for event in events:
        linked = sorted(by_event.get(event["id"], []), key=lambda row: row["started"], reverse=True)
        if not linked:
            continue
        job = linked[0]
        for key in ("video_url", "video_path", "transcript_path", "summary_path"):
            if job.get(key):
                event[key] = job[key]

def clean_tags(tags: list[str]) -> list[str]:
    if not isinstance(tags, list) or len(tags) > 20:
        raise ValueError("Provide up to 20 tags.")
    if any(not isinstance(tag, str) or len(tag) > 50 for tag in tags):
        raise ValueError("Use tags of up to 50 characters.")
    values = {}
    for tag in tags:
        tag = " ".join(tag.split())
        if tag:
            values.setdefault(tag.casefold(), tag)
    return list(values.values())


def validate_metadata(fields: Record, *, transcription: bool = False) -> Record:
    limits = {"title": 160, "description": 32000, "meeting_url": 2048, "event_key": 40}
    allowed = {*limits, "attendees", "summarize"}
    if transcription:
        allowed |= {"model", "diarize", "speaker_count", "track"}
    if not isinstance(fields, dict) or fields.keys() - allowed:
        raise ValueError(
            "Unknown transcription field." if transcription else "Unknown recording field."
        )
    for key, limit in limits.items():
        if key in fields and fields[key] is not None and (
            not isinstance(fields[key], str) or len(fields[key]) > limit
        ):
            raise ValueError(f"Enter a valid {key} of up to {limit} characters.")
    if "attendees" in fields:
        people = fields["attendees"]
        if not isinstance(people, list) or len(people) > 100 or any(
            not isinstance(person, str) or len(person) > 160 for person in people
        ):
            raise ValueError("Provide up to 100 attendee names.")
    if "summarize" in fields and type(fields["summarize"]) is not bool:
        raise ValueError("Summary preparation must be true or false.")
    return dict(fields)

def utcnow() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat(timespec="seconds")


class Studio:
    def __init__(self, data: Path, emit: Callable) -> None:
        self.store = Store(data / "studio.sqlite3")
        self.emit = emit
        self.google = Google(self.store, emit)
        self.paths = paths_for(data)
        self.jobs = Jobs(self.store, self.paths, emit)
        self.summaries = Summaries(self.store, self.paths.outputs_dir)
        self.obs = OBS(
            self.store.settings,
            lambda: secret(password_key(self.store.settings().get("obs_host", "127.0.0.1"))),
            self.jobs.obs_finished,
            self.store.save_settings,
            emit,
        )
        self.detection = Detection(self.store.settings, self.obs, emit)
        self.uploading: set[str] = set()
        self.export_progress: Record = {}

    def start(self) -> None:
        self.paths.ensure()
        for job in self.store.jobs():
            try:
                self._name_materials(job)
            except (OSError, ValueError) as error:
                self.emit("materialNamingFailed", {
                    "id": job["id"], "errorType": type(error).__name__,
                })
        self.jobs.start()
        self.obs.start()
        self.detection.start()
        self.google.sync()
        self.google.start_polling()

    def close(self) -> None:
        self.jobs.close()

    def snapshot(self, light: bool = False) -> Record:
        settings = self.store.settings()
        jobs = self.store.jobs()
        events = [] if light else self.store.records("events")
        summaries = self.summaries.snapshot(jobs)
        attach_materials(jobs, events, summaries, self.store.records("uploads"))
        event_tags = self.store.event_tags()
        recording_tags = self.store.recording_tags()
        colors = self.store.tag_colors()
        return {
            "version": 1,
            "jobs": jobs,
            "people": self.jobs.people_options(jobs),
            "events": events,
            "event_tags": {} if light else event_tags,
            "recording_tags": recording_tags,
            "tag_colors": {
                tag: colors[tag.casefold()]
                for groups in (recording_tags, event_tags)
                for tags in groups.values() for tag in tags
                if tag.casefold() in colors
            },
            "summaries": summaries,
            "tasks": task_rows(jobs, summaries),
            "calendars": self.store.records("calendars"),
            "accounts": self.store.records("accounts"),
            "destinations": self.store.records("destinations"),
            "obs": self.obs.status(),
            "settings": {
                k: v for k, v in settings.items()
                if k not in {"obs_last_started", "active_recording"}
                and not k.startswith("summary_default_")
            },
            "models": self.jobs.catalog(),
            "model_importing": self.jobs.model_importing,
            "model_catalog_refreshing": self.jobs.model_catalog_refreshing,
            "default_model": DEFAULT_MODEL,
            "syncing": self.google.synchronizing,
            "google_authorizing": self.google.authorizing,
            "google_oauth_path": (
                str(self.google.client_path) if self.google.client_path.is_file() else None
            ),
            "export_progress": dict(self.export_progress),
            "paths": {
                "recordings": str(self.paths.recordings_dir),
                "outputs": str(self.paths.outputs_dir),
                "models": str(self.paths.models_dir),
            },
        }

    def live_snapshot(self) -> Record:
        return self.snapshot(light=True)

    def preferences(self, values: Record, obs_password: str | None = None) -> None:
        allowed = {
            "theme",
            "obs_path",
            "obs_port",
            "obs_host",
            "obs_recordings",
            "model",
            "dictation_model",
            "dictation_widget",
            "audio_input", "audio_output", "dictation_signal", "dictation_delivery",
            "dictation_hotkey", "dictation_hold", "dictation_language", "dictation_languages",
            "detectors",
            "locale",
            "calendar_zone",
            "calendar_zones",
            "account_labels",
            "calendar_labels",
            "calendar_colors",
            "meeting_files_dir",
            "calendar_poll",
            "capture_backend",
            "capture_mode",
        }
        if not values.keys() <= allowed:
            raise ValueError("Unknown application preference")
        for key in ("dictation_widget", "dictation_signal", "dictation_hold"):
            if key in values and not isinstance(values[key], bool):
                raise ValueError("Choose whether to enable this dictation option.")
        for key in ("audio_input", "audio_output", "dictation_hotkey"):
            if key in values and (not isinstance(values[key], str) or len(values[key]) > 160):
                raise ValueError("Choose a valid device or shortcut.")
        methods = ("direct", "ctrl-v", "ctrl-shift-v", "shift-insert", "draft")
        if values.get("dictation_delivery", "direct") not in methods:
            raise ValueError("Choose a valid dictation delivery method.")
        if "dictation_model" in values:
            key = values["dictation_model"]
            models = dictation_catalog(self.paths.models_dir)
            if not isinstance(key, str) or key not in models or models[key].role != "dictation":
                raise ValueError("Choose a dictation model from the catalog.")
        language = values.get("dictation_language", "")
        if not isinstance(language, str) or not re.fullmatch(r"(?:[a-z]{2,3}|auto)?", language):
            raise ValueError("Choose a valid dictation language.")
        languages = values.get("dictation_languages", [])
        if not isinstance(languages, list) or len(languages) > 12 or any(
            not isinstance(lang, str) or not re.fullmatch(r"[a-z]{2,3}", lang) for lang in languages
        ):
            raise ValueError("Use up to 12 two- or three-letter language codes.")
        port = values.get("obs_port", 4455)
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("OBS WebSocket port must be between 1 and 65535.")
        if "obs_host" in values:
            values["obs_host"] = obs_host(values["obs_host"])
        if values.get("locale", "en") not in {"en", "ru"}:
            raise ValueError("Choose English or Russian.")
        if values.get("capture_backend", "native") not in {"native", "obs"}:
            raise ValueError("Choose built-in recording or OBS.")
        if values.get("capture_mode", "screen") not in {"screen", "microphone"}:
            raise ValueError("Choose screen or microphone recording.")
        if "calendar_zone" in values:
            validate_zone(values["calendar_zone"])
        if "calendar_zones" in values:
            for zone in values["calendar_zones"].values():
                validate_zone(zone)
        for field in ("account_labels", "calendar_labels"):
            if field in values and (
                not isinstance(values[field], dict)
                or any(
                    not isinstance(label, str) or len(label) > 120
                    for label in values[field].values()
                )
            ):
                raise ValueError("Enter a name of up to 120 characters.")
        if "calendar_colors" in values and (
            not isinstance(values["calendar_colors"], dict)
            or any(
                not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color)
                for color in values["calendar_colors"].values()
            )
        ):
            raise ValueError("Choose a valid calendar color.")
        if values.get("meeting_files_dir"):
            directory = Path(values["meeting_files_dir"]).resolve(strict=True)
            if not directory.is_dir():
                raise ValueError("Choose a folder with recordings or transcripts.")
            values["meeting_files_dir"] = str(directory)
        if obs_password is not None:
            host = values.get("obs_host") or self.store.settings().get("obs_host", "127.0.0.1")
            save_secret(password_key(host), obs_password)
        self.store.save_settings(values)
        if values.keys() & {"obs_host", "obs_port", "obs_path"} or obs_password is not None:
            self.obs.reconnect()

    def obs_begin(
        self, origin: str = "obs", url: str = "", metadata: Record | None = None
    ) -> bool:
        data = validate_metadata(metadata or {})
        capture_id = uuid4().hex
        started = self.obs.begin(origin, url, capture_id=capture_id, metadata=data)
        if started:
            self.store.save_settings({"active_recording": {
                "capture_id": capture_id, "metadata": data, "backend": "obs",
            }})
        return started

    def recording_metadata(self, metadata: Record) -> Record:
        data = validate_metadata(metadata or {})
        active = self.store.settings().get("active_recording") or {}
        if self.obs.recording:
            data = {**(active.get("metadata") or {}), **data}
            active = {**active, "metadata": data}
            self.obs.metadata = data
            self.store.save_settings({"active_recording": active})
        return data

    def obs_test(self, host: str, port: int, password: str | None = None) -> Record:
        target = obs_host(host)
        if not isinstance(port, int) or not 1 <= port <= 65535:
            raise ValueError("OBS WebSocket port must be between 1 and 65535.")
        return self.obs.test(
            target, port, secret(password_key(target)) if password is None else password
        )

    def match(self, id: str, url: str = "") -> list[Record]:
        return candidates(self.store.job(id), self.store.records("events"), url)

    def meeting(self, id: str) -> Record:
        if id.startswith("local:"):
            job = self.store.job(id.removeprefix("local:"))
            return {"start": job["started"], "end": job["ended"] or job["started"]}
        return self.store.record("events", id)

    def import_media(self, media: str, event: str | None = None) -> Record:
        meeting = self.store.record("events", event) if event else None
        return self.jobs.import_media(media, meeting)

    def inspect_media_batch(self, paths: list[str]) -> list[Record]:
        if not isinstance(paths, list) or not 1 <= len(paths) <= 50:
            raise ValueError("Choose between 1 and 50 media files.")
        rows = []
        for media in paths:
            try:
                rows.append(self.jobs.inspect_media(media))
            except (OSError, ValueError) as exc:
                rows.append({"path": media, "name": Path(media).name, "error": str(exc)})
        return sorted(rows, key=lambda row: row.get("started") or "9999")

    def _submit_one(
        self, media: str, metadata: Record, batch_id: str | None = None
    ) -> Record:
        fields = validate_metadata(metadata, transcription=True)
        options = self.jobs.queue_fields({"model": self.store.settings().get("model")}, fields)
        meeting = (
            self.store.record("events", options["event_key"])
            if options.get("event_key") else None
        )
        job, created = self.jobs.import_media_once(media, meeting, batch_id)
        if job["state"] == "inbox":
            if not options.get("title", "").strip():
                options.pop("title", None)
            self.jobs.queue(job["id"], options)
        return {
            "id": job["id"], "state": self.store.job(job["id"])["state"],
            "existing": not created,
        }

    def submit_transcription(self, media: str, metadata: Record | None = None) -> Record:
        if not isinstance(media, str) or not media.strip():
            raise ValueError("Provide a local audio or video file path.")
        return self._submit_one(media, metadata or {})

    def submit_transcription_batch(
        self, paths: list[str], metadata: Record | None = None
    ) -> Record:
        if not isinstance(paths, list) or not 1 <= len(paths) <= 50:
            raise ValueError("Choose between 1 and 50 media files.")
        batch_id = uuid4().hex
        results = []
        for media in paths:
            try:
                results.append({"path": media, **self._submit_one(media, metadata or {}, batch_id)})
            except Exception as exc:
                results.append({"path": media, "error": str(exc)})
        return {"batch_id": batch_id, "results": results}

    def batch_status(self, batch_id: str) -> Record:
        if not isinstance(batch_id, str) or not batch_id:
            raise ValueError("Provide a batch ID.")
        jobs = self.store.batch_jobs(batch_id)
        summaries = self.summaries.snapshot(jobs)
        return {"batch_id": batch_id, "jobs": jobs, "tasks": task_rows(jobs, summaries)}

    def tasks(self) -> list[Record]:
        jobs = self.store.jobs()
        return task_rows(jobs, self.summaries.snapshot(jobs))

    def locate_source(self, id: str, media: str, queue: bool = False) -> Record:
        job = self.jobs.locate_source(id, media)
        if queue and job["state"] in {"failed", "cancelled", "inbox"}:
            self.jobs.queue(id, {})
            job = self.store.job(id)
        return job

    def link_meeting(self, id: str, metadata: Record) -> Record:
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
        if not self.store.patch(id, expected=job["state"], **patch):
            raise ValueError("The recording changed. Refresh and try again.")
        current = self.store.job(id)
        if current["title"] != job["title"]:
            try:
                self._name_materials(current, refresh=True)
            except (OSError, ValueError):
                self.store.patch(id, **{key: job[key] for key in patch})
                raise
        if event_key and not str(event_key).startswith("local:"):
            self.store.copy_event_tags_to_recording(id, str(event_key))
        return self.store.job(id)

    def _name_materials(self, job: Record, *, refresh: bool = False) -> None:
        id = job["id"]
        if (
            not re.fullmatch(r"[a-f0-9]{32}", id) or job["state"] == "running"
            or job["diarization_state"] == "running"
            or any(upload["id"] == id for upload in self.export_progress.copy().values())
        ):
            if refresh:
                raise ValueError("Wait for processing or exporting to finish before renaming.")
            return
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
            if refresh and result and result.parent == outputs and result.is_file():
                speech = outputs / "speech.json"
                if speech.is_file():
                    raw = json.loads(speech.read_text(encoding="utf-8"))
                    self.jobs._publish({**job, **changes}, raw)
            if changes or changed_summary:
                self.store.update_material_paths(id, changes, changed_summary)
        except Exception:
            for previous, target in reversed(moves):
                if not previous.exists():
                    target.rename(previous)
            raise

    def update_event_tags(self, id: str, tags: list[str]) -> list[str]:
        self.meeting(id)
        result = clean_tags(tags)
        self.store.set_event_tags(id, result)
        return result

    def update_recording_tags(self, id: str, tags: list[str]) -> list[str]:
        self.store.job(id)
        result = clean_tags(tags)
        self.store.set_recording_tags(id, result)
        return result

    def set_tag_color(self, tag: str, color: str) -> None:
        tags = clean_tags([tag])
        if not tags or color not in ("gray", "pink", "lilac", "blue", "sage", "sand"):
            raise ValueError("Choose a tag and a palette color.")
        self.store.set_tag_color(tags[0], color)

    def edit_transcript_line(self, id: str, **fields) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before editing the transcript.")
        self.jobs.edit_transcript_line(id, **fields)

    def edit_transcript_lines(self, id: str, **fields) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before editing the transcript.")
        self.jobs.edit_transcript_lines(id, **fields)

    def rename_recording_tag(self, old: str, new: str) -> Record:
        old_tag = clean_tags([old])
        new_tag = clean_tags([new])
        if not old_tag or not new_tag:
            raise ValueError("Enter a tag name.")
        if old_tag[0] == new_tag[0]:
            return {"tag": new_tag[0], "count": 0}
        count = self.store.rename_recording_tag(old_tag[0], new_tag[0])
        if not count:
            raise ValueError("Tag not found.")
        return {"tag": new_tag[0], "count": count}

    def remove_transcript(self, id: str) -> str | None:
        if any(upload["id"] == id for upload in list(self.export_progress.values())):
            raise ValueError("Wait for the export to finish before deleting the transcript.")
        return self.jobs.remove_transcript(id)

    def delete_summary_task(self, id: str) -> Record:
        row = self.store.record("meeting_summaries", id)
        if row.get("status") == "running":
            raise ValueError("Wait for the current summary to finish.")
        if row.get("status") != "failed":
            raise ValueError("Only a failed summary task can be deleted.")
        job = self.store.job(id)
        target = self.summaries._stored_file(row["path"]) if row.get("path") else (
            self.summaries._target(job, "meeting-summary.md", {})
        )
        staged = None
        try:
            if target.is_file():
                trash = self.paths.outputs_dir / ".trash"
                trash.mkdir(exist_ok=True)
                staged = trash / f"summary-{id}-{uuid4().hex}"
                staged.mkdir()
                target.replace(staged / target.name)
            self.store.remove_summary_item("meeting_summaries", id)
        except Exception:
            if staged is not None and staged.is_dir():
                for file in staged.iterdir():
                    file.replace(target.parent / file.name)
            raise
        return {"staged": str(staged) if staged else "", "cleared": "summary"}

    def delete_task(self, id: str) -> Record:
        if not isinstance(id, str) or not re.fullmatch(r"[a-f0-9]{32}:(transcription|summary)", id):
            raise ValueError("Choose a task to delete.")
        job_id, kind = id.split(":", 1)
        if any(upload["id"] == job_id for upload in list(self.export_progress.values())):
            raise ValueError("Wait for the export to finish before deleting the task.")
        if kind == "summary":
            return self.delete_summary_task(job_id)
        return self.jobs.delete_failed_task(job_id)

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

    def meeting_file(self, id: str) -> Record | None:
        try:
            return self.store.record("meeting_files", id)
        except ValueError:
            return None

    @staticmethod
    def transcript_path(path: str) -> Path:
        source = Path(path).resolve(strict=True)
        if source.suffix.lower() not in TRANSCRIPT_EXTENSIONS or not source.is_file():
            raise ValueError("Choose a supported transcript document.")
        return source

    def attach_meeting_file(self, id: str, path: str = "", url: str = "") -> None:
        self.meeting(id)
        if path:
            source = self.transcript_path(path)
            self.store.put("meeting_files", {"id": id, "path": str(source), "name": source.name})
        elif url:
            parts = urlsplit(url)
            if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
                raise ValueError("Enter an HTTPS link to the transcript.")
            self.store.put("meeting_files", {"id": id, "url": url, "name": parts.hostname})
        else:
            self.store.remove_meeting_file(id)

    def meeting_file_path(self, id: str) -> str:
        attachment = self.store.record("meeting_files", id)
        return str(self.transcript_path(attachment.get("path", "")))

    def suggest_meeting_files(self, id: str) -> list[Record]:
        folder = self.store.settings().get("meeting_files_dir")
        if not folder:
            raise ValueError("Choose a folder with recordings or transcripts in Settings.")
        directory = Path(folder).resolve(strict=True)
        if not directory.is_dir():
            raise ValueError("Choose an accessible folder with recordings or transcripts.")
        return meeting_files(directory, self.meeting(id))

    def _local_folder(self, path: str, kind: str, label: str = "") -> Record:
        directory = Path(path).resolve(strict=True)
        if kind not in {"video", "transcript", "summary"} or not directory.is_dir():
            raise ValueError("Choose a destination folder.")
        dest = {
            "id": uuid5(NAMESPACE_URL, f"{directory}/{kind}").hex,
            "type": "local",
            "kind": kind,
            "label": label or directory.name or str(directory),
            "folder": str(directory),
        }
        self.store.put("destinations", dest)
        return dest

    def export(
        self,
        id: str,
        destination: str,
        remove_video: bool = False,
        allow_cross_account: bool = False,
    ) -> None:
        job = self.store.job(id)
        dest = self.store.record("destinations", destination)
        if job["state"] != "ready":
            raise ValueError("Confirm the transcript and speaker labels before export.")
        if dest["type"] == "drive" and job["event_key"] and allow_cross_account is not True:
            try:
                account = self.store.record("events", job["event_key"])["account"]
            except ValueError:
                account = None
            if account != dest["account"]:
                raise ValueError("Confirm the destination account before exporting to Drive.")
        kind = dest["kind"]
        video = kind == "video"
        if kind == "summary":
            summary = self.summaries.get(id)
            if not summary or not summary.get("available") or not summary.get("path"):
                raise ValueError("The Markdown summary is missing.")
            path = Path(summary["path"])
        else:
            path = Path(job["source"] if video else job["result"])
        if not path.is_file():
            raise ValueError("The local file is missing.")
        if remove_video and not (video and self._removable_video(job)):
            raise ValueError("Cleanup is available for video recordings managed by studio-mtng.")
        key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
        if key in self.uploading:
            return
        self.uploading.add(key)
        self.export_progress[key] = {"id": id, "destination": destination, "progress": 0}

        def progress(value: float) -> None:
            self.export_progress[key] = {"id": id, "destination": destination, "progress": value}

        def run() -> None:
            remote = {}
            try:
                name = material_name(job, path.suffix, kind)
                if dest["type"] == "drive":
                    remote = self.google.upload(path, dest, key, progress, name=name)
                    result = {
                        "url": remote.get("webViewLink")
                        or f"https://drive.google.com/open?id={remote['id']}"
                    }
                else:
                    output = Path(dest["folder"]) / name
                    same = output.exists() and output.resolve() == path.resolve()
                    if output.exists() and not same and md5_file(output) != md5_file(path):
                        output = output.with_stem(f"{output.stem} — {id[:8]}")
                    if not output.exists():
                        copy_safe(path, output)
                    if md5_file(output) != md5_file(path):
                        raise RuntimeError(
                        "The exported copy did not match the source. It was kept."
                    )
                    result = {"path": str(output)}
                moved = False
                if dest["type"] == "local" and Path(result["path"]).resolve() != path.resolve():
                    target = Path(result["path"])
                    if md5_file(target) != md5_file(path):
                        raise RuntimeError("The moved file did not match the source. It was kept.")
                    path.unlink()
                    moved = True
                    if video:
                        self.store.patch(id, source=str(target))
                    elif kind == "transcript":
                        self.store.patch(id, result=str(target))
                    else:
                        row = self.store.record("meeting_summaries", id)
                        row["path"] = str(target)
                        row["updated_at"] = utcnow()
                        self.store.put("meeting_summaries", row)
                self.store.put(
                    "uploads",
                    {
                        **self._upload_record(key),
                        **result,
                        "id": key,
                        "job": id,
                        "destination": destination,
                        "kind": kind,
                        "name": name,
                        "complete": True,
                        "updated_at": utcnow(),
                    },
                )
                if video and remove_video and not moved:
                    if dest["type"] == "drive":
                        if md5_file(path) != remote["md5Checksum"]:
                            raise RuntimeError("The local video changed. It was kept.")
                        path.unlink()
                    elif Path(result["path"]).resolve() != path.resolve():
                        if md5_file(Path(result["path"])) != md5_file(path):
                            raise RuntimeError(
                            "The moved video did not match the source. It was kept."
                        )
                        path.unlink()
                        self.store.patch(id, source=result["path"])
                self.emit("exported", {"id": id, **result})
            except Exception as exc:
                self.store.put("uploads", {
                    **self._upload_record(key), "id": key, "job": id,
                    "destination": destination, "kind": kind, "complete": False,
                    "error": str(exc), "updated_at": utcnow(),
                })
                self.emit("failure", {"message": str(exc), "id": id})
            finally:
                self.uploading.discard(key)
                self.export_progress.pop(key, None)

        Thread(target=run, daemon=True).start()

    def _upload_record(self, key: str) -> Record:
        try:
            return self.store.record("uploads", key)
        except ValueError:
            return {}

    def transcript(self, id: str) -> Record:
        content = self.jobs.transcript(id)
        job = content["job"]
        attach_materials(
            [job], [], self.summaries.snapshot([job]), self.store.records("uploads")
        )
        content["exports"] = [
            {k: row[k] for k in ("kind", "path", "url", "destination", "name") if k in row}
            for row in self.store.records("uploads")
            if row.get("job") == id and row.get("complete")
        ]
        content["audio"] = self.media(id) is not None
        content["source_available"] = Path(content["job"]["source"]).is_file()
        content["removable_video"] = self._removable_video(content["job"])
        return content

    @staticmethod
    def _removable_video(job: Record) -> bool:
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

    def location(self, id: str, kind: str, destination: str = "") -> str:
        job = self.store.job(id)
        if destination:
            key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
            item = self._upload_record(key)
            path = item.get("path") if item.get("complete") else None
            if not path or not Path(path).is_file():
                raise ValueError("The local file is missing.")
            return path
        if kind == "summary":
            summary = self.summaries.get(id)
            if not summary or not summary.get("path") or not Path(summary["path"]).exists():
                raise ValueError("The local file is missing.")
            return summary["path"]
        if kind not in {"source", "result"} or not job.get(kind) or not Path(job[kind]).exists():
            raise ValueError("The local file is missing.")
        return job[kind]

    def dispatch(self, name: str, args: Record) -> object:
        methods = {
            "snapshot": self.snapshot,
            "liveSnapshot": self.live_snapshot,
            "preferences": self.preferences,
            "obsStart": self.obs_begin,
            "obsStop": self.obs.stop,
            "obsPrepare": self.obs.prepare,
            "obsTest": self.obs_test,
            "nativeFinished": self.jobs.native_finished,
            "importMedia": self.import_media,
            "submitTranscription": self.submit_transcription,
            "inspectMediaBatch": self.inspect_media_batch,
            "submitTranscriptionBatch": self.submit_transcription_batch,
            "batchStatus": self.batch_status,
            "tasks": self.tasks,
            "locateSource": self.locate_source,
            "linkMeeting": self.link_meeting,
            "rediarize": self.jobs.rediarize,
            "recordingMetadata": self.recording_metadata,
            "setEventTags": self.update_event_tags,
            "setRecordingTags": self.update_recording_tags,
            "setTagColor": self.set_tag_color,
            "renameRecordingTag": self.rename_recording_tag,
            "removeTranscript": self.remove_transcript,
            "deleteTask": self.delete_task,
            "materials": self.materials,
            "meetingFile": self.meeting_file,
            "attachMeetingFile": self.attach_meeting_file,
            "meetingFilePath": self.meeting_file_path,
            "suggestMeetingFiles": self.suggest_meeting_files,
            "preview": self.jobs.preview,
            "queue": self.jobs.queue,
            "cancel": self.jobs.cancel,
            "importHistory": self.jobs.import_history,
            "match": self.match,
            "transcript": self.transcript,
            "editTranscriptLine": self.edit_transcript_line,
            "editTranscriptLines": self.edit_transcript_lines,
            "summarySettings": self.summaries.settings,
            "saveSummaryPrompt": self.summaries.prompts.save,
            "getSummaryPrompt": self.summaries.prompts.usable,
            "promptDirectory": self.summaries.prompts.directory,
            "promptHistory": self.summaries.prompts.history,
            "summaryMarkdown": self.summaries.markdown,
            "saveSummaryAgent": self.summaries.save_agent,
            "summaryAgentSecret": self.summaries.agent_secret,
            "summaryDefault": self.summaries.defaults,
            "removeSummaryItem": self.summaries.remove,
            "prepareSummary": self.summaries.prepare,
            "finishSummary": self.summaries.finish,
            "getSummary": self.summaries.get,
            "setSummary": self.summaries.set,
            "names": self.jobs.name_speakers,
            "people": self.jobs.people,
            "addPerson": self.jobs.add_person,
            "updatePerson": self.jobs.update_person,
            "linkParticipant": self.jobs.link_participant,
            "media": self.media,
            "location": self.location,
            "preload": self.jobs.preload,
            "importModel": self.jobs.import_model,
            "refreshModelCatalog": self.jobs.refresh_model_catalog,
            "authorize": self.google.authorize,
            "setOAuthClient": self.google.set_oauth_client,
            "cancelAuthorize": self.google.cancel_authorize,
            "disconnect": self.google.disconnect,
            "sync": self.google.sync,
            "folders": self.google.folders,
            "driveFolder": self.google.add_folder,
            "localFolder": self._local_folder,
            "export": self.export,
            "detector": self.detection.pair,
        }
        if name not in methods:
            raise ValueError("Unknown desktop command")
        return methods[name](**args)


def serve(data: Path) -> None:
    stdout = sys.stdout
    sys.stdout = sys.stderr
    lock = Lock()
    detached = False

    def send(row: Record) -> None:
        if detached:
            return
        try:
            with lock:
                stdout.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
                stdout.flush()
        except (BrokenPipeError, OSError):
            pass

    studio = Studio(data, lambda event, payload: send({"event": event, "data": payload}))
    studio.start()
    for line in sys.stdin:
        message: Record = {}
        try:
            message = json.loads(line)
            result = studio.dispatch(message["method"], message.get("args") or {})
            send({"id": message["id"], "result": result})
        except Exception as exc:
            send({"id": message.get("id"), "error": str(exc)})
    detached = True
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        for fd in {1, 2}:
            os.dup2(devnull, fd)
    finally:
        os.close(devnull)
    while studio.store.has_active_work() or studio.obs.recording or studio.obs.started:
        time.sleep(1)
    studio.close()
    os._exit(0)
