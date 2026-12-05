from __future__ import annotations

import re
from datetime import UTC, datetime, time, timedelta
from html import unescape
from html.parser import HTMLParser
from itertools import chain
from pathlib import Path
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..settings import SUPPORTED_EXTENSIONS
from .store import Record

_URL = re.compile(r'https?://[^\s<>"\']+')
_CONFERENCE_HOSTS = (
    "meet.google.com", "zoom.us", "telemost.yandex.ru", "telemost.yandex.com",
    "slack.com", "teams.microsoft.com", "teams.live.com",
)
TRANSCRIPT_EXTENSIONS = {".md", ".txt", ".srt", ".vtt", ".pdf", ".docx", ".csv"}
_FILE_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})[ T_](\d{2})[-.:](\d{2})(?:[-.:](\d{2}))?")


def moment(value: str) -> datetime:
    when = datetime.fromisoformat(value)
    return when.replace(tzinfo=when.tzinfo or UTC).astimezone(UTC)


def utc(when: datetime) -> str:
    return when.astimezone(UTC).isoformat(timespec="seconds")


class Description(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs: list) -> None:
        if tag in {"br", "p", "div", "li"}:
            self.parts.append("\n")


def meeting_link(url: str) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        return ""
    host = parts.hostname.lower()
    path = parts.path.rstrip("/")
    if host == "calendar.google.com":
        return path + "?" + parts.query
    return host + path.lower()


def _conference_links(raw: Record) -> list[str]:
    conference = raw.get("conferenceData") or {}
    direct = [raw.get("hangoutLink") or ""] + [
        entry.get("uri") or "" for entry in conference.get("entryPoints") or []
        if entry.get("entryPointType") == "video"
    ]
    pasted = (
        link.rstrip(".,);]}") for field in ("location", "description")
        for link in _URL.findall(unescape(raw.get(field) or ""))
    )
    candidates = [(link, True) for link in direct]
    candidates.extend((link, False) for link in pasted)
    links = []
    for value, explicit in candidates:
        link = value.strip()
        try:
            parts = urlsplit(link)
            host = parts.hostname or ""
        except ValueError:
            continue
        if parts.scheme != "https" or not host or parts.username or parts.password:
            continue
        recognized = any(
            host == domain or host.endswith("." + domain) for domain in _CONFERENCE_HOSTS
        )
        if explicit or recognized:
            links.append(link)
    return list(dict.fromkeys(links))


def google_event(account: str, calendar: Record, raw: Record) -> Record:
    def boundary(item: Record) -> str:
        name = item.get("timeZone") or calendar.get("timeZone") or "UTC"
        try:
            zone = ZoneInfo(name)
        except ZoneInfoNotFoundError:
            zone = UTC
        if "dateTime" in item:
            when = datetime.fromisoformat(item["dateTime"])
            return utc(when if when.tzinfo else when.replace(tzinfo=zone))
        local = datetime.combine(
            datetime.fromisoformat(item["date"]).date(),
            time(),
            zone,
        )
        return utc(local)

    original = raw.get("originalStartTime")
    key = raw["id"]
    if original and raw.get("recurringEventId"):
        key = f"{raw['recurringEventId']}/{boundary(original)}"
    description = Description()
    description.feed(raw.get("description") or "")
    links = _conference_links(raw)
    return {
        "id": uuid5(NAMESPACE_URL, f"{account}/{calendar['id']}/{key}").hex,
        "account": account,
        "calendar": calendar["id"],
        "calendar_name": calendar["name"],
        "color": calendar["color"],
        "title": raw.get("summary") or "",
        "description": "".join(description.parts).strip(),
        "attendees": [
            a.get("displayName") or a["email"]
            for a in raw.get("attendees", [])
            if (a.get("displayName") or a.get("email")) and a.get("responseStatus") != "declined"
        ],
        "attendee_contacts": [
            {"name": a.get("displayName") or a["email"], "email": a["email"].strip().lower()}
            for a in raw.get("attendees", [])
            if a.get("email") and a.get("responseStatus") != "declined"
        ],
        "organizer": next((
            a.get("displayName") or a["email"] for a in raw.get("attendees", [])
            if a.get("organizer") and (a.get("displayName") or a.get("email"))
        ), ""),
        "start": boundary(raw["start"]),
        "end": boundary(raw["end"]),
        "all_day": "date" in raw["start"],
        "start_date": raw["start"].get("date"),
        "end_date": raw["end"].get("date"),
        "url": raw.get("htmlLink", ""),
        "meeting_url": links[0] if links else "",
        "links": links,
    }


def candidates(job: Record, events: list[Record], url: str = "") -> list[Record]:
    start, end = moment(job["started"]), moment(job["ended"] or job["started"])
    target = meeting_link(url or job.get("meeting_url") or "")
    matches = []
    for event in events:
        if event["all_day"]:
            continue
        starts, ends = moment(event["start"]), moment(event["end"])
        links = [event.get("url", ""), *event.get("links", [])]
        exact = bool(target and any(meeting_link(link) == target for link in links))
        overlap = min(end, ends) - max(start, starts)
        distance = abs((starts - start).total_seconds())
        if (exact and distance <= 86400) or overlap.total_seconds() > 0 or distance <= 600:
            matches.append((not exact, -overlap.total_seconds(), distance, event["id"], event))
    return [row[-1] for row in sorted(matches)[:10]]


def infer_media_interval(path: Path, duration: float | None) -> tuple[str, str, bool]:
    """Return start, end, and whether the start came from the file name."""
    stamp = _FILE_DATE.search(path.stem)
    if stamp:
        day, hour, minute, second = stamp.groups()
        start = datetime.fromisoformat(f"{day}T{hour}:{minute}:{second or '00'}").astimezone(UTC)
    else:
        end_dt = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        start = end_dt - timedelta(seconds=duration or 0)
    end = start + timedelta(seconds=duration or 0)
    return utc(start), utc(end), bool(stamp)


def meeting_files(directory: Path, event: Record) -> list[Record]:
    start, end = moment(event["start"]), moment(event["end"])
    if event.get("all_day"):
        return []
    entries = list(directory.iterdir())
    children = (
        path for entry in entries if entry.is_dir() and not entry.is_symlink()
        and entry.resolve().is_relative_to(directory) for path in entry.glob("*")
    )
    matches = []
    for path in chain(entries, children):
        extension = path.suffix.lower()
        if extension not in TRANSCRIPT_EXTENSIONS | SUPPORTED_EXTENSIONS:
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            stamp = _FILE_DATE.search(path.stem)
            if stamp:
                day, hour, minute, second = stamp.groups()
                when = datetime.fromisoformat(
                    f"{day}T{hour}:{minute}:{second or '00'}"
                ).astimezone(UTC)
            else:
                when = datetime.fromtimestamp(path.stat().st_mtime, UTC)
        except (OSError, ValueError):
            continue
        if start - timedelta(minutes=10) <= when <= end + timedelta(minutes=15):
            kind = "transcript" if extension in TRANSCRIPT_EXTENSIONS else "media"
            distance = abs((when - (start if stamp else end)).total_seconds())
            matches.append((distance, str(path), {
                "path": str(path), "name": path.name, "kind": kind,
            }))
    return [row[-1] for row in sorted(matches)[:10]]
