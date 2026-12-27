"""The single-account web installation uses the same calendar and Drive commands as Studio."""
import json
from datetime import UTC, datetime, timedelta
from threading import Lock
from uuid import uuid4

from ..desktop.calendar_plugins import network_request, origin_of
from ..desktop.calendar_sync import CalendarSync
from ..desktop.credentials import save_secret, secret
from ..desktop.exports import calendar_drive
from ..desktop.google import Google
from ..desktop.meeting_commands import CalendarCommands
from ..desktop.oauth_callback import OAuthCallback
from ..desktop.store import Store
from ..desktop.summaries import Summaries
from .plugins import Plugins
from .workspace import required, text


class Profile:
    def __init__(self, base, origin, packages):
        self.store = Store(base / "profile.sqlite3")
        if origin and origin_of(origin) != origin:
            raise ValueError("Use an HTTPS origin for Studio OAuth.")
        self.callback = OAuthCallback(origin + "/api" if origin else "")
        self.google = Google(self.store, self.emit)
        self.calendars = CalendarSync(self.store, self.emit, self.google)
        self.google.callback = self.calendars.oauth.callback = self.callback
        self.google.on_authorized = self.calendars.sync
        self.commands = CalendarCommands(self.store, self.calendars, self.emit)
        self.plugins = Plugins(self.commands, packages)
        self.summaries = Summaries(self.store, base / "summaries")
        self.lock = Lock()
        self.auth_failed = False
        self.handlers = {
            "authorize": self.authorize, "cancelAuthorize": self.google.cancel_authorize,
            "setOAuthClient": self.set_client, "disconnect": self.google.disconnect,
            "folders": self.google.folders, "driveFolder": self.google.add_folder,
            "calendarDrive": lambda **data: calendar_drive(
                self.store, **data, server_calendars=("studio/studio", "web/web"),
            ),
            "calendarPluginConnect": self.calendars.connect_calendar_plugin,
            "calendarPluginAuthorize": self.calendars.authorize_calendar_plugin,
            "calendarPluginAuthStatus": self.calendars.oauth.status,
            "calendarPluginAuthCancel": self.calendars.oauth.cancel,
            "calendarConnection": self.calendars.set_connected,
            "calendarRemoveConnection": self.calendars.remove_connection,
            "calendarLink": self.commands.link_calendar_events,
            "pollCalendar": self.calendars.poll,
            "sync": self.sync, "saveSummaryAgent": self.save_agent,
        }

    def emit(self, event, _data):
        if event == "googleAuthFailed":
            self.auth_failed = True

    def snapshot(self):
        info = self.calendars.snapshot()
        return {
            **info, "events": self.commands.calendar_events(),
            "calendar_drive": self.store.settings().get("calendar_drive", {}),
            "google_authorizing": self.google.authorizing,
            "google_oauth_path": "web.json" if secret("oauth-default") else None,
            "oauthRedirect": self.callback.origin + "/oauth" if self.callback.origin else "",
            "authFailed": self.auth_failed,
        }

    def sync(self, start, end):
        lower, upper = (datetime.fromisoformat(v).astimezone(UTC) for v in (start, end))
        if not timedelta(0) < upper - lower < timedelta(days=65):
            raise ValueError
        self.calendars.sync(start, end)

    def set_client(self, content):
        client = json.loads(required(content, 65536).lstrip("\ufeff"))["web"]
        redirect = self.callback.origin + "/oauth"
        if (not self.callback.origin or not isinstance(client.get("redirect_uris"), list)
                or redirect not in client["redirect_uris"]):
            raise ValueError("Register the Studio redirect URI.")
        fields = {k: required(client[k], 1024) for k in ("client_id", "client_secret")}
        if not fields["client_id"].endswith(".apps.googleusercontent.com"):
            raise ValueError
        save_secret("oauth-default", json.dumps(fields))
        self.auth_failed = False

    def authorize(self, account=None, full_drive=None, calendar_plugin=None, calendar_write=None):
        with self.lock:
            self.auth_failed = False
            return self.google.authorize(account=account, full_drive=full_drive,
                                         calendar_plugin=calendar_plugin,
                                         calendar_write=calendar_write)

    def agents(self):
        catalog = self.plugins.catalog()
        result = self.summaries.agent_settings()
        for agent in result["agents"]:
            agent["harnessMissing"] = not any(
                item["id"] == agent["adapter"] for item in catalog["harnesses"]
            )
        return {**result, **catalog}

    def current_agent(self):
        config = self.agents()
        return next((a for a in config["agents"]
                     if a["id"] == config["default_agent"] and not a["harnessMissing"]), None)

    def save_agent(self, **data):
        harnesses = self.store.settings().get("harnesses", {})
        if data["kind"] != "api" or data["adapter"] not in harnesses:
            raise ValueError
        agent = {k: required(data[k], n) for k, n in (
            ("name", 120), ("adapter", 30), ("base_url", 512), ("model", 160),
        )}
        url = agent["base_url"].rstrip("/")
        if not url.startswith(origin_of(url) + "/") and url != origin_of(url):
            raise ValueError
        if "?" in url or not url.isascii() or not url.isprintable():
            raise ValueError
        if data["id"]:
            self.store.record("summary_agents", data["id"])
        agent.update(id=data["id"] or uuid4().hex, kind="api", base_url=url,
                     reasoning=text(data.get("reasoning", ""), 40))
        key = text(data.get("key", ""), 4096)
        if key and (not key.isascii() or not key.isprintable()):
            raise ValueError
        with self.lock:
            reference = "agent:" + agent["id"]
            self.summaries.save_agent(agent, reference if key else "" if data.get("clear_key")
                                      else None)
            if key or data.get("clear_key"):
                save_secret(reference, key)
            if not self.store.settings().get("summary_default_agent"):
                self.summaries.defaults("agent", agent["id"])

    def complete(self, agent, messages):
        url = agent["base_url"]
        headers = {"Content-Type": "application/json"}
        with self.lock:
            reference = self.summaries.agent_secret(agent["id"], url)
            if reference:
                headers["Authorization"] = "Bearer " + secret(reference)
        fields = {"model": agent["model"], "messages": messages}
        if agent["reasoning"]:
            fields["reasoning_effort"] = agent["reasoning"]
        response = network_request("POST", url + "/chat/completions", headers,
                                   json.dumps(fields).encode(), timeout=140)
        if response["status"] != 200:
            raise ValueError
        return json.loads(response["body"])

    def dispatch(self, archive, action, data):
        if not isinstance(data, dict):
            raise ValueError
        if action in self.handlers:
            return self.handlers[action](**data)
        if action in {"previewStudioPlugin", "installStudioPlugin", "cancelStudioPlugin",
                      "removeStudioPlugin"}:
            return self.plugins.change(action, data)
        if action == "calendarWrite" and data.get("account", "studio") != "studio":
            if data.get("original") and not any(
                row["id"] == data["original"] for row in self.store.records("events")
            ):
                data = {**data, "original": ""}
            return self.commands.calendar_write(**data)
        if action in {"removeSummaryItem", "summaryDefault"} and data.get("kind") == "agent":
            self.store.record("summary_agents", data["id"])
            if action == "summaryDefault":
                return self.summaries.defaults("agent", data["id"])
            self.summaries.remove("agent", data["id"])
            save_secret("agent:" + data["id"], "")
            return None
        result = archive.command(action, data)
        if action == "summarySettings":
            result.update(self.agents())
        if action == "list":
            result["profile"] = self.snapshot()
        return result
