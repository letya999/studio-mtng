from __future__ import annotations

import json
import math
import os
import re
import sys
import time
from base64 import b64encode
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import date
from pathlib import Path
from threading import Lock, Thread
from urllib.error import URLError
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..audio import preview_filename
from ..settings import DEFAULT_MODEL, SUPPORTED_EXTENSIONS, AppPaths
from .calendar import (
    TRANSCRIPT_EXTENSIONS,
    calendar_event,
    call_candidates,
    candidates,
    event_occurrences,
    meeting_files,
    moment,
    unique_events,
    unlinked_call_candidates,
)
from .calendar_plugins import GOOGLE_PLUGIN, CalendarPlugins, calendar_access
from .calendar_sync import CalendarSync, calendar_connected, calendar_provider
from .detection import CLIENTS, MODES, Detection
from .dictation_input import dictation_terms
from .dictation_models import catalog as dictation_catalog
from .google import Google, GoogleError, save_secret, secret
from .jobs import Jobs, copy_safe, material_name, md5_file, media_stem, rename_material
from .obs import OBS, local_obs, obs_host
from .plugin_package import read_plugin
from .remote import Remote, configure, digest
from .store import Record, Store
from .summaries import Summaries

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov"}
DRIVE_KINDS = {"video", "transcript", "summary"}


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


def task_rows(jobs: list[Record], summaries: Record, processing: set[str]) -> list[Record]:
    rows = []
    for job in jobs:
        diarization = job.get("diarization_state") or "off"
        transcription_error = job.get("error") or job.get("diarization_error")
        state = job["state"]
        task_states = {"queued", "running", "failed", "cancelled"}
        task_state = state if state in task_states else diarization
        if task_state == "cancelled" and job["id"] in processing:
            task_state = "cancelling"
        if task_state in {"queued", "running"}:
            action = "cancel"
        elif diarization in {"failed", "cancelled"} and task_state != "cancelling":
            action = "rediarize"
        elif state in {"failed", "cancelled"} and task_state != "cancelling":
            action = "retry"
        else:
            action = ""
        if task_state in task_states or task_state == "cancelling":
            rows.append({
                "id": job["id"] + ":transcription", "job_id": job["id"], "kind": "transcription",
                "title": job["title"], "started": job["started"], "event_key": job.get("event_key"),
                "batch_id": job.get("batch_id"), "state": task_state, "stage": job.get("stage"),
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
        if job.get("summary_requested") and state in {"not_started", "ready"}:
            state = "pending"
        if state not in {"running", "failed", "pending", "cancelled"}:
            continue
        rows.append({
            "id": job["id"] + ":summary", "job_id": job["id"], "kind": "summary",
            "title": job["title"], "started": job["started"], "event_key": job.get("event_key"),
            "batch_id": job.get("batch_id"), "state": state, "stage": "summary",
            "progress": 0,
            "error": (summary or {}).get("error"),
            "result": (summary or {}).get("path"),
            "result_available": bool((summary or {}).get("available")),
            "action": "retry_summary" if state in {"failed", "cancelled"} else "cancel",
        })
    return rows



def attach_materials(
    jobs: list[Record], events: list[Record], summaries: Record, uploads: list[Record]
) -> None:
    for job in jobs:
        completed = [row for row in uploads if row.get("job") == job["id"] and row.get("complete")]
        video = [row for row in completed if row.get("kind") == "video"]
        chosen = max(
            video, key=lambda row: (bool(row.get("url")), row.get("original_removed_at", "")),
            default={},
        )
        job["video_url"] = chosen.get("url")
        source = job.get("source")
        job["video_path"] = source if source and Path(source).is_file() else chosen.get("path")
        transcript = job.get("result")
        job["transcript_path"] = transcript if transcript and Path(transcript).is_file() else None
        summary = summaries.get(job["id"], {})
        job["summary_path"] = summary.get("path") if summary.get("available") else None
        for kind in ("transcript", "summary"):
            cloud = max(
                (row for row in completed if row.get("kind") == kind and row.get("url")),
                key=lambda row: row.get("original_removed_at", ""),
                default={},
            )
            job[f"{kind}_url"] = cloud.get("url")
    occurrences = {event["id"]: event.get("occurrence") or event["id"] for event in events}
    by_event: dict[str, list[Record]] = {}
    for job in jobs:
        if event_key := job.get("event_key"):
            by_event.setdefault(occurrences.get(event_key, event_key), []).append(job)
    for event in events:
        linked = by_event.get(occurrences[event["id"]], [])
        if not linked:
            continue
        job = max(linked, key=lambda row: row["started"])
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
        self.calendars = CalendarSync(self.store, emit, self.google)
        self.google.on_authorized = self.calendars.sync
        self.paths = paths_for(data)
        self.jobs = Jobs(self.store, self.paths, self._job_event)
        self.pending_material_names: set[str] = set()
        self.summaries = Summaries(self.store, self.paths.outputs_dir)
        self.obs = OBS(
            self.store.settings,
            lambda: secret(password_key(self.store.settings().get("obs_host", "127.0.0.1"))),
            self.jobs.obs_finished,
            self.store.save_settings,
            emit,
        )
        self.detection = Detection(self.store.settings, self._detector_event, self._browser_offer)
        self.uploading: set[str] = set()
        self.export_progress: Record = {}

    def start(self) -> None:
        self.paths.ensure()
        settings = self.store.settings()
        if not settings.get("detector_policy"):
            if settings.get("capture_backend", "native") == "native" and settings.get("detectors"):
                self.store.save_settings({"detectors": {
                    client: "observe" if mode == "auto" else mode
                    for client, mode in settings["detectors"].items()
                }})
            self.store.save_settings({"detector_policy": 1})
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
        self.calendars.sync()
        self.calendars.start_polling()
        self.resume_exports()

    def detach(self) -> None:
        """Finish the queue without the app, leaving calls and calendars to its next engine."""
        self.detection.close()
        self.calendars.closed.set()
        if not (self.obs.recording or self.obs.started):
            self.obs.close()

    def close(self) -> None:
        self.jobs.close()

    def calendar_events(self) -> list[Record]:
        events = event_occurrences(self.store.records("events"))
        links = self.store.calendar_links()
        occurrences = {event["id"]: event["occurrence"] for event in events}
        for event in events:
            if original := links.get(event["id"]):
                event["occurrence"] = occurrences.get(original, original)
        return events

    def link_calendar_events(self, original: str, copy: str) -> None:
        if original == copy:
            raise ValueError("Choose two different calendar events.")
        self.store.record("events", original)
        self.store.record("events", copy)
        links = self.store.calendar_links()
        if copy in links or copy in links.values():
            raise ValueError("This calendar event already belongs to a linked meeting.")
        self.store.link_calendar_copy(copy, links.get(original, original))
        self.emit("sync", {})

    def calendar_write(self, action: str, account: str, calendar: str, operation: str,
                       values: Record | None = None, id: str = "", original: str = "") -> Record:
        if action not in {"create", "update", "delete"}:
            raise ValueError("Choose a calendar action.")
        if not calendar_connected(self.store.disconnected_calendars(), account, calendar):
            raise ValueError("Reconnect this calendar in Settings.")
        target = next((row for row in self.store.records("calendars")
                       if row["id"] == calendar and row["account"] == account), None)
        if not target or not target.get("writable"):
            raise ValueError("Choose a calendar with editing enabled.")
        with self.calendars.event_locks.setdefault((account, calendar), Lock()):
            event = self.store.record("events", id) if id and action != "create" else None
            if action != "create" and (
                not event or event["account"] != account or event["calendar"] != calendar
                or not event.get("remote_id") or event.get("series")
                or event.get("has_guests", bool(event.get("attendees")))
            ):
                raise ValueError("Choose a single event in this calendar without invited guests.")
            if original:
                if action != "create":
                    raise ValueError("Choose a copy destination for the original event.")
                events = self.calendar_events()
                source = next((row for row in events if row["id"] == original), None)
                if source is None:
                    raise ValueError("The original event is no longer available.")
                links = self.store.calendar_links()
                root = links.get(original, original)
                existing = next(
                    (row for row in events
                     if row["account"] == account and row["calendar"] == calendar
                     and (links.get(row["id"], row["id"]) == root
                          or row["occurrence"] == source["occurrence"])),
                    None,
                )
                if existing:
                    return self.store.record("events", existing["id"])
                original = root
            if action == "create" and not re.fullmatch(r"[a-f0-9-]{36}", operation):
                raise ValueError("Invalid calendar operation.")
            remote = event["remote_id"] if event else uuid5(
                NAMESPACE_URL, f"studio-calendar/{account}/{calendar}/{operation}"
            ).hex
            payload: Record = {"calendar": calendar, "id": remote, "version": (
                event.get("remote_version") if event else None
            )}
            if action != "delete":
                fields = values or {}
                title, description, location = (fields.get(key, "") for key in (
                    "summary", "description", "location",
                ))
                if not isinstance(title, str) or not title.strip() or len(title) > 500:
                    raise ValueError("Enter a title of up to 500 characters.")
                if (not isinstance(description, str) or len(description) > 16_000
                        or not isinstance(location, str) or len(location) > 1024):
                    raise ValueError("The calendar description or location is too long.")
                start, end = fields["start"], fields["end"]
                key = "date" if "date" in start else "dateTime"
                if set(start) != {key} or set(end) != {key}:
                    raise ValueError("Choose matching start and end times.")
                parse = date.fromisoformat if key == "date" else moment
                if parse(start[key]) >= parse(end[key]):
                    raise ValueError("The event must end after it starts.")
                payload["event"] = {"summary": title.strip(), "description": description,
                                    "location": location, "start": start, "end": end}
            result = self.calendars.connector(account, action, payload)
            if action == "delete":
                if result.get("deleted") is not True:
                    raise RuntimeError("The calendar did not confirm deletion.")
                events = self.calendar_events()
                occurrence = next((row["occurrence"] for row in events if row["id"] == id), None)
                remaining = unique_events([row for row in events if row["id"] != id
                                           and row["occurrence"] == occurrence])
                self.store.remove_calendar_event(id, remaining[0]["id"] if remaining else "")
                saved = {"deleted": True}
            else:
                saved = calendar_event(account, target, result["event"])
                self.store.save_calendar_event(saved, original)
        self.emit("sync", {})
        return saved

    def snapshot(self, light: bool = False) -> Record:
        settings = self.store.settings()
        jobs = self.store.jobs()
        events = [] if light else self.calendar_events()
        accounts = self.store.records("accounts")
        disconnected = self.store.disconnected_calendars()
        removed = self.store.removed_calendars()
        for event in events:
            if not calendar_connected(removed, event["account"], event["calendar"]):
                event["calendar_removed"] = True
        account_plugins = {row["id"]: calendar_provider(row) for row in accounts}
        summaries = self.summaries.snapshot(jobs)
        attach_materials(jobs, events, summaries, self.store.records("uploads"))
        event_tags = self.store.event_tags()
        recording_tags = self.store.recording_tags()
        tag_catalog = self.store.tag_catalog()
        colors = self.store.tag_colors()
        return {
            "version": 1,
            "jobs": jobs,
            "people": self.jobs.people_options(jobs),
            "events": events,
            "event_tags": {} if light else event_tags,
            "recording_tags": recording_tags,
            "tag_catalog": tag_catalog,
            "tag_colors": {
                tag: colors[tag.casefold()] for tag in {
                    *tag_catalog,
                    *(tag for groups in (recording_tags, event_tags)
                      for tags in groups.values() for tag in tags),
                }
                if tag.casefold() in colors
            },
            "summaries": summaries,
            "tasks": task_rows(jobs, summaries, self.jobs.running_material()),
            "calendars": [{
                **row,
                "connected": calendar_connected(disconnected, row["account"], row["id"]),
                "writable": bool(row.get("writable"))
                and calendar_connected(disconnected, row["account"], row["id"])
                and bool(self.calendars.plugins.get(account_plugins.get(row["account"], ""))),
            } for row in self.store.records("calendars")],
            "accounts": [row for row in accounts if calendar_provider(row) == GOOGLE_PLUGIN],
            "calendar_accounts": [{
                **row,
                "calendar_plugin": account_plugins[row["id"]],
                "calendar_connected": calendar_connected(disconnected, row["id"]),
                "calendar_plugin_available": bool(self.calendars.plugins.get(
                    account_plugins[row["id"]]
                )),
            } for row in accounts if calendar_connected(removed, row["id"])],
            "calendar_plugins": self.calendars.plugins.installed(),
            "destinations": self.store.records("destinations"),
            "calls": self.detected_calls(settings, None if light else events),
            "chrome_connected": self.detection.chrome_connected(),
            "obs": self.obs.status(),
            "settings": {
                k: v for k, v in settings.items()
                if k not in {"obs_last_started", "active_recording", "detector_policy",
                             "agenda_templates"}
                and not k.startswith("summary_default_")
            },
            "models": self.jobs.catalog(),
            "model_importing": self.jobs.model_importing,
            "model_catalog_refreshing": self.jobs.model_catalog_refreshing,
            "default_model": DEFAULT_MODEL,
            "syncing": self.calendars.synchronizing,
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

    def _browser_offer(self, id: str) -> bool:
        return any(call["id"] == id and call["offer"] and call["state"] == "active"
                   for call in self.detected_calls(self.store.settings()))

    def _detector_event(self, event: str, data: Record) -> None:
        self.emit(event, data)
        if event == "detected" and data.get("state") == "active":
            settings = self.store.settings()
            call = next((call for call in self.detected_calls(settings)
                         if call["id"] == data["id"]), None)
            watch_calendar = any(
                mode != "off" for mode in settings.get("calendar_detectors", {}).values()
            )
            if call and (call["offer"] or watch_calendar) and not call["exact_match"]:
                self.calendars.refresh_for_call(call["started"])

    def detected_calls(self, settings: Record, events: list[Record] | None = None) -> list[Record]:
        calls = [call for call in self.detection.snapshot() if call["started"]]
        if not calls:
            return []
        if events is None:
            events = self.calendar_events()
        disconnected = self.store.disconnected_calendars()
        events = [event for event in events
                  if calendar_connected(disconnected, event["account"], event["calendar"])]
        defaults = settings.get("detectors", {})
        overrides = settings.get("calendar_detectors", {})
        result = []
        for call in calls:
            mode = defaults.get(call["client"], "off")
            provider_matches = call_candidates(call, events)
            exact = provider_matches if call["reference"] else []
            options = provider_matches or unlinked_call_candidates(call, events)
            eligible = []
            modes_by_occurrence: dict[str, set[str]] = {}
            for event in options:
                key = f"{event['account']}/{event['calendar']}"
                event_mode = overrides.get(key, mode)
                if not exact and event_mode == "auto":
                    event_mode = "observe"
                occurrence = event.get("occurrence") or event["id"]
                modes_by_occurrence.setdefault(occurrence, set()).add(event_mode)
                if event_mode != "off":
                    eligible.append({**event, "mode": event_mode})
            matches = []
            for event in unique_events(eligible):
                key = f"{event['account']}/{event['calendar']}"
                occurrence = event.get("occurrence") or event["id"]
                event_mode = (
                    "observe" if len(modes_by_occurrence[occurrence]) > 1 else event["mode"]
                )
                matches.append({
                    "id": event["id"], "title": event["title"], "start": event["start"],
                    "calendar_name": settings.get("calendar_labels", {}).get(key)
                    or event.get("calendar_name", ""), "mode": event_mode,
                })
            offer = bool(matches) if exact else bool(matches) or mode != "off"
            auto_event = None
            if exact and len(matches) == 1 and len(modes_by_occurrence) == 1:
                if matches[0]["mode"] == "auto":
                    auto_event = matches[0]["id"]
            elif not exact and mode == "auto":
                auto_event = ""
            result.append({
                **{key: call[key] for key in ("id", "client", "started", "state")},
                "meetings": matches, "offer": offer, "without_event": offer and mode != "off",
                "time_match": bool(matches) and not exact,
                "exact_match": bool(exact), "auto_event": auto_event,
            })
        return result

    def detected_recording(self, id: str, event: str, automatic: bool = False) -> Record:
        settings = self.store.settings()
        calls = self.detected_calls(settings)
        call = next((row for row in calls if row["id"] == id and row["state"] == "active"), None)
        if automatic and (not call or call["auto_event"] is None
                          or event and call["auto_event"] != event
                          or sum(row["offer"] and row["state"] == "active" for row in calls) != 1):
            raise ValueError("Choose a matching calendar event while the call is active.")
        if automatic:
            event = call["auto_event"]
        if call and not event and call["without_event"]:
            return {"title": call["client"], "diarize": settings.get("call_diarize", True)}
        meetings = call["meetings"] if call else []
        meeting = next((row for row in meetings if row["id"] == event), None)
        if not meeting or meeting["mode"] == "off":
            raise ValueError("Choose a matching calendar event while the call is active.")
        return {"event_key": event, "title": meeting["title"],
                "diarize": settings.get("call_diarize", True)}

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
            "dictation_dictionary",
            "detectors",
            "calendar_detectors",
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
            "meeting_panel_protected",
            "meeting_panel_auto",
            "meeting_live",
            "call_diarize",
        }
        if not values.keys() <= allowed:
            raise ValueError("Unknown application preference")
        if "call_diarize" in values and type(values["call_diarize"]) is not bool:
            raise ValueError("Choose whether to separate speakers after a detected call.")
        if type(values.get("meeting_panel_protected", False)) is not bool:
            raise ValueError("Choose whether to hide Meeting Panel from screen sharing.")
        for key in ("meeting_panel_auto", "meeting_live"):
            if key in values and type(values[key]) is not bool:
                raise ValueError("Choose whether to enable this meeting option.")
        for key in ("detectors", "calendar_detectors"):
            if key in values and (
                not isinstance(values[key], dict) or any(
                    not isinstance(name, str)
                    or (name not in CLIENTS if key == "detectors" else "/" not in name)
                    or not isinstance(mode, str) or mode not in MODES
                    for name, mode in values[key].items()
                )
            ):
                raise ValueError("Choose a valid call recording mode.")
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
        if "dictation_dictionary" in values:
            dictation_terms(values["dictation_dictionary"])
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
        data = validate_metadata(metadata or {}, transcription=True)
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
        job = self.store.job(id)
        disconnected = self.store.disconnected_calendars()
        events = [
            event for event in self.calendar_events()
            if event["id"] == job.get("event_key")
            or calendar_connected(disconnected, event["account"], event["calendar"])
        ]
        return candidates(job, events, url)

    def meeting(self, id: str) -> Record:
        if id.startswith("local:"):
            job = self.store.job(id.removeprefix("local:"))
            return {"start": job["started"], "end": job["ended"] or job["started"]}
        return self.store.record("events", id)

    def meeting_panel(self, id: str, event: str = "") -> Record:
        if not re.fullmatch(r"[a-f0-9]{32}", id):
            raise ValueError("Choose an active recording.")
        meeting = {}
        if event:
            with suppress(ValueError):
                meeting = self.store.record("events", event)
        series = meeting.get("series")
        try:
            panel = self.store.record("meeting_panels", id)
        except ValueError:
            templates = self.store.settings().get("agenda_templates", {}) if series else {}
            panel = {"id": id, "entries": [], "agenda": templates.get(series, []),
                     "agenda_index": 0, "agenda_started": 0}
        return {**panel, "series": series}

    def meeting_agenda_source(self, id: str, event: str = "") -> Record:
        panel = self.meeting_panel(id, event)
        if "markdown" not in panel and event:
            with suppress(ValueError):
                meeting = self.store.record("events", event)
                panel["description"] = meeting.get("description", "")
                panel["description_html"] = meeting.get("description_html", "")
        return panel

    def recording_agenda(self, id: str) -> str:
        job = self.store.job(id)
        panel = self.store.record("meeting_panels", job.get("capture_id") or id)
        if "markdown" not in panel:
            raise ValueError("This recording has no saved Markdown agenda.")
        return panel["markdown"]

    def meeting_annotation(
        self, id: str, event: str, offset: float, action: str, text: str = "",
        agenda: list | None = None, save_series: bool = False, markdown: str | None = None,
    ) -> Record:
        if type(offset) not in {int, float} or not math.isfinite(offset) or offset < 0:
            raise ValueError("A meeting note needs a valid recording time.")
        panel = self.meeting_panel(id, event)
        if action in {"mark", "note"}:
            if (not isinstance(text, str) or len(text) > 4000
                    or action == "note" and not text.strip()):
                raise ValueError("Enter a note of up to 4000 characters.")
            panel["entries"].append({"id": uuid4().hex, "offset": round(offset, 3),
                                     "kind": action, "text": text.strip()})
        elif action == "document":
            if not isinstance(markdown, str) or len(markdown) > 64_000 or "\x00" in markdown:
                raise ValueError("Enter a Markdown agenda of up to 64,000 characters.")
            panel["markdown"] = markdown
        elif action == "next":
            if panel["agenda_index"] + 1 >= len(panel["agenda"]):
                raise ValueError("There is no next agenda item.")
            panel.update(agenda_index=panel["agenda_index"] + 1, agenda_started=round(offset, 3))
        elif action == "agenda":
            if not isinstance(agenda, list) or len(agenda) > 24 or any(
                not isinstance(item, dict) or not isinstance(item.get("title"), str)
                or not 0 < len(item["title"].strip()) <= 160
                or type(item.get("minutes")) is not int or not 1 <= item["minutes"] <= 360
                for item in agenda
            ):
                raise ValueError("Use up to 24 titled agenda items with limits of 1–360 minutes.")
            panel["agenda"] = [
                {"title": item["title"].strip(), "minutes": item["minutes"]} for item in agenda
            ]
            panel["agenda_index"] = min(panel["agenda_index"], max(0, len(agenda) - 1))
            if save_series is True and panel["series"]:
                templates = self.store.settings().get("agenda_templates", {})
                templates[panel["series"]] = panel["agenda"]
                self.store.save_settings({"agenda_templates": templates})
        else:
            raise ValueError("Choose a meeting panel action.")
        self.store.put("meeting_panels", panel)
        return panel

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
        return {"batch_id": batch_id, "jobs": jobs,
                "tasks": task_rows(jobs, summaries, self.jobs.running_material())}

    def tasks(self) -> list[Record]:
        jobs = self.store.jobs()
        return task_rows(jobs, self.summaries.snapshot(jobs), self.jobs.running_material())

    def locate_source(self, id: str, media: str, queue: bool = False) -> Record:
        job = self.jobs.locate_source(id, media)
        if queue and job["state"] in {"failed", "cancelled", "inbox"}:
            self.jobs.queue(id, {})
            job = self.store.job(id)
        return job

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
                self._refresh_material_names(id, strict=patch.keys() == {"title"})
            except (OSError, ValueError):
                self.store.patch(id, title=job["title"])
                self.pending_material_names.discard(id)
                raise
        if event_key and not str(event_key).startswith("local:"):
            self.store.copy_event_tags_to_recording(id, str(event_key))
        if event and current["diarization_state"] == "ready":
            profiles = (
                self.jobs._participant_profiles(current) - self.jobs._participant_profiles(job)
            )
            if profiles and any(
                example["person_id"] in profiles
                for example in self.store.voice_examples(exclude=id, limit=1)
            ):
                with suppress(ValueError):
                    self.jobs.recognize_speakers(id)
        return self.store.job(id)

    def _job_event(self, name: str, fields: Record) -> None:
        if name in {"transcribed", "jobFailed", "speakerRecognition"}:
            with self.jobs.material_lock:
                self._refresh_material_names(fields["id"])
        self.emit(name, fields)

    def _refresh_material_names(self, id: str, *, strict: bool = False) -> None:
        if id not in self.pending_material_names:
            return
        try:
            if self._name_materials(self.store.job(id), refresh=True):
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
            self._refresh_material_names(id)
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

    def _name_materials(self, job: Record, *, refresh: bool = False) -> bool:
        id = job["id"]
        if (
            not re.fullmatch(r"[a-f0-9]{32}", id) or job["state"] == "running"
            or job["diarization_state"] == "running"
            or self.jobs.recognition_pending(id)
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
                    self.jobs._publish({**job, **changes}, raw)
            if changes or changed_summary:
                self.store.update_material_paths(id, changes, changed_summary)
        except Exception:
            for previous, target in reversed(moves):
                if not previous.exists():
                    target.rename(previous)
            raise
        return True

    def update_event_tags(self, id: str, tags: list[str]) -> list[str]:
        self.meeting(id)
        result = clean_tags(tags)
        return self.store.set_event_tags(id, result)

    def update_recording_tags(self, id: str, tags: list[str]) -> list[str]:
        self.store.job(id)
        result = clean_tags(tags)
        return self.store.set_recording_tags(id, result)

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

    def recognize_speakers(self, id: str) -> None:
        if any(upload["id"] == id for upload in self.export_progress.copy().values()):
            raise ValueError("Wait for the export to finish before recognizing speakers.")
        self.jobs.recognize_speakers(id)

    def rename_recording_tag(self, old: str, new: str) -> Record:
        old_tag = clean_tags([old])
        new_tag = clean_tags([new])
        if not old_tag or not new_tag:
            raise ValueError("Enter a tag name.")
        if old_tag[0] == new_tag[0]:
            return {"tag": new_tag[0], "count": 0}
        count = self.store.rename_recording_tag(old_tag[0], new_tag[0])
        if count is None:
            raise ValueError("Tag not found.")
        return {"tag": new_tag[0], "count": count}

    def remove_transcript(self, id: str) -> str | None:
        if any(upload["id"] == id for upload in list(self.export_progress.values())):
            raise ValueError("Wait for the export to finish before deleting the transcript.")
        return self.jobs.remove_transcript(id)

    @staticmethod
    def task_id(id: str) -> tuple[str, str]:
        if not isinstance(id, str) or not re.fullmatch(r"[a-f0-9]{32}:(transcription|summary)", id):
            raise ValueError("Choose a task.")
        job_id, kind = id.rsplit(":", 1)
        return job_id, kind

    def cancel_task(self, id: str) -> None:
        job_id, kind = self.task_id(id)
        if kind == "summary":
            with self.jobs.material_lock:
                self.summaries.cancel(job_id)
        else:
            self.jobs.cancel(job_id)

    def delete_task(self, id: str) -> Record:
        job_id, kind = self.task_id(id)
        if kind == "transcription":
            return self.jobs.clear_task(job_id)
        with self.jobs.material_lock:
            self.summaries.dismiss(job_id)
        return {"cleared": "summary"}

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

    def calendar_drive(
        self, calendar: str, destination: str = "", kinds: list | None = None
    ) -> None:
        calendars = self.store.records("calendars")
        if calendar not in {f"{row['account']}/{row['id']}" for row in calendars}:
            raise ValueError("Choose a connected calendar.")
        preferences = self.store.settings().get("calendar_drive", {})
        if not destination:
            preferences.pop(calendar, None)
        else:
            folder = self.store.record("destinations", destination)
            if folder["type"] != "drive" or not isinstance(kinds, list) or not kinds or any(
                not isinstance(kind, str) or kind not in DRIVE_KINDS for kind in kinds
            ):
                raise ValueError("Choose a Google Drive folder and at least one material.")
            destinations = {}
            same_folder = {row["kind"]: row for row in self.store.records("destinations")
                           if row.get("account") == folder["account"]
                           and row.get("folder") == folder["folder"]}
            for kind in dict.fromkeys(kinds):
                row = same_folder.get(kind) or {**folder, "kind": kind, "id": uuid5(
                    NAMESPACE_URL, f"{folder['account']}/{folder['folder']}/{kind}"
                ).hex}
                self.store.put("destinations", row)
                destinations[kind] = row["id"]
            preferences[calendar] = {"folder": destination, "destinations": destinations}
        self.store.save_settings({"calendar_drive": preferences})

    def export_calendar(self, id: str, destination: str, allow_cross_account: bool = False) -> None:
        job = self.store.job(id)
        event = self.store.record("events", job["event_key"] or "")
        policy = self.store.settings().get("calendar_drive", {}).get(
            f"{event['account']}/{event['calendar']}", {}
        )
        if not policy or policy["folder"] != destination:
            raise ValueError("The calendar's Drive folder changed. Review it before uploading.")
        sources = {"video": job.get("source"), "transcript": job.get("result")}
        summary = self.summaries.get(id)
        sources["summary"] = summary.get("path") if summary and summary.get("available") else None
        ready = [target for kind, target in policy["destinations"].items()
                 if sources[kind] and Path(sources[kind]).is_file()]
        if not ready:
            raise ValueError("The calendar's selected materials are not ready to upload.")
        for target in ready:
            self.export(id, target, allow_cross_account=allow_cross_account)

    def resume_exports(self) -> None:
        for row in self.store.records("uploads"):
            if not row.get("pending"):
                continue
            try:
                job = self.store.job(row["job"])
                if job["event_key"] != row.get("event_key"):
                    raise ValueError("Review the folder again because the linked meeting changed.")
                self.export(row["job"], row["destination"],
                            allow_cross_account=row.get("allow_cross_account") is True)
            except (KeyError, ValueError) as exc:
                self.store.put("uploads", {**row, "pending": False, "error": str(exc)})

    def export(
        self,
        id: str,
        destination: str,
        remove_video: bool = False,
        allow_cross_account: bool = False,
        move_original: bool = False,
    ) -> None:
        with self.jobs.material_lock:
            self._start_export(id, destination, remove_video, allow_cross_account, move_original)

    def _start_export(
        self,
        id: str,
        destination: str,
        remove_video: bool,
        allow_cross_account: bool,
        move_original: bool,
    ) -> None:
        job = self.store.job(id)
        dest = self.store.record("destinations", destination)
        if job["state"] not in {"ready", "review"}:
            raise ValueError("Wait for processing to finish before exporting.")
        if self.jobs.recognition_pending(id) or job["diarization_state"] in {"queued", "running"}:
            raise ValueError("Wait for speaker processing to finish before exporting.")
        if type(move_original) is not bool or (move_original and dest["type"] != "local"):
            raise ValueError("Choose a folder on this PC to move the original.")
        if remove_video and dest["type"] != "drive":
            raise ValueError("Use Move original to change the location of a local recording.")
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
            filename = job["source"] if video else job["result"]
            if not filename:
                raise ValueError("The local file is missing.")
            path = Path(filename)
        if not path.is_file():
            raise ValueError("The local file is missing.")
        if remove_video and not (video and self._removable_video(job)):
            raise ValueError("Cleanup is available for video recordings managed by studio-mtng.")
        key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
        if key in self.uploading:
            return
        if dest["type"] == "drive":
            self.store.put("uploads", {
                **self._upload_record(key), "id": key, "job": id, "destination": destination,
                "kind": kind, "pending": True, "error": "", "event_key": job["event_key"],
                "allow_cross_account": allow_cross_account is True,
            })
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
                if move_original and Path(result["path"]).resolve() != path.resolve():
                    target = Path(result["path"])
                    if md5_file(target) != md5_file(path):
                        raise RuntimeError("The moved file did not match the source. It was kept.")
                    if video:
                        self.store.patch(id, source=str(target))
                    elif kind == "transcript":
                        self.store.patch(id, result=str(target))
                    else:
                        row = self.store.record("meeting_summaries", id)
                        row["path"] = str(target)
                        row["updated_at"] = utcnow()
                        self.store.put("meeting_summaries", row)
                    path.unlink()
                    moved = True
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
                        "pending": False,
                        "error": "",
                        **({"verified_digest": remote.get("md5Checksum"),
                            "verified_size": path.stat().st_size} if remote else {}),
                        "updated_at": utcnow(),
                    },
                )
                if video and remove_video and not moved:
                    if md5_file(path) != remote["md5Checksum"]:
                        raise RuntimeError("The local video changed. It was kept.")
                    path.unlink()
                self.emit("exported", {"id": id, **result})
            except Exception as exc:
                retry = isinstance(exc, (URLError, TimeoutError, ConnectionError)) or (
                    isinstance(exc, GoogleError) and (exc.status in {408, 429} or exc.status >= 500)
                )
                self.store.put("uploads", {
                    **self._upload_record(key), "id": key, "job": id,
                    "destination": destination, "kind": kind,
                    "pending": dest["type"] == "drive" and retry,
                    "error": str(exc), "updated_at": utcnow(),
                })
                self.emit("failure", {"message": str(exc), "id": id})
            finally:
                with self.jobs.material_lock:
                    self.uploading.discard(key)
                    self.export_progress.pop(key, None)
                    self._refresh_material_names(id)

        Thread(target=run, daemon=True).start()

    def _upload_record(self, key: str) -> Record:
        try:
            return self.store.record("uploads", key)
        except ValueError:
            return {}

    def remove_drive_original(self, id: str, destination: str) -> None:
        with self.jobs.material_lock:
            job = self.store.job(id)
            dest = self.store.record("destinations", destination)
            key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
            saved = self._upload_record(key)
            kind = dest["kind"]
            if (dest["type"] != "drive" or not saved.get("complete") or saved.get("pending")
                    or saved.get("kind") != kind or saved.get("account") != dest["account"]
                    or not saved.get("verified_digest") or not saved.get("file_id")):
                raise ValueError("Upload to Drive and wait for verification before deleting.")
            if (job["state"] not in {"ready", "review"}
                    or job["diarization_state"] in {"queued", "running"}
                    or self.jobs.recognition_pending(id)
                    or any(upload["id"] == id for upload in self.export_progress.copy().values())):
                raise ValueError("Wait for processing and uploads to finish.")
            summary = self.summaries.get(id) or {}
            if kind == "summary" and summary.get("status") == "running":
                raise ValueError("Wait for the summary to finish.")
            materials = {"video": job.get("source"), "transcript": job.get("result"),
                         "summary": summary.get("path")}
            path = Path(materials[kind] or "")
            extensions = SUPPORTED_EXTENSIONS if kind == "video" else {".md"}
            if (not path.is_absolute() or path.is_symlink() or path.is_junction()
                    or path.resolve() != path or not path.is_file()
                    or path.suffix.lower() not in extensions
                    or (kind == "video" and job["origin"] == "history")):
                raise ValueError("This local original cannot be removed from Studio.")
            other_paths = [value for name, value in materials.items() if name != kind]
            other_paths.extend(value for item in self.store.jobs() if item["id"] != id
                               for value in (item.get("source"), item.get("result")))
            other_paths.extend(item.get("path") for item in self.store.records("meeting_summaries")
                               if item["id"] != id)
            if any(Path(value).resolve() == path for value in other_paths if value):
                raise ValueError("Another meeting uses this file. The local original was kept.")
            before = path.stat()
            digest = md5_file(path)
            remote = self.google.verified_copy(dest, saved)
            current = path.stat()
            if (not remote or remote.get("md5Checksum") != digest
                    or int(remote.get("size", -1)) != before.st_size
                    or before.st_size != current.st_size
                    or before.st_mtime_ns != current.st_mtime_ns
                    or not os.path.samestat(before, current) or path.resolve() != path):
                raise ValueError("The Drive file could not be verified against the local original. "
                                 "Upload the current file again before deleting it.")
            self.store.put("uploads", {**saved, "original_removed_at": utcnow()})
            path.unlink()

    def transcript(self, id: str) -> Record:
        content = self.jobs.transcript(id)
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

    def inspect_plugin(self, path: str, digest: str = "") -> Record:
        package = read_plugin(path)
        if digest and package.digest != digest:
            raise ValueError("The plugin file changed. Choose it again.")
        metadata = {"type": package.type, "manifest": package.manifest, "digest": package.digest,
                    "source": package.source}
        if package.type == "calendar":
            manifest, module, _ = CalendarPlugins.validate(package)
            return {**metadata, "manifest": manifest.model_dump(),
                    "access": calendar_access(manifest),
                    "update": self.calendars.plugin_update(manifest),
                    "wasm": b64encode(module).decode("ascii")}
        return metadata

    def verified_videos(self) -> list[str]:
        policy = self.store.settings().get("processing", {})
        if not policy.get("days") or not policy.get("video") or self.uploading:
            return []
        jobs = self.store.jobs()
        ready = []
        for job in jobs:
            receipt = job["remote"]
            key = receipt.get("original")
            if (not key or not receipt.get("days") or receipt.get("url") != policy["url"]
                    or job["origin"] != "native" or job["capture_state"] != "complete"
                    or job["state"] not in {"ready", "review"} or not job.get("result")
                    or job["diarization_state"] not in {"off", "ready"}
                    or not re.fullmatch(r"[a-f0-9]{32}", job["id"])
                    or not self._removable_video(job)
                    or not Path(job["result"]).is_file()
                    or time.time() < receipt["verified"] + max(
                        policy["days"], receipt["days"]
                    ) * 86400):
                continue
            path = Path(job["source"])
            folder = self.paths.recordings_dir.resolve() / job["id"]
            if path.resolve() != path or path.parent != folder or any(
                other["id"] != job["id"] and self.jobs._media_path(other) == path
                for other in jobs
            ):
                continue
            before = path.stat()
            server = Remote(policy["url"])
            if (server.request("/files/video/" + key, timeout=90).get("sha256") != key
                    or digest(path) != key):
                continue
            after = path.stat()
            if (os.path.samestat(before, after) and before.st_mtime_ns == after.st_mtime_ns
                    and before.st_size == after.st_size and not path.is_symlink()
                    and not self.uploading and self.store.job(job["id"]) == job
                    and self.store.settings().get("processing") == policy):
                ready.append(str(path))
                break
        return ready

    def remote_live(self, session: str, method: str, args: Record) -> Record:
        if method == "meetingStart":
            settings = self.store.settings().get("processing", {})
            if not settings.get("live"):
                raise ValueError("Server live transcription is disabled.")
            self.live_server = Remote(settings["url"])
        return self.live_server.request("/live", {
            "session": session, "method": method, "args": args,
        }, timeout=40 if method == "meetingStart" else 4)

    def process_here(self, id: str) -> None:
        self.store.process_here(id)
        self.jobs.wake.set()

    def dispatch(self, name: str, args: Record) -> object:
        methods = {
            "snapshot": self.snapshot,
            "liveSnapshot": self.live_snapshot,
            "detectedRecording": self.detected_recording,
            "browserCapture": self.detection.browser_capture,
            "meetingPanel": self.meeting_panel,
            "meetingAgendaSource": self.meeting_agenda_source,
            "recordingAgenda": self.recording_agenda,
            "meetingAnnotation": self.meeting_annotation,
            "preferences": self.preferences,
            "configureProcessing": lambda **values: configure(self.store, **values),
            "remoteLive": self.remote_live,
            "processHere": self.process_here,
            "verifiedVideos": self.verified_videos,
            "obsStart": self.obs_begin,
            "obsStop": self.obs.stop,
            "obsPause": self.obs.pause,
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
            "cancelTask": self.cancel_task,
            "removeRecording": self.remove_recording,
            "mergeRecordings": self.jobs.merge,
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
            "recognizeSpeakers": self.recognize_speakers,
            "excludeVoiceExample": self.store.exclude_voice_example,
            "summarySettings": self.summaries.settings,
            "saveSummaryPrompt": self.summaries.prompts.save,
            "importPromptFolder": self.summaries.prompts.import_folder,
            "getSummaryPrompt": self.summaries.prompts.usable,
            "promptDirectory": self.summaries.prompts.directory,
            "promptHistory": self.summaries.prompts.history,
            "summaryMarkdown": self.summaries.markdown,
            "saveSummaryAgent": self.summaries.save_agent,
            "summaryAgentSecret": self.summaries.agent_secret,
            "summaryDefault": self.summaries.defaults,
            "removeSummaryItem": self.summaries.remove,
            "prepareSummary": self.prepare_summary,
            "finishSummary": self.finish_summary,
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
            "calendarPluginPreview": self.calendars.plugins.preview,
            "inspectStudioPlugin": self.inspect_plugin,
            "calendarPluginInstall": self.calendars.install_calendar_plugin,
            "calendarPluginRemove": self.calendars.remove_calendar_plugin,
            "calendarPluginConnect": self.calendars.connect_calendar_plugin,
            "calendarPluginAuthorize": self.calendars.authorize_calendar_plugin,
            "calendarPluginAuthStatus": self.calendars.oauth.status,
            "calendarPluginAuthCancel": self.calendars.oauth.cancel,
            "calendarConnection": self.calendars.set_connected,
            "calendarRemoveConnection": self.calendars.remove_connection,
            "calendarWrite": self.calendar_write,
            "calendarLink": self.link_calendar_events,
            "disconnect": self.google.disconnect,
            "sync": self.calendars.sync,
            "folders": self.google.folders,
            "driveFolder": self.google.add_folder,
            "localFolder": self._local_folder,
            "export": self.export,
            "removeDriveOriginal": self.remove_drive_original,
            "calendarDrive": self.calendar_drive,
            "exportCalendar": self.export_calendar,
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
    def respond(message: Record) -> None:
        try:
            result = studio.dispatch(message["method"], message.get("args") or {})
            send({"id": message["id"], "result": result})
        except Exception as exc:
            send({"id": message.get("id"), "error": str(exc)})

    calendar_commands = {
        "inspectStudioPlugin", "calendarPluginPreview", "calendarPluginInstall",
        "calendarPluginRemove",
        "calendarPluginConnect", "calendarPluginAuthorize", "calendarPluginAuthCancel",
        "calendarWrite", "calendarLink", "calendarConnection",
        "calendarRemoveConnection", "disconnect",
    }
    with (
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="calendar") as calendar_worker,
        ThreadPoolExecutor(max_workers=1, thread_name_prefix="live") as live_worker,
    ):
        for line in sys.stdin:
            try:
                message = json.loads(line)
                method = message["method"]
                if not isinstance(method, str):
                    raise ValueError("Expected a desktop command name.")
            except (ValueError, KeyError, TypeError) as exc:
                send({"id": None, "error": str(exc)})
                continue
            if method in {"remoteLive", "configureProcessing"}:
                live_worker.submit(respond, message)
            elif method == "verifiedVideos":
                Thread(target=respond, args=(message,), daemon=True).start()
            elif method in calendar_commands:
                calendar_worker.submit(respond, message)
            else:
                respond(message)
    detached = True
    devnull = os.open(os.devnull, os.O_WRONLY)
    try:
        for fd in {1, 2}:
            os.dup2(devnull, fd)
    finally:
        os.close(devnull)
    studio.detach()
    while (studio.store.has_active_work() or studio.obs.recording
           or studio.obs.started or studio.uploading):
        time.sleep(1)
    studio.close()
    os._exit(0)
