from __future__ import annotations

import base64
import contextlib
import json
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from threading import Event, Lock, Thread
from uuid import NAMESPACE_URL, uuid5

from .calendar import calendar_event, moment, utc
from .calendar_oauth import CalendarOAuth, renew
from .calendar_plugins import (
    BITRIX_PLUGIN,
    GOOGLE_PLUGIN,
    YANDEX_PLUGIN,
    CalendarHTTPError,
    CalendarPluginManifest,
    bitrix_webhook,
    calendar_update,
    dav_address,
    ical_address,
    origin_of,
)
from .google import (
    INSUFFICIENT_SCOPE,
    Google,
    GoogleError,
    GoogleSignInRequired,
    remove_secret,
    save_secret,
    secret,
)
from .store import Record, Store


def calendar_provider(account: Record) -> str:
    return account.get("calendar_plugin") or GOOGLE_PLUGIN


def calendar_connected(
    disconnected: set[tuple[str, str]], account: str, calendar: str = "",
) -> bool:
    return (account, "") not in disconnected and (account, calendar) not in disconnected


class CalendarSync:
    def __init__(self, store: Store, emit: Callable, google: Google) -> None:
        self.store, self.emit, self.google = store, emit, google
        self.plugins = google.plugins
        self.lock = Lock()
        self.oauth = CalendarOAuth()
        self.closed = Event()
        self.refresh_lock = Lock()
        self.sync_lock = Lock()
        self.event_locks: dict[tuple[str, str], Lock] = {}
        self.call_refresh_at = -float("inf")
        self.synchronizing = False
        self.next_range: tuple[str, str] | None = None
        self.visible_range: tuple[str, str] | None = None
        self.poll_cursor = 0
        self.poll_failures: set[tuple[str, str]] = set()

    def snapshot(self) -> Record:
        accounts = self.store.records("accounts")
        disconnected = self.store.disconnected_calendars()
        removed = self.store.removed_calendars()
        account_plugins = {row["id"]: calendar_provider(row) for row in accounts}
        return {
            "calendars": [{
                **row,
                "connected": calendar_connected(disconnected, row["account"], row["id"]),
                "writable": bool(row.get("writable"))
                and calendar_connected(disconnected, row["account"], row["id"])
                and bool(self.plugins.get(account_plugins.get(row["account"], ""))),
            } for row in self.store.records("calendars")],
            "accounts": [row for row in accounts if calendar_provider(row) == GOOGLE_PLUGIN],
            "calendar_accounts": [{
                **row,
                "calendar_plugin": account_plugins[row["id"]],
                "calendar_connected": calendar_connected(disconnected, row["id"]),
                "calendar_plugin_available": bool(self.plugins.get(
                    account_plugins[row["id"]]
                )),
            } for row in accounts if calendar_connected(removed, row["id"])],
            "calendar_plugins": self.plugins.installed(),
            "destinations": self.store.records("destinations"),
        }

    def connection_account(self, account: str, calendar: str) -> Record:
        record = self.store.record("accounts", account)
        if calendar and not any(
            row["account"] == account and row["id"] == calendar
            for row in self.store.records("calendars")
        ):
            raise ValueError("Choose a calendar belonging to this account.")
        return record

    def set_connected(self, account: str, connected: bool, calendar: str = "") -> None:
        record = self.connection_account(account, calendar)
        if not calendar_connected(self.store.removed_calendars(), account, calendar):
            raise ValueError("Add the account again to restore its removed calendars.")
        if connected and not self.plugins.get(calendar_provider(record)):
            raise ValueError("Install the calendar plugin to reconnect this account.")
        self.store.set_calendar_connected(account, calendar, connected)
        if connected:
            self.sync()
        self.emit("sync", {})

    def remove_connection(self, account: str, calendar: str = "") -> None:
        with self.lock, self.google.lock, self.refresh_lock:
            record = self.connection_account(account, calendar)
            if not calendar and calendar_provider(record) != GOOGLE_PLUGIN:
                remove_secret(f"calendar:{account}")
            self.store.remove_calendar_connection(account, calendar)
        self.emit("sync", {})

    def _active_calendars(self) -> list[Record]:
        disconnected = self.store.disconnected_calendars()
        eligible = {row["id"] for row in self.store.records("accounts")
                    if self.plugins.get(calendar_provider(row))}
        return [
            row for row in self.store.records("calendars")
            if row["account"] in eligible
            and calendar_connected(disconnected, row["account"], row["id"])
        ]

    def connector(self, account: str, action: str, values: Record) -> Record:
        if not calendar_connected(self.store.disconnected_calendars(), account,
                                  values.get("calendar", "")):
            raise ValueError("Reconnect this calendar in Settings.")
        row = self.store.record("accounts", account)
        provider = calendar_provider(row)
        plugin = self.plugins.get(provider)
        if not plugin:
            raise ValueError("Install the calendar plugin for this account.")
        if connection := row.get("calendar_connection"):
            method = plugin.connection(connection)
            key = f"calendar:{account}"
            if method.kind == "browser":
                with self.refresh_lock:
                    value = secret(key)
                    if not value:
                        raise CalendarHTTPError(401)
                    saved = json.loads(value)
                    if saved["expires"] <= time.time() + 45:
                        saved = renew(method.endpoint, saved)
                        save_secret(key, json.dumps(saved))
                credential = "Bearer " + saved["access_token"]
            else:
                value = secret(key)
                if not value:
                    raise CalendarHTTPError(401)
                credential = self.method_credential(
                    method.kind, row.get("calendar_login", ""), value,
                )
            return self.plugins.call(provider, action, values, credential,
                                     connection=connection, portal=row.get("calendar_portal", ""),
                                     expected=plugin)
        if plugin.auth == "google":
            if action in {"create", "update", "delete"} and not row.get("calendar_write"):
                raise ValueError("Enable editing for this Google account before changing events.")
            credential = "Bearer " + self.google.access(account)
        elif plugin.auth == "none":
            credential = ""
        else:
            saved = secret(f"calendar:{account}")
            if not saved:
                raise CalendarHTTPError(401)
            legacy_auth = "password" if provider == YANDEX_PLUGIN else plugin.auth
            kind = row.get("calendar_auth", legacy_auth)
            if kind == "password":
                encoded = base64.b64encode(f"{row['email']}:{saved}".encode()).decode()
                credential = "Basic " + encoded
            elif kind == "webhook":
                credential = saved
            else:
                credential = f"{plugin.token_scheme} {saved}"
        return self.plugins.call(provider, action, values, credential, expected=plugin)

    def connect_calendar_plugin(
        self, plugin: str, login: str = "", password: str = "", token: str = "",
        expected_account: str = "", connection: str = "", portal: str = "",
    ) -> None:
        manifest = self.plugins.get(plugin)
        if not manifest or manifest.auth == "google":
            raise ValueError("Choose an installed calendar plugin.")
        if connection:
            method = manifest.connection(connection)
            if method.kind == "browser":
                raise ValueError("Start this calendar connection in your browser.")
            if method.kind != "webhook":
                self.connect_method(manifest, connection, login, portal, password or token,
                                    expected_account)
                return
        elif manifest.connections and manifest.auth != "webhook":
            raise ValueError("Choose a sign-in method from this calendar plugin.")
        auth = manifest.auth
        if expected_account:
            previous = self.store.record("accounts", expected_account)
            if calendar_provider(previous) != plugin:
                raise ValueError("Choose the plugin for this calendar account.")
            if plugin == YANDEX_PLUGIN and previous.get("calendar_auth", "password") == "password":
                auth = "password"
        browser = bool(manifest.oauth_url and auth != "password")
        login = login.strip()
        # API v1 integrations sent tokens in the password argument.
        credential_value = (token or password).strip() if auth in {"token", "webhook"} else password
        if ((not login and not browser and auth != "webhook") or len(login) > 254
                or len(credential_value) > 4096):
            raise ValueError("Enter a valid account name and credential.")
        if auth != "none" and (
            not credential_value or not credential_value.isprintable()
            or (auth == "token" and any(ch.isspace() for ch in credential_value))
        ):
            raise ValueError("Enter the calendar credential.")
        account_key = login.casefold()
        if auth == "webhook":
            origin, owner, credential = bitrix_webhook(credential_value)
            credential_value = credential
            account_key = f"{origin}/{owner}"
            login = f"{origin.removeprefix('https://')} · {owner}"
        elif auth == "password":
            encoded = base64.b64encode(f"{login}:{password}".encode()).decode()
            credential = "Basic " + encoded
        elif auth == "token":
            credential = f"{manifest.token_scheme} {credential_value}"
        else:
            credential = ""
        response = self.plugins.call(plugin, "calendars", {}, credential, expected=manifest)
        if not isinstance(response.get("items"), list):
            raise ValueError("The calendar service did not return a calendar list.")
        if browser:
            identity = response.get("account")
            if not isinstance(identity, str) or not identity.strip() or len(identity) > 254:
                raise ValueError("The calendar service did not identify the signed-in account.")
            identity = identity.strip()
            if login and login.casefold() != identity.casefold():
                raise ValueError("Sign in to the same calendar account when reconnecting.")
            login = identity
            account_key = identity.casefold()
            if manifest.oauth_api:
                provider_account = response.get("account_id")
                if not isinstance(provider_account, str) or not provider_account.isdecimal():
                    raise ValueError("Yandex Calendar did not return an account ID.")
                account_key = "yandex:" + provider_account
        account = uuid5(NAMESPACE_URL, f"calendar/{plugin}/{account_key}").hex
        if expected_account and expected_account != account:
            raise ValueError("Sign in to the same calendar account when reconnecting.")
        with self.lock:
            if self.plugins.get(plugin) is not manifest:
                raise ValueError("The calendar plugin changed during sign-in. Start again.")
            if expected_account and (account, "") in self.store.removed_calendars():
                raise ValueError("Add the calendar account again to restore it.")
            if auth != "none":
                save_secret(f"calendar:{account}", credential_value)
            self.store.put("accounts", {
                "id": account, "name": login, "email": login, "calendar_plugin": plugin,
                "full_drive": False, "calendar_auth": auth,
            })
            self.store.reconnect_calendar_account(account, add=not expected_account)
        self.sync()
        self.emit("account", {"id": account})

    @staticmethod
    def method_credential(kind: str, login: str, value: str) -> str:
        if kind == "basic":
            return "Basic " + base64.b64encode(f"{login}:{value}".encode()).decode()
        if kind == "browser":
            value = json.loads(value)["access_token"]
        if kind == "ical":
            return value
        return "Bearer " + value

    def connect_method(
        self, manifest: CalendarPluginManifest, connection: str, login: str, portal: str,
        credential: str, expected_account: str, cancelled: Event | None = None,
    ) -> None:
        method = manifest.connection(connection)
        login, portal, credential = login.strip(), portal.strip(), credential.strip()
        service = method.endpoint or connection
        account = ""
        if method.kind == "basic":
            if not login or ":" in login or len(login) > 254 or not login.isprintable():
                raise ValueError("Enter the calendar account login.")
            portal = dav_address(portal)
            site = origin_of(portal)
            account_key = f"{site}/{login.casefold()}"
            account = uuid5(NAMESPACE_URL, f"calendar/{manifest.id}/{service}/{account_key}").hex
            name = f"{login} · {site.removeprefix('https://')}"
            if expected_account and expected_account != account:
                raise ValueError("Sign in to the same calendar account when reconnecting.")
            if manifest.id == BITRIX_PLUGIN and portal.rstrip("/") in {
                site, site + "/bitrix/groupdav.php",
            }:
                with contextlib.suppress(ValueError):
                    previous = self.store.record("accounts", account)
                    saved_address = dav_address(previous.get("calendar_portal") or "")
                    if (calendar_provider(previous) == manifest.id
                            and previous.get("calendar_connection") == connection
                            and origin_of(saved_address) == site):
                        portal = saved_address
        elif method.kind == "ical":
            credential = ical_address(credential)
            portal = origin_of(credential)
        elif method.kind != "browser" and (not credential.isascii()
                                          or any(ch.isspace() for ch in credential)):
            raise ValueError("Enter a valid calendar access token.")
        if not credential or len(credential) > 16_384 or not credential.isprintable():
            raise ValueError("Enter a valid calendar credential.")
        response = self.plugins.call(
            manifest.id, "calendars", {}, self.method_credential(method.kind, login, credential),
            connection=connection, portal=portal, expected=manifest,
        )
        if not isinstance(response.get("items"), list):
            raise ValueError("The calendar service did not return a calendar list.")
        if method.kind == "ical":
            account_key = sha256(credential.encode()).hexdigest()
            first = next(iter(response["items"]), {})
            name = first.get("summary") or portal.removeprefix("https://")
        elif method.kind != "basic":
            account_key, name = response.get("account_id"), response.get("account")
            if not all(isinstance(value, str) and value.strip() and len(value) <= 254
                       for value in (account_key, name)):
                raise ValueError("The calendar service did not identify the signed-in account.")
        if not account:
            account = uuid5(NAMESPACE_URL, f"calendar/{manifest.id}/{service}/{account_key}").hex
        if method.kind == "ical" and expected_account:
            previous = self.store.record("accounts", expected_account)
            if (calendar_provider(previous) == manifest.id
                    and previous.get("calendar_connection") == connection
                    and previous.get("calendar_portal") == portal):
                account = expected_account
        if expected_account and expected_account != account:
            raise ValueError("Sign in to the same calendar account when reconnecting.")
        with self.lock, self.refresh_lock:
            if cancelled and cancelled.is_set():
                return
            if self.plugins.get(manifest.id) is not manifest:
                raise ValueError("The calendar plugin changed during sign-in. Start again.")
            if expected_account and (account, "") in self.store.removed_calendars():
                raise ValueError("Add the calendar account again to restore it.")
            save_secret(f"calendar:{account}", credential)
            self.store.put("accounts", {
                "id": account, "name": name, "email": login or name, "calendar_plugin": manifest.id,
                "full_drive": False, "calendar_connection": connection, "calendar_portal": portal,
                "calendar_login": login,
            })
            self.store.reconnect_calendar_account(account, add=not expected_account)
        self.sync()
        self.emit("account", {"id": account})

    def authorize_calendar_plugin(self, plugin: str, connection: str,
                                  expected_account: str = "") -> Record:
        manifest = self.plugins.get(plugin)
        if not manifest:
            raise ValueError("Choose an installed calendar plugin.")
        method = manifest.connection(connection)
        if method.kind != "browser" or not method.endpoint:
            raise ValueError("Choose a browser sign-in method.")
        if expected_account:
            previous = self.store.record("accounts", expected_account)
            if (calendar_provider(previous) != plugin
                    or previous.get("calendar_connection") != connection):
                raise ValueError("Choose the sign-in method for this calendar account.")
        def complete(credentials: Record, cancelled: Event) -> None:
            self.connect_method(manifest, connection, "", "", json.dumps(credentials),
                                expected_account, cancelled)

        return self.oauth.start(method.endpoint, method.scopes, complete)

    def bound_plugin_accounts(self, id: str) -> list[Record]:
        removed = self.store.removed_calendars()
        return [account for account in self.store.records("accounts")
                if calendar_provider(account) == id and (account["id"], "") not in removed]

    def plugin_update(self, manifest: CalendarPluginManifest) -> Record:
        with self.lock:
            review = calendar_update(self.plugins.previous(manifest.id), manifest)
            blocked = bool(review["reconnect"] and self.bound_plugin_accounts(manifest.id))
            return {**review, "blocked": blocked}

    def install_calendar_plugin(self, path: str, digest: str, approve: bool = False,
                                expected: dict | None = None) -> Record:
        with self.lock:
            installed = self.plugins.install(
                path, digest, approve=approve, expected=expected,
                can_reconnect=lambda id: not self.bound_plugin_accounts(id),
            )
        if self.store.records("accounts"):
            self.sync()
        return installed

    def remove_calendar_plugin(self, plugin: str) -> None:
        with self.lock:
            self.plugins.remove(plugin)
        self.emit("sync", {})

    def sync(self, start: str | None = None, end: str | None = None) -> None:
        now = datetime.now(UTC)
        with self.sync_lock:
            if start and end:
                self.visible_range = (utc(moment(start)), utc(moment(end)))
            lower, upper = self.visible_range or (
                utc(now - timedelta(days=45)),
                utc(now + timedelta(days=45)),
            )
            if self.synchronizing:
                self.next_range = (lower, upper)
                return
            self.synchronizing = True

        def run() -> None:
            bounds = (lower, upper)
            while True:
                disconnected = self.store.disconnected_calendars()
                for account in self.store.records("accounts"):
                    if (not calendar_connected(disconnected, account["id"])
                            or not self.plugins.get(calendar_provider(account))):
                        continue
                    try:
                        self._sync_account(account["id"], *bounds)
                    except GoogleSignInRequired:
                        pass
                    except Exception as exc:
                        self._report_sync_failure((account["id"], ""), exc)
                with self.sync_lock:
                    next_range, self.next_range = self.next_range, None
                    if next_range is None:
                        self.synchronizing = False
                self.emit("sync", {})
                if next_range is None:
                    return
                bounds = next_range

        Thread(target=run, daemon=True).start()

    def start_polling(self) -> None:
        def run() -> None:
            while not self.closed.wait(30):
                self.poll()

        Thread(target=run, daemon=True).start()

    def refresh_for_call(self, started: str) -> None:
        if not self.store.settings().get("calendar_poll", True):
            return
        with self.sync_lock:
            now = time.monotonic()
            if now - self.call_refresh_at < 15:
                return
            self.call_refresh_at = now
        when = moment(started)
        lower, upper = utc(when - timedelta(minutes=5)), utc(when + timedelta(minutes=12))

        def refresh(calendar: Record) -> None:
            with contextlib.suppress(Exception):
                self._sync_calendar(calendar, lower, upper)

        def run() -> None:
            calendars = sorted(self._active_calendars(), key=lambda item: (
                not item.get("primary"), not item.get("selected", True),
            ))
            with ThreadPoolExecutor(max_workers=4) as workers:
                for _ in workers.map(refresh, calendars):
                    pass
            self.emit("sync", {})

        Thread(target=run, daemon=True).start()

    def poll(self) -> None:
        if not self.store.settings().get("calendar_poll", True):
            return
        with self.sync_lock:
            if self.synchronizing:
                return
            calendars = sorted(
                self._active_calendars(), key=lambda row: (row["account"], row["id"])
            )
            if not calendars:
                return
            self.synchronizing = True
            calendar = calendars[self.poll_cursor % len(calendars)]
            self.poll_cursor = (self.poll_cursor + 1) % len(calendars)
            now = datetime.now(UTC)
            bounds = self.visible_range or (
                utc(now - timedelta(days=7)),
                utc(now + timedelta(days=7)),
            )
        try:
            with contextlib.suppress(Exception):
                self._sync_calendar(calendar, *bounds)
        finally:
            with self.sync_lock:
                next_range, self.next_range = self.next_range, None
                self.synchronizing = False
            if next_range:
                self.sync(*next_range)
            self.emit("sync", {})

    def _sync_account(self, account: str, start: str, end: str) -> None:
        try:
            record = self.store.record("accounts", account)
            plugin = calendar_provider(record)
            manifest = self.plugins.get(plugin)
            if not manifest:
                return
            result = self.connector(account, "calendars", {})
            can_write = manifest.write and not record.get("calendar_connection") and (
                manifest.auth != "google" or record.get("calendar_write")
            )
            calendars = [
                {
                    "id": row["id"],
                    "name": row.get("summaryOverride") or row["summary"],
                    "account": account,
                    "color": row.get("backgroundColor", "#4772be"),
                    "timeZone": row.get("timeZone", "UTC"),
                    "primary": row.get("primary", False),
                    "selected": row.get("selected", True),
                    "plugin": plugin,
                    "occurrence_namespace": manifest.occurrence_namespace or plugin,
                    "writable": bool(can_write and row.get("accessRole") in {"owner", "writer"}),
                    "can_authorize_write": bool(
                        manifest.write and manifest.auth == "google" and not can_write
                        and not record.get("calendar_connection")
                        and row.get("accessRole") in {"owner", "writer"}
                    ),
                }
                for row in result["items"]
                if row.get("accessRole") not in {"freeBusyReader", "none"}
            ]
        except GoogleSignInRequired:
            raise
        except Exception as exc:
            self.store.calendar_sync_error(account, self._sync_reason(exc))
            raise
        with self.lock:
            if self.plugins.get(plugin) is not manifest or not self.store.sync_calendars(
                account, calendars, require_account=True
            ):
                return
        self.poll_failures.discard((account, ""))
        for calendar in calendars:
            try:
                self._sync_calendar(calendar, start, end)
            except GoogleSignInRequired:
                raise
            except Exception:
                continue

    def _report_sync_failure(self, key: tuple[str, str], exc: Exception) -> None:
        if key not in self.poll_failures:
            self.emit("calendarSyncFailed", {
                "errorType": type(exc).__name__, "stage": self._sync_reason(exc),
            })
            self.poll_failures.add(key)

    @staticmethod
    def _sync_reason(exc: Exception) -> str:
        if isinstance(exc, CalendarHTTPError) and exc.status in {401, 403}:
            return "permission"
        if isinstance(exc, GoogleError) and exc.status == 403 and (
            exc.code == INSUFFICIENT_SCOPE
            or "insufficient authentication scopes" in str(exc).lower()
        ):
            return "permission"
        return "network" if isinstance(exc, OSError) else "failed"

    def _sync_calendar(self, calendar: Record, start: str, end: str) -> None:
        key = (calendar["account"], calendar["id"])
        plugin = calendar.get("plugin")
        try:
            with self.event_locks.setdefault(key, Lock()):
                if not calendar_connected(self.store.disconnected_calendars(), *key):
                    return
                manifest = self.plugins.get(plugin) if plugin else None
                if plugin and not manifest:
                    return
                result = self.connector(key[0], "events", {
                    "calendar": key[1], "start": start, "end": end,
                })
                events = [
                    calendar_event(key[0], calendar, row) for row in result["items"]
                    if row.get("status") != "cancelled" and row.get("start") and row.get("end")
                ]
                with self.lock:
                    if plugin and self.plugins.get(plugin) is not manifest:
                        return
                    self.store.sync_events(*key, start, end, events, require_calendar=True)
        except GoogleSignInRequired:
            raise
        except Exception as exc:
            self.store.calendar_sync_error(key[0], self._sync_reason(exc), key[1])
            self._report_sync_failure(key, exc)
            raise
        self.poll_failures.discard(key)
