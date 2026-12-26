from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from ..settings import DEFAULT_MODEL, AppPaths
from .archive_sync import ArchiveSync
from .calendar_plugins import GOOGLE_PLUGIN
from .calendar_sync import CalendarSync, calendar_connected, calendar_provider
from .exports import Exports
from .google import Google, secret
from .jobs import Jobs
from .materials import Materials
from .meeting_commands import MeetingCommands
from .meeting_data import (
    attach_materials,
    password_key,
    task_rows,
    validate_metadata,
)
from .obs import OBS
from .remote import Remote, configure
from .store import Record, Store
from .summaries import Summaries


def paths_for(data: Path) -> AppPaths:
    return AppPaths(
        root_dir=data.parent,
        data_dir=data,
        recordings_dir=Path(os.getenv("LWS_RECORDINGS_DIR", data / "recordings")),
        outputs_dir=Path(os.getenv("LWS_OUTPUTS_DIR", data / "outputs")),
        models_dir=Path(os.getenv("LWS_MODELS_DIR", data / "models")),
    )


class Studio:
    def __init__(self, data: Path, emit: Callable) -> None:
        self.store = Store(data / "studio.sqlite3")
        self.emit = emit
        self.google = Google(self.store, emit)
        self.calendars = CalendarSync(self.store, emit, self.google)
        self.google.on_authorized = self.calendars.sync
        self.paths = paths_for(data)
        self.jobs = Jobs(self.store, self.paths, self._job_event)
        self.summaries = Summaries(self.store, self.paths.outputs_dir)
        self.obs = OBS(
            self.store.settings,
            lambda: secret(password_key(self.store.settings().get("obs_host", "127.0.0.1"))),
            self.jobs.recordings.obs_finished,
            self.store.save_settings,
            emit,
        )
        self.meetings = MeetingCommands(self.store, self.calendars, self.obs, self.paths, emit)
        self.library = Materials(self.jobs, self.summaries, emit)
        self.exports = Exports(self.library, self.google)
        self.archive = ArchiveSync(self.jobs, self.summaries)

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
                self.library.name_materials(job)
            except (OSError, ValueError) as error:
                self.emit("materialNamingFailed", {
                    "id": job["id"], "errorType": type(error).__name__,
                })
        self.jobs.start()
        self.archive.start()
        self.obs.start()
        self.meetings.detection.start()
        self.calendars.sync()
        self.calendars.start_polling()
        self.exports.resume_exports()

    def detach(self) -> None:
        """Finish the queue without the app, leaving calls and calendars to its next engine."""
        self.meetings.detection.close()
        self.calendars.closed.set()
        if not (self.obs.recording or self.obs.started):
            self.obs.close()

    def close(self) -> None:
        self.archive.closed.set()
        self.jobs.close()

    def snapshot(self, light: bool = False) -> Record:
        settings = self.store.settings()
        jobs = self.store.jobs()
        events = [] if light else self.meetings.calendar_events()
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
            "people": self.jobs.transcripts.people_options(jobs),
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
            "calls": self.meetings.detected_calls(settings, None if light else events),
            "chrome_connected": self.meetings.detection.chrome_connected(),
            "obs": self.obs.status(),
            "settings": {
                k: v for k, v in settings.items()
                if k not in {"obs_last_started", "active_recording", "detector_policy",
                             "agenda_templates"}
                and not k.startswith("summary_default_")
            },
            "models": self.jobs.models.catalog(),
            "model_importing": self.jobs.models.model_importing,
            "model_catalog_refreshing": self.jobs.models.model_catalog_refreshing,
            "default_model": DEFAULT_MODEL,
            "syncing": self.calendars.synchronizing,
            "google_authorizing": self.google.authorizing,
            "google_oauth_path": (
                str(self.google.client_path) if self.google.client_path.is_file() else None
            ),
            "export_progress": dict(self.library.export_progress),
            "paths": {
                "recordings": str(self.paths.recordings_dir),
                "outputs": str(self.paths.outputs_dir),
                "models": str(self.paths.models_dir),
            },
        }

    def live_snapshot(self) -> Record:
        return self.snapshot(light=True)

    def import_media(self, media: str, event: str | None = None) -> Record:
        meeting = self.store.record("events", event) if event else None
        return self.jobs.recordings.import_media(media, meeting)

    def inspect_media_batch(self, paths: list[str]) -> list[Record]:
        if not isinstance(paths, list) or not 1 <= len(paths) <= 50:
            raise ValueError("Choose between 1 and 50 media files.")
        rows = []
        for media in paths:
            try:
                rows.append(self.jobs.recordings.inspect_media(media))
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
        job, created = self.jobs.recordings.import_media_once(media, meeting, batch_id)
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
        job = self.jobs.recordings.locate_source(id, media)
        if queue and job["state"] in {"failed", "cancelled", "inbox"}:
            self.jobs.queue(id, {})
            job = self.store.job(id)
        return job

    def _job_event(self, name: str, fields: Record) -> None:
        if name in {"transcribed", "jobFailed", "speakerRecognition"}:
            with self.jobs.material_lock:
                self.library.refresh_material_names(fields["id"])
        self.emit(name, fields)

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

    def remote_live(self, session: str, method: str, args: Record) -> Record:
        if method == "meetingStart":
            settings = self.store.settings().get("processing", {})
            if not settings.get("live"):
                raise ValueError("Server live transcription is disabled.")
            self.live_server = Remote.for_target(settings)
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
            "detectedRecording": self.meetings.detected_recording,
            "browserCapture": self.meetings.detection.browser_capture,
            "meetingPanel": self.meetings.meeting_panel,
            "meetingAgendaSource": self.meetings.meeting_agenda_source,
            "recordingAgenda": self.meetings.recording_agenda,
            "meetingAnnotation": self.meetings.meeting_annotation,
            "preferences": self.meetings.preferences,
            "configureProcessing": lambda **values: configure(self.store, **values),
            "archive": self.archive.request,
            "exportArchive": self.archive.export,
            "remoteLive": self.remote_live,
            "processHere": self.process_here,
            "verifiedVideos": self.exports.verified_videos,
            "obsStart": self.meetings.obs_begin,
            "obsStop": self.obs.stop,
            "obsPause": self.obs.pause,
            "obsPrepare": self.obs.prepare,
            "obsTest": self.meetings.obs_test,
            "nativeFinished": self.jobs.recordings.native_finished,
            "importMedia": self.import_media,
            "submitTranscription": self.submit_transcription,
            "inspectMediaBatch": self.inspect_media_batch,
            "submitTranscriptionBatch": self.submit_transcription_batch,
            "batchStatus": self.batch_status,
            "tasks": self.tasks,
            "locateSource": self.locate_source,
            "linkMeeting": self.library.link_meeting,
            "rediarize": self.jobs.inference.rediarize,
            "recordingMetadata": self.meetings.recording_metadata,
            "setEventTags": self.meetings.update_event_tags,
            "setRecordingTags": self.meetings.update_recording_tags,
            "setTagColor": self.meetings.set_tag_color,
            "renameRecordingTag": self.meetings.rename_recording_tag,
            "removeTranscript": self.library.remove_transcript,
            "deleteTask": self.delete_task,
            "cancelTask": self.cancel_task,
            "removeRecording": self.library.remove_recording,
            "mergeRecordings": self.jobs.merge,
            "materials": self.library.materials,
            "meetingFile": self.meetings.meeting_file,
            "attachMeetingFile": self.meetings.attach_meeting_file,
            "meetingFilePath": self.meetings.meeting_file_path,
            "suggestMeetingFiles": self.meetings.suggest_meeting_files,
            "preview": self.jobs.preview,
            "queue": self.jobs.queue,
            "cancel": self.jobs.cancel,
            "importHistory": self.jobs.recordings.import_history,
            "match": self.meetings.match,
            "transcript": self.library.transcript,
            "editTranscriptLine": self.library.edit_transcript_line,
            "editTranscriptLines": self.library.edit_transcript_lines,
            "recognizeSpeakers": self.library.recognize_speakers,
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
            "prepareSummary": self.library.prepare_summary,
            "finishSummary": self.library.finish_summary,
            "getSummary": self.summaries.get,
            "setSummary": self.summaries.set,
            "names": self.jobs.transcripts.name_speakers,
            "people": self.jobs.transcripts.people,
            "addPerson": self.jobs.transcripts.add_person,
            "updatePerson": self.jobs.transcripts.update_person,
            "linkParticipant": self.jobs.transcripts.link_participant,
            "media": self.library.media,
            "location": self.exports.location,
            "preload": self.jobs.models.preload,
            "importModel": self.jobs.models.import_model,
            "refreshModelCatalog": self.jobs.models.refresh_model_catalog,
            "authorize": self.google.authorize,
            "setOAuthClient": self.google.set_oauth_client,
            "cancelAuthorize": self.google.cancel_authorize,
            "calendarPluginPreview": self.calendars.plugins.preview,
            "inspectStudioPlugin": self.meetings.inspect_plugin,
            "calendarPluginInstall": self.calendars.install_calendar_plugin,
            "calendarPluginRemove": self.calendars.remove_calendar_plugin,
            "calendarPluginConnect": self.calendars.connect_calendar_plugin,
            "calendarPluginAuthorize": self.calendars.authorize_calendar_plugin,
            "calendarPluginAuthStatus": self.calendars.oauth.status,
            "calendarPluginAuthCancel": self.calendars.oauth.cancel,
            "calendarConnection": self.calendars.set_connected,
            "calendarRemoveConnection": self.calendars.remove_connection,
            "calendarWrite": self.meetings.calendar_write,
            "calendarLink": self.meetings.link_calendar_events,
            "disconnect": self.google.disconnect,
            "sync": self.calendars.sync,
            "folders": self.google.folders,
            "driveFolder": self.google.add_folder,
            "localFolder": self.exports.local_folder,
            "export": self.exports.export,
            "removeDriveOriginal": self.exports.remove_drive_original,
            "calendarDrive": self.exports.calendar_drive,
            "exportCalendar": self.exports.export_calendar,
            "detector": self.meetings.detection.pair,
        }
        if name not in methods:
            raise ValueError("Unknown desktop command")
        return methods[name](**args)
