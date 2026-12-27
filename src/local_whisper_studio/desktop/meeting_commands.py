from __future__ import annotations

import math
import re
from base64 import b64encode
from collections.abc import Callable
from contextlib import suppress
from datetime import date
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid4, uuid5

from ..settings import AppPaths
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
from .calendar_plugins import CalendarPlugins, calendar_access
from .calendar_sync import CalendarSync, calendar_connected
from .detection import CLIENTS, MODES, Detection
from .dictation_input import dictation_terms
from .dictation_models import catalog as dictation_catalog
from .google import save_secret, secret
from .meeting_data import (
    clean_tags,
    password_key,
    validate_metadata,
    validate_zone,
)
from .obs import OBS, obs_host
from .plugin_package import read_plugin
from .store import Record, Store


class CalendarCommands:
    def __init__(self, store: Store, calendars: CalendarSync, emit: Callable) -> None:
        self.store, self.calendars, self.emit = store, calendars, emit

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


class MeetingCommands(CalendarCommands):
    def __init__(
        self, store: Store, calendars: CalendarSync, obs: OBS, paths: AppPaths, emit: Callable
    ) -> None:
        super().__init__(store, calendars, emit)
        self.obs = obs
        self.paths = paths
        self.detection = Detection(self.store.settings, self._detector_event, self._browser_offer)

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
