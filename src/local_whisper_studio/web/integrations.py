"""Optional administrator-provisioned connectors. No remote shell or arbitrary URLs."""
from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.parse import quote, urlsplit

from ..desktop.calendar import calendar_event
from ..desktop.google import Google, request_token
from ..desktop.remote import Remote, origin
from ..desktop.store import Store
from ..timecode import format_timestamp
from .archive import identifier, text
from .repository import Conflict


class ServerGoogle(Google):
    def __init__(self, base, credentials):
        super().__init__(Store(base / "exports.sqlite3"), lambda *_: None)
        self.credentials = credentials

    def access(self, account):
        fields = ("client_id", "client_secret", "refresh_token")
        return request_token({
            **{key: self.credentials[key] for key in fields},
            "grant_type": "refresh_token",
        })["access_token"]

    def events(self, calendar, data):
        start, end = (datetime.fromisoformat(data[key]).astimezone(UTC) for key in ("start", "end"))
        if not timedelta(0) < end - start < timedelta(days=65):
            raise ValueError("Invalid calendar range")
        url = "https://www.googleapis.com/calendar/v3/calendars/" + quote(calendar, safe="")
        result = []
        for row in self.pages(url + "/events", {
            "timeMin": start.isoformat(), "timeMax": end.isoformat(), "singleEvents": "true",
        }, "items", self.access("web")):
            if row.get("status") != "cancelled" and "start" in row and "end" in row:
                result.append(calendar_event("web", {
                    "id": calendar, "name": "Google Calendar", "color": "#295fba",
                }, row))
        return {"events": result}


def transcript(row):
    return "\n\n".join(
        f"[{format_timestamp(s['start'])}] {s['speaker']}: {s['text']}" for s in row["segments"]
    )


class Integrations:
    def __init__(self, base: Path, config: dict, *, profile=None):
        self.profile = profile
        google = config.get("google", {})
        self.google = ServerGoogle(base, google) if google else None
        self.folder = google.get("folder", "")
        self.calendar = google.get("calendar", "")
        self.provider = config.get("summary", {})
        self.lock = Lock()
        if self.provider:
            origin(self.provider["url"])
            if not self.provider["url"].startswith("https://"):
                raise ValueError("HTTPS required")

    def services(self):
        agent = self.profile.current_agent() if self.profile else None
        return {
            "folder": self.folder,
            "calendar": bool(self.calendar),
            "provider": agent["name"] if agent else urlsplit(self.provider.get("url", "")).hostname,
        }

    def run(self, archive, action, data):
        if action == "events" and self.calendar:
            return self.google.events(self.calendar, data)
        row = archive.repo.get(identifier(data["id"]))
        if row["state"] != "ready" or row["revision"] != data["revision"]:
            raise Conflict
        if action == "summarize":
            prompt = text(data["prompt"], 24000)
            if not prompt:
                raise ValueError("Missing prompt")
            comment = text(data.get("comment", ""), 8000)
            messages = [{"role": "system", "content": prompt},
                        {"role": "user", "content": transcript(row)}]
            if comment:
                messages.append({"role": "user", "content": comment})
            selected = data.get("agent_id")
            if selected is None:
                agent = self.profile.current_agent() if self.profile else None
            else:
                agents = self.profile.agents()["agents"] if self.profile else []
                agent = next((a for a in agents if a["id"] == selected
                              and not a["harnessMissing"]), None)
                if not agent and (agents or not self.provider
                                  or selected != urlsplit(self.provider["url"]).hostname):
                    raise ValueError("Choose an available agent")
            if agent:
                response = self.profile.complete(agent, messages)
            else:
                provider = self.provider
                response = Remote(provider["url"], provider["key"]).request(
                    "/v1/chat/completions", {"model": provider["model"], "messages": messages},
                    timeout=140,
                )
            summary = text(response["choices"][0]["message"]["content"], 1_048_576)
            if not summary:
                raise ValueError("Empty summary")
            return archive.repo.save({**row, "summary": summary, "edited": True, "excerpt": False})
        kind = data["kind"]
        if action != "drive" or kind not in {"original", "audio", "summary", "transcript"}:
            raise ValueError("Unknown material")
        material = "video" if kind in {"original", "audio"} else kind
        if self.profile and data.get("destination"):
            google = self.profile.google
            dest = self.profile.store.record("destinations", identifier(data["destination"]))
            if dest["kind"] != material or dest["type"] != "drive":
                raise ValueError("Choose a matching destination")
        elif self.folder and data.get("folder") == self.folder:
            google = self.google
            dest = google.add_folder("web", self.folder, material)
        else:
            raise ValueError("Choose a configured destination")
        with self.lock, TemporaryDirectory() as folder:
            if kind in {"original", "audio"}:
                path = archive.media(row[kind], kind)
                ext = row["ext"] if kind == "original" else "flac"
            else:
                ext = "md"
                path = Path(folder) / "export.md"
                body = row["summary"] if kind == "summary" else transcript(row)
                path.write_text(body, encoding="utf-8")
            filename = re.sub(r"[\\/\x00-\x1f]", "-", row["title"])[:130]
            google.upload(path, dest, row["id"] + "-" + dest["id"] + "-" + kind,
                               lambda _: None, name=f"{filename}-{kind}.{ext}", cache_session=False)
            return {"ok": True}
