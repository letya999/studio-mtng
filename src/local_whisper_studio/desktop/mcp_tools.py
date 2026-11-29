from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime
from http.client import HTTPConnection, HTTPException
from pathlib import Path


def find_transcripts(
    database: Path, title: str = "", start: str = "", end: str = "", calendar: str = ""
) -> list[dict[str, str]]:
    if start:
        start = date.fromisoformat(start).isoformat()
    if end:
        end = date.fromisoformat(end).isoformat()
    if start and end and start > end:
        raise ValueError("Start date must not be after end date.")
    if not database.is_file():
        return []
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        rows = connection.execute("""
            SELECT jobs.id, jobs.title, jobs.started, jobs.result, events.data,
                jobs.origin, jobs.event_key
            FROM jobs LEFT JOIN events ON jobs.event_key = events.id
            WHERE jobs.state IN ('ready', 'review') AND jobs.result IS NOT NULL
            ORDER BY jobs.started DESC
        """).fetchall()
    matches = []
    for job_id, name, started, result, data, origin, event_key in rows:
        event = json.loads(data) if data else {}
        calendar_name = event.get("calendar_name", "")
        if not event_key and origin in {"file", "native"}:
            calendar_name = "Local recordings"
        day = datetime.fromisoformat(started).astimezone().date().isoformat()
        if (
            title.casefold() not in name.casefold()
            or calendar.casefold() not in calendar_name.casefold()
            or start
            and day < start
            or end
            and day > end
            or not Path(result).is_file()
        ):
            continue
        matches.append(
            {
                "id": job_id,
                "title": name,
                "date": started,
                "calendar": calendar_name,
                "path": str(Path(result).resolve()),
            }
        )
        if len(matches) == 100:
            break
    return matches


def desktop_command(database: Path, method: str, fields: dict) -> dict:
    try:
        endpoint = json.loads((database.parent / ".mcp-control.json").read_text(encoding="utf-8"))
        port, token = endpoint["port"], endpoint["token"]
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(token, str):
            raise ValueError("Invalid desktop endpoint")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Open studio-mtng before using this tool.") from exc
    try:
        with closing(HTTPConnection("127.0.0.1", port, timeout=185)) as connection:
            connection.request("POST", f"/{method}", body=json.dumps(fields).encode(), headers={
                "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            })
            response = connection.getresponse()
            reply = json.loads(response.read(65_537))
    except (OSError, HTTPException, ValueError) as exc:
        raise RuntimeError("studio-mtng did not respond. Check the app before retrying.") from exc
    if response.status != 200:
        raise RuntimeError(reply.get("error", "The desktop command failed."))
    return reply["result"]


def run(database: Path) -> None:
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("studio-mtng")

    @server.tool()
    def search_transcripts(
        title: str = "",
        start: str = "",
        end: str = "",
        calendar: str = "",
    ) -> list[dict[str, str]]:
        """Find local transcript paths by title, inclusive YYYY-MM-DD dates, and calendar."""
        return find_transcripts(database, title, start, end, calendar)

    @server.tool()
    def start_recording(
        event_id: str = "", title: str = "", attendees: list[str] | None = None,
        summarize: bool = False,
    ) -> dict:
        """Start recording with its configured backend, optionally linked to a calendar event."""
        metadata = {
            "event_key": event_id, "title": title, "attendees": attendees or [],
            "summarize": summarize,
        }
        return desktop_command(database, "recordStart", {
            key: value for key, value in metadata.items() if value not in ("", [])
        })

    @server.tool()
    def transcribe_file(
        path: str, title: str | None = None, description: str | None = None,
        attendees: list[str] | None = None, meeting_url: str | None = None,
        event_id: str | None = None, model: str | None = None, diarize: bool | None = None,
        speaker_count: int | None = None, audio_track: int | None = None,
    ) -> dict:
        """Queue local audio/video for transcription. Audio tracks are numbered from 1."""
        media = Path(path).expanduser()
        if not media.is_absolute():
            raise ValueError("Provide an absolute local file path.")
        metadata = {
            "title": title, "description": description, "attendees": attendees,
            "meeting_url": meeting_url, "event_key": event_id, "model": model, "diarize": diarize,
            "speaker_count": speaker_count,
            "track": audio_track - 1 if audio_track is not None else None,
        }
        return desktop_command(database, "submitTranscription", {
            "media": str(media),
            "metadata": {key: value for key, value in metadata.items() if value is not None},
        })

    @server.tool()
    def transcribe_files(
        paths: list[str], title: str | None = None, description: str | None = None,
        attendees: list[str] | None = None, meeting_url: str | None = None,
        event_id: str | None = None, model: str | None = None, diarize: bool | None = None,
        speaker_count: int | None = None, audio_track: int | None = None,
    ) -> dict:
        """Queue up to 50 local media files as one batch; each row has an ID or file error."""
        metadata = {
            "title": title, "description": description, "attendees": attendees,
            "meeting_url": meeting_url, "event_key": event_id, "model": model, "diarize": diarize,
            "speaker_count": speaker_count,
            "track": audio_track - 1 if audio_track is not None else None,
        }
        return desktop_command(database, "submitTranscriptionBatch", {
            "paths": paths,
            "metadata": {key: value for key, value in metadata.items() if value is not None},
        })

    @server.tool()
    def get_batch_status(batch_id: str) -> dict:
        """Return jobs and task states for one transcription batch."""
        return desktop_command(database, "batchStatus", {"batch_id": batch_id})

    @server.tool()
    def list_tasks() -> list[dict]:
        """List transcription and summary tasks exactly as exposed to the desktop UI."""
        return desktop_command(database, "tasks", {})

    @server.tool()
    def get_recording_materials(job_id: str) -> dict:
        """Return full local paths or links for video, transcript, summary, and audio."""
        return desktop_command(database, "materials", {"id": job_id})

    @server.tool()
    def get_recording_status(id: str = "") -> dict:
        """Return active capture state and the job created after the recording file closes."""
        return desktop_command(database, "recordingStatus", {"id": id})

    @server.tool()
    def list_summary_agents() -> dict:
        """Discover local CLI agents and list saved agents, prompt IDs, and defaults."""
        return desktop_command(database, "summaryOptions", {})

    @server.tool()
    def summarize_meeting(
        job_id: str = "", transcript_path: str = "", summary_path: str = "",
        prompt: str = "", prompt_id: str = "", comment: str = "", agent_id: str = "",
    ) -> dict:
        """Summarize a recording using its ID or exact path from search_transcripts.

        Summary path is optional and must be a separate Markdown file in that recording's output
        folder. A custom prompt overrides the selected prompt. A completed result includes its
        file path. If still running, call get_meeting_summary with the returned ID.
        """
        return desktop_command(database, "summarize", {
            "id": job_id, "transcript_path": transcript_path, "summary_path": summary_path,
            "prompt": prompt, "prompt_id": prompt_id, "comment": comment, "agent_id": agent_id,
        })

    @server.tool()
    def get_meeting_summary(job_id: str) -> dict | None:
        """Return the recording's summary status and Markdown file path, if available."""
        return desktop_command(database, "getSummary", {"id": job_id})

    @server.tool()
    def set_meeting_summary(job_id: str, path: str = "", markdown: str = "") -> dict:
        """Register a Markdown file in the recording folder or save supplied Markdown there."""
        return desktop_command(
            database, "setSummary", {"id": job_id, "path": path, "markdown": markdown}
        )

    server.run()
