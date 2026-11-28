from __future__ import annotations

import json
import os
import re
import sys
from collections.abc import Callable
from pathlib import Path
from threading import Lock, Thread
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..settings import DEFAULT_MODEL, PATHS
from .calendar import TRANSCRIPT_EXTENSIONS, candidates, meeting_files
from .detection import Detection
from .google import Google, save_secret, secret
from .jobs import Jobs, copy_safe, md5_file, media_stem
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


class Studio:
    def __init__(self, data: Path, emit: Callable) -> None:
        self.store = Store(data / "studio.sqlite3")
        self.emit = emit
        self.google = Google(self.store, emit)
        self.jobs = Jobs(self.store, PATHS, emit)
        self.summaries = Summaries(self.store, PATHS.outputs_dir)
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
        PATHS.ensure()
        self.jobs.start()
        self.obs.start()
        self.detection.start()
        self.google.sync()
        self.google.start_polling()

    def snapshot(self) -> Record:
        settings = self.store.settings()
        jobs = self.store.jobs()
        return {
            "version": 1,
            "jobs": jobs,
            "events": self.store.records("events"),
            "event_tags": self.store.event_tags(),
            "summaries": self.summaries.snapshot(jobs),
            "calendars": self.store.records("calendars"),
            "accounts": self.store.records("accounts"),
            "destinations": self.store.records("destinations"),
            "obs": self.obs.status(),
            "settings": {k: v for k, v in settings.items()
                         if k != "obs_last_started" and not k.startswith("summary_default_")},
            "models": self.jobs.catalog(),
            "default_model": DEFAULT_MODEL,
            "syncing": self.google.synchronizing,
            "google_authorizing": self.google.authorizing,
            "google_oauth_path": (
                str(self.google.client_path) if self.google.client_path.is_file() else None
            ),
            "export_progress": dict(self.export_progress),
            "paths": {
                "recordings": str(PATHS.recordings_dir),
                "outputs": str(PATHS.outputs_dir),
                "models": str(PATHS.models_dir),
            },
        }

    def preferences(self, values: Record, obs_password: str | None = None) -> None:
        allowed = {
            "theme",
            "obs_path",
            "obs_port",
            "obs_host",
            "obs_recordings",
            "model",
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

    def submit_transcription(self, media: str, metadata: Record | None = None) -> Record:
        if not isinstance(media, str) or not media.strip():
            raise ValueError("Provide a local audio or video file path.")
        fields = {} if metadata is None else metadata
        limits = {"title": 160, "description": 32000, "meeting_url": 2048, "event_key": 32}
        allowed = {*limits, "attendees", "model", "diarize", "speaker_count", "track"}
        if not isinstance(fields, dict) or fields.keys() - allowed:
            raise ValueError("Unknown transcription field.")
        for key, limit in limits.items():
            if key in fields and (not isinstance(fields[key], str) or len(fields[key]) > limit):
                raise ValueError(f"Enter a valid {key} of up to {limit} characters.")
        people = fields.get("attendees", [])
        if not isinstance(people, list) or len(people) > 100 or any(
            not isinstance(person, str) or len(person) > 160 for person in people
        ):
            raise ValueError("Provide up to 100 attendee names.")
        if "diarize" in fields and type(fields["diarize"]) is not bool:
            raise ValueError("Diarization must be true or false.")
        options = self.jobs.queue_fields({"model": self.store.settings().get("model")}, fields)
        job = self.import_media(media, event=options.get("event_key"))
        if not options.get("title", "").strip():
            options.pop("title", None)
        self.jobs.queue(job["id"], options)
        return {"id": job["id"], "state": "queued"}

    def update_event_tags(self, id: str, tags: list[str]) -> list[str]:
        self.meeting(id)
        if not isinstance(tags, list) or len(tags) > 20:
            raise ValueError("Provide up to 20 tags.")
        if any(not isinstance(tag, str) or len(tag) > 50 for tag in tags):
            raise ValueError("Use tags of up to 50 characters.")
        values = {}
        for tag in tags:
            tag = " ".join(tag.split())
            if tag:
                values.setdefault(tag.casefold(), tag)
        result = list(values.values())
        self.store.set_event_tags(id, result)
        return result

    def remove_transcript(self, id: str) -> str | None:
        if any(upload["id"] == id for upload in list(self.export_progress.values())):
            raise ValueError("Wait for the export to finish before deleting the transcript.")
        return self.jobs.remove_transcript(id)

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
        if kind not in {"video", "transcript"} or not directory.is_dir():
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
        video = dest["kind"] == "video"
        path = Path(job["source"] if video else job["result"])
        if not path.is_file():
            raise ValueError("The local file is missing.")
        if remove_video and not (dest["type"] == "drive" and video and self._removable_video(job)):
            raise ValueError("Cleanup is available for video recordings managed by studio-mtng.")
        key = uuid5(NAMESPACE_URL, f"{id}/{destination}").hex
        if key in self.uploading:
            return
        self.uploading.add(key)
        self.export_progress[key] = {"id": id, "destination": destination, "progress": 0}

        def progress(value: float) -> None:
            self.export_progress[key] = {"id": id, "destination": destination, "progress": value}

        def run() -> None:
            try:
                name = (job["stem"] or media_stem(job)) + path.suffix
                if dest["type"] == "drive":
                    remote = self.google.upload(path, dest, key, progress, name=name)
                    result = {
                        "url": remote.get("webViewLink")
                        or f"https://drive.google.com/open?id={remote['id']}"
                    }
                else:
                    output = Path(dest["folder"]) / name
                    if output.exists() and md5_file(output) != md5_file(path):
                        output = output.with_stem(f"{output.stem} — {id[:8]}")
                    if not output.exists():
                        copy_safe(path, output)
                    elif md5_file(output) != md5_file(path):
                        raise FileExistsError("An export with this name already exists.")
                    result = {"path": str(output)}
                self.store.put(
                    "uploads",
                    {
                        **self._upload_record(key),
                        **result,
                        "id": key,
                        "job": id,
                        "destination": destination,
                        "kind": dest["kind"],
                        "complete": True,
                    },
                )
                if dest["type"] == "drive" and video and remove_video:
                    if md5_file(path) != remote["md5Checksum"]:
                        raise RuntimeError("The local video changed. It was kept.")
                    path.unlink()
                self.emit("exported", {"id": id, **result})
            except Exception as exc:
                self.emit("failure", {"message": str(exc)})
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
        content["exports"] = [
            {k: row[k] for k in ("kind", "path", "url", "destination") if k in row}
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

    def media(self, id: str, preview: bool = False) -> str | None:
        self.store.job(id)
        audio = PATHS.recordings_dir / id / ("preview.wav" if preview else "audio_16k_mono.wav")
        return str(audio) if audio.is_file() else None

    def location(self, id: str, kind: str) -> str:
        job = self.store.job(id)
        if kind not in {"source", "result"} or not job.get(kind) or not Path(job[kind]).exists():
            raise ValueError("The local file is missing.")
        return job[kind]

    def dispatch(self, name: str, args: Record) -> object:
        methods = {
            "snapshot": self.snapshot,
            "preferences": self.preferences,
            "obsStart": self.obs.begin,
            "obsStop": self.obs.stop,
            "obsPrepare": self.obs.prepare,
            "obsTest": self.obs_test,
            "nativeFinished": self.jobs.native_finished,
            "importMedia": self.import_media,
            "submitTranscription": self.submit_transcription,
            "setEventTags": self.update_event_tags,
            "removeTranscript": self.remove_transcript,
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
            "summarySettings": self.summaries.settings,
            "saveSummaryPrompt": self.summaries.save_prompt,
            "saveSummaryAgent": self.summaries.save_agent,
            "summaryAgentSecret": self.summaries.agent_secret,
            "summaryDefault": self.summaries.defaults,
            "removeSummaryItem": self.summaries.remove,
            "prepareSummary": self.summaries.prepare,
            "finishSummary": self.summaries.finish,
            "getSummary": self.summaries.get,
            "setSummary": self.summaries.set,
            "names": self.jobs.name_speakers,
            "media": self.media,
            "location": self.location,
            "preload": self.jobs.preload,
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

    def send(row: Record) -> None:
        with lock:
            stdout.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
            stdout.flush()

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
    os._exit(0)
