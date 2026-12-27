from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .obs import local_obs
from .store import Record


def password_key(host: str) -> str:
    return "obs-password" if local_obs(host) else f"obs-password:{host}"


def validate_zone(value: str) -> None:
    if value != "local":
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError):
            raise ValueError("Enter an IANA time zone such as Europe/Moscow.") from None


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

def merged_lines(key, segments, offset, stop, groups):
    for line in segments:
        group = line.get("person_id") or (key, line.get("speaker_id"), line["speaker"])
        label = groups.setdefault(group, f"SPEAKER_{len(groups):02d}")
        yield {
            **line, "speaker_id": label, "start": min(stop, offset + line["start"]),
            "end": min(stop, offset + line["end"]),
        }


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
