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
    "meet.google.com", "zoom.us", "zoom.com", "telemost.yandex.ru", "telemost.yandex.com",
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


def calendar_event(account: str, calendar: Record, raw: Record) -> Record:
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
    series = raw.get("recurringEventId")
    key = raw["id"]
    if original and series:
        key = f"{series}/{boundary(original)}"
    uid = raw.get("iCalUID")
    namespace = calendar.get("occurrence_namespace") or calendar.get("plugin") or "google"
    occurrence = f"{namespace}/{uid}" if uid else ""
    if occurrence and original:
        occurrence += "/" + (original.get("date") or boundary(original))
    description = Description()
    description.feed(raw.get("description") or "")
    links = _conference_links(raw)
    return {
        "id": uuid5(NAMESPACE_URL, f"{account}/{calendar['id']}/{key}").hex,
        "remote_id": raw["id"],
        "remote_version": raw.get("etag"),
        "occurrence": occurrence,
        "organizer_copy": bool(raw.get("organizer", {}).get("self")),
        "series": (
            uuid5(NAMESPACE_URL, f"{account}/{calendar['id']}/series/{series}").hex
            if series else None
        ),
        "account": account,
        "calendar": calendar["id"],
        "calendar_name": calendar["name"],
        "calendar_plugin": calendar.get("plugin"),
        "color": calendar["color"],
        "title": raw.get("summary") or "",
        "description": "".join(description.parts).strip(),
        "description_html": raw.get("description") or "",
        "event_location": raw.get("location") or "",
        "has_guests": bool(raw.get("attendeesOmitted")) or any(
            not attendee.get("organizer") for attendee in raw.get("attendees", [])
        ),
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
        "event_type": raw.get("eventType", "default"),
        "transparency": raw.get("transparency", "opaque"),
        "start_date": raw["start"].get("date"),
        "end_date": raw["end"].get("date"),
        "url": raw.get("htmlLink", ""),
        "meeting_url": links[0] if links else "",
        "links": links,
    }


def event_occurrences(events: list[Record]) -> list[Record]:
    def legacy(event: Record) -> str:
        room = meeting_link(event.get("meeting_url") or "")
        if room and event.get("title"):
            value = (event["start"], event["end"], event["title"].strip().casefold(), room)
        elif event.get("url"):
            value = (event["calendar"], event["url"])
        else:
            return event["id"]
        return "cached/" + uuid5(NAMESPACE_URL, repr(value)).hex

    identified = [(event, legacy(event)) for event in events]
    known: dict[str, set[str]] = {}
    counts: dict[tuple[str, str, str], int] = {}
    for event, fallback in identified:
        source = (fallback, event["account"], event["calendar"])
        counts[source] = counts.get(source, 0) + 1
        if key := event.get("occurrence"):
            known.setdefault(fallback, set()).add(key)
    ambiguous = {source[0] for source, count in counts.items() if count > 1}
    result = []
    for event, fallback in identified:
        matches = known.get(fallback, set())
        occurrence = event.get("occurrence")
        if not occurrence:
            occurrence = (
                event["id"] if fallback in ambiguous or len(matches) > 1
                else next(iter(matches), fallback)
            )
        result.append({**event, "occurrence": occurrence})
    return result


def unique_events(events: list[Record], linked: str = "") -> list[Record]:
    chosen: dict[str, Record] = {}

    def rank(event: Record) -> tuple:
        return (
            event["id"] == linked, len(event.get("attendees", [])),
            len(event.get("attendee_contacts", [])), bool(event.get("organizer_copy")),
        )

    for event in events:
        key = event.get("occurrence") or event["id"]
        if key not in chosen or rank(event) > rank(chosen[key]):
            chosen[key] = event
    return list(chosen.values())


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
    return unique_events([row[-1] for row in sorted(matches)], job.get("event_key") or "")[:10]


def conference_reference(url: str) -> tuple[str, str]:
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if parts.scheme != "https" or parts.username or parts.password or parts.port is not None:
            return "", ""
    except ValueError:
        return "", ""
    path = parts.path.rstrip("/")
    if host == "meet.google.com":
        code = re.fullmatch(r"/[a-z]{3}-[a-z]{4}-[a-z]{3}", path, re.I)
        return "Google Meet", path.lower() if code else ""
    if host in {"telemost.yandex.ru", "telemost.yandex.com"}:
        match = re.fullmatch(r"/j/(\d{6,18})", path)
        return "Yandex Telemost", match[1] if match else ""
    if host == "zoom.com" or host.endswith((".zoom.us", ".zoom.com")) or host == "zoom.us":
        match = re.fullmatch(r"/(?:j/|wc/(?:join/)?)?(\d{9,11})(?:/join)?", path)
        alias = re.fullmatch(r"/my/[\w.-]{1,80}", path, re.ASCII)
        return "Zoom", match[1] if match else path.casefold() if alias else ""
    if host == "app.slack.com" or host.endswith(".slack.com") or host == "slack.com":
        match = re.search(r"^/huddles?/([a-z0-9]+/[a-z0-9]+)$", path, re.I)
        return "Slack", match[1].casefold() if match else ""
    if host in {"teams.microsoft.com", "teams.live.com"}:
        return "Microsoft Teams", ""
    return "", ""


def call_candidates(call: Record, events: list[Record]) -> list[Record]:
    when = moment(call["started"])
    reference = call["reference"]
    if reference.startswith("https://"):
        _, reference = conference_reference(reference)
    matches = []
    for event in events:
        if event.get("all_day") or not (
            moment(event["start"]) - timedelta(minutes=10) <= when
            <= moment(event["end"]) + timedelta(minutes=5)
        ):
            continue
        for link in [event.get("meeting_url", ""), *event.get("links", [])]:
            if not link:
                continue
            client, candidate = conference_reference(link)
            if client != call["client"] or (reference and candidate != reference):
                continue
            matches.append(event)
            break
    return sorted(matches, key=lambda event: (event["start"], event["id"]))


def unlinked_call_candidates(call: Record, events: list[Record]) -> list[Record]:
    when = moment(call["started"])
    return sorted((
        event for event in events
        if not event.get("all_day") and moment(event["start"]) <= when <= moment(event["end"])
        and moment(event["end"]) - moment(event["start"]) <= timedelta(hours=8)
        and event.get("event_type", "default") == "default"
        and event.get("transparency") != "transparent"
        and (not call["reference"] or not any(
            conference_reference(link)[0]
            for link in (event.get("meeting_url", ""), *event.get("links", [])) if link
        ))
    ), key=lambda event: (event["start"], event["id"]))[:5]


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
