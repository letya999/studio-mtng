"""Versioned server-side data for the shared calendar, directory and prompt editor."""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from uuid import uuid4

from ..desktop.calendar import calendar_event
from ..desktop.meeting_data import clean_tags
from .repository import Conflict

CALENDAR = {"id": "studio", "name": "Studio Meeting", "color": "#295fba", "plugin": "studio"}
COMMANDS = {
    "calendarWrite": "calendar",
    "setEventTags": "tags", "setTagColor": "tags", "renameRecordingTag": "tags",
    "people": "people", "addPerson": "people", "updatePerson": "people",
    "excludeVoiceExample": "people",
    "summarySettings": "prompts", "summaryDefault": "prompts", "promptHistory": "prompts",
    "saveSummaryPrompt": "prompts", "removeSummaryItem": "prompts",
}


def text(value, limit):
    if not isinstance(value, str) or len(value) > limit or "\0" in value:
        raise ValueError("Invalid text")
    return value.strip()


def required(value, limit):
    value = text(value, limit)
    if not value:
        raise ValueError("Empty field")
    return value


def validated_tags(tags):
    if not isinstance(tags, list) or len(tags) > 20:
        raise ValueError("Invalid tags")
    return clean_tags([required(value, 50) for value in tags])


def metadata(data, previous):
    event = data.get("event", previous.get("event", ""))
    if event and not re.fullmatch("[0-9a-f]{32}", event):
        raise ValueError("Invalid event")
    return {
        "tags": validated_tags(data.get("tags", previous.get("tags", []))),
        "notes": text(data.get("notes", previous.get("notes", "")), 64_000),
        "attendees": text(data.get("attendees", previous.get("attendees", "")), 8000),
        "event": text(event, 32),
    }


def records(run, kind):
    rows = run("SELECT payload FROM workspace WHERE kind=? ORDER BY id", (kind,)).fetchall()
    return [json.loads(raw) for raw, in rows]


def version_of(data):
    version = data["version"]
    if type(version) is not int or not 0 < version < 2**31:
        raise ValueError("Invalid version")
    return version


def store(run, kind, key, payload, version):
    item = {**payload, "id": key, "version": version + 1}
    raw = json.dumps(item, ensure_ascii=False)
    if version:
        result = run("UPDATE workspace SET payload=?, version=version+1 "
                     "WHERE kind=? AND id=? AND version=?", (raw, kind, key, version))
    else:
        result = run("INSERT INTO workspace (payload,kind,id,version) VALUES (?,?,?,1) "
                     "ON CONFLICT DO NOTHING", (raw, kind, key))
    if not result.rowcount:
        raise Conflict
    return item


def remove(run, kind, key, version):
    result = run("DELETE FROM workspace WHERE kind=? AND id=? AND version=?", (kind, key, version))
    if not result.rowcount:
        raise Conflict
    return {}


def tag_state(run):
    return next(iter(records(run, "tags")), {"events": {}, "colors": {}, "version": 0})


def edit_tags(repo, run, action, data):
    state = tag_state(run)
    if type(data["version"]) is not int or data["version"] != state["version"]:
        raise Conflict
    events, colors = state["events"], state["colors"]
    if action == "setEventTags":
        key = data["id"]
        if not re.fullmatch("[0-9a-f]{32}", key):
            raise ValueError
        tags = validated_tags(data["tags"])
        if tags:
            events[key] = tags
        else:
            events.pop(key, None)
    else:
        rows = [json.loads(raw) for raw, in run(
            "SELECT info FROM meetings WHERE state <> 'trash' ORDER BY id"
        ).fetchall()]
        names = {tag.casefold() for tags in events.values() for tag in tags}
        names.update(tag.casefold() for row in rows for tag in row.get("tags", []))
        old = required(data["tag"] if action == "setTagColor" else data["old"], 50).casefold()
        if old not in names:
            raise Conflict
        if action == "setTagColor":
            if data["color"] not in ("gray", "pink", "lilac", "blue", "sage", "sand"):
                raise ValueError
            colors[old] = data["color"]
        else:
            new = " ".join(required(data["new"], 50).split())
            if old != new.casefold() and new.casefold() in names:
                raise Conflict

            def renamed(tags):
                return [new if t.casefold() == old else t for t in tags]

            for key in events:
                events[key] = renamed(events[key])
            if old in colors:
                colors[new.casefold()] = colors.pop(old)
            for row in rows:
                tags = renamed(row.get("tags", []))
                if tags == row.get("tags", []):
                    continue
                if row["state"] in {"queued", "running"}:
                    raise Conflict
                saved = run("SELECT content FROM meetings WHERE id=? AND revision=?",
                            (row["id"], row["revision"])).fetchone()
                if not saved:
                    raise Conflict
                repo.write(run, {**row, **json.loads(saved[0]), "tags": tags, "edited": True})
    return store(run, "tags", "catalog", state, state["version"])


def calendar(run, data):
    action = data["action"]
    if action not in {"create", "update", "delete"} or data["calendar"] != CALENDAR["id"]:
        raise ValueError
    if action == "delete":
        return remove(run, "calendar", data["id"], version_of(data))
    values = data["values"]
    begin, end = values["start"], values["end"]
    if not isinstance(begin, dict) or not isinstance(end, dict):
        raise ValueError
    field = "date" if "date" in begin else "dateTime"
    if action == "update":
        saved = run("SELECT payload FROM workspace WHERE kind='calendar' AND id=? AND version=?",
                    (data["id"], version_of(data))).fetchone()
        if not saved:
            raise Conflict
        remote_id = json.loads(saved[0])["remote_id"]
    else:
        remote_id = uuid4().hex
    raw = {
        "id": remote_id, "summary": required(values["summary"], 500),
        "description": text(values["description"], 64000),
        "location": text(values["location"], 2048),
        "start": {field: required(begin[field], 50)}, "end": {field: required(end[field], 50)},
    }
    row = calendar_event("studio", CALENDAR, raw)
    if row["end"] <= row["start"]:
        raise ValueError
    if action == "update":
        return store(run, "calendar", data["id"], row, data["version"])
    return store(run, "calendar", row["id"], row, 0)


def voice_examples(run, meeting, person):
    if not meeting.get("audio") or person not in meeting.get("people", []):
        return []
    key = meeting["id"]
    raw = run("SELECT content FROM meetings WHERE id=? AND revision=? AND state='ready'",
              (key, meeting["revision"])).fetchone()
    if not raw:
        return []
    excluded = {(e["start"], e["end"]) for e in records(run, f"excluded/{person}/{key}")}
    clips = {}
    for segment in json.loads(raw[0])["segments"]:
        if segment.get("person_id") != person:
            continue
        start, end = segment["start"], segment["end"]
        if start < end:
            clips[start, end] = {"start": start, "end": end, "excluded": (start, end) in excluded}
        if len(clips) == 20:
            break
    return list(clips.values())


def directory(run, action, data):
    profiles = records(run, "people")
    if action == "excludeVoiceExample":
        row = run("SELECT info FROM meetings WHERE id=? AND state='ready'",
                  (data["id"],)).fetchone()
        person = data["person_id"]
        if not row or not any(p["id"] == person for p in profiles):
            raise ValueError
        meeting = json.loads(row[0])
        for clip in voice_examples(run, meeting, person):
            if clip["start"] == data["start"] and clip["end"] == data["end"]:
                if not clip["excluded"]:
                    store(run, f"excluded/{person}/{meeting['id']}", uuid4().hex,
                          {"start": clip["start"], "end": clip["end"]}, 0)
                return {}
        raise ValueError
    if action == "people":
        meetings = run("SELECT info FROM meetings WHERE state='ready' ORDER BY started DESC")
        people = {p["id"]: {**p, "recordings": []} for p in profiles}
        for raw, in meetings.fetchall():
            row = json.loads(raw)
            for key in row.get("people", []):
                if key in people:
                    people[key]["recordings"].append({
                        "id": row["id"], "title": row["title"], "started": row["started"],
                        "examples": (voice_examples(run, row, key)
                                     if key == data.get("examplesFor") else []),
                    })
        return list(people.values())
    name = required(data["name"], 160)
    if action == "addPerson":
        return store(run, "people", uuid4().hex, {"name": name, "emails": []}, 0)
    key = data["id"]
    version = version_of(data)
    values = data["emails"]
    transfers = data.get("transfers", {})
    if not isinstance(transfers, dict) or type(data["is_self"]) is not bool:
        raise ValueError
    if not isinstance(values, list) or len(values) > 100:
        raise ValueError
    emails = list(dict.fromkeys(required(e, 254).lower() for e in values))
    if not all(re.fullmatch(r"[^\s@]+@[^\s@]+", e) for e in emails):
        raise ValueError
    own = data["is_self"] is True
    for p in profiles:
        if p["id"] == key:
            continue
        shared = set(p["emails"]).intersection(emails)
        if any(transfers.get(e) != p["id"] for e in shared):
            raise Conflict
        if shared or (own and p.get("is_self")):
            p["emails"] = [e for e in p["emails"] if e not in shared]
            if own:
                p["is_self"] = False
            store(run, "people", p["id"], p, p["version"])
    return store(run, "people", key, {"name": name, "emails": emails, "is_self": own},
                 version)


def prompts(run, action, data):
    items = records(run, "prompts")
    defaults = records(run, "default")
    if action == "summarySettings":
        selected = defaults[0]["prompt"] if defaults else ""
        if not any(p["id"] == selected for p in items):
            selected = items[0]["id"] if items else ""
        return {"prompts": items, "default_prompt": selected, "agents": []}
    key = data["id"]
    if action == "saveSummaryPrompt":
        name = required(data["name"], 120)
        version = version_of(data) if key else 0
        if key and not any(p["id"] == key for p in items):
            raise Conflict
        key = key or uuid4().hex
        item = store(run, "prompts", key, {
            "name": name, "body": required(data["body"], 24000),
            "filename": name + ".md", "created_at": datetime.now(UTC).isoformat(),
        }, version)
        run("INSERT INTO workspace(kind,id,version,payload) VALUES (?,?,?,?)",
            ("history/" + key, str(item["version"]), item["version"], json.dumps(item)))
        return item
    if not any(p["id"] == key for p in items):
        raise Conflict
    if action == "promptHistory":
        return sorted(records(run, "history/" + key), key=lambda p: -p["version"])
    if action == "removeSummaryItem":
        run("DELETE FROM workspace WHERE kind=?", ("history/" + key,))
        return remove(run, "prompts", key, version_of(data))
    return store(run, "default", "prompt", {"prompt": key},
                 defaults[0]["version"] if defaults else 0)


def command(repo, action, data):
    kind = COMMANDS[action]
    with repo.transaction() as run:
        if kind == "tags":
            return edit_tags(repo, run, action, data)
        if kind == "calendar":
            return calendar(run, data)
        if kind == "people":
            if action == "updatePerson":
                # Serialize address transfers and changes of the primary profile.
                run("UPDATE workspace SET version=version WHERE kind='people'")
            return directory(run, action, data)
        return prompts(run, action, data)
