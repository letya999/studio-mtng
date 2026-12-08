from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import re
import secrets
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Lock, Thread
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

from .calendar import google_event, moment, utc
from .jobs import md5_file
from .store import Record, Store

CALENDAR = "https://www.googleapis.com/calendar/v3"
DRIVE = "https://www.googleapis.com/drive/v3"
UPLOAD = "https://www.googleapis.com/upload/drive/v3"
TOKEN = "https://oauth2.googleapis.com/token"
SERVICE = "studio-mtng"
INSUFFICIENT_SCOPE = "ACCESS_TOKEN_SCOPE_INSUFFICIENT"


def secret(key: str) -> str:
    import keyring

    return keyring.get_password(SERVICE, key) or ""


def save_secret(key: str, value: str) -> None:
    import keyring

    keyring.set_password(SERVICE, key, value)


def remove_secret(key: str) -> None:
    import keyring
    from keyring.errors import PasswordDeleteError

    with contextlib.suppress(PasswordDeleteError):
        keyring.delete_password(SERVICE, key)


class GoogleError(RuntimeError):
    def __init__(self, status: int, message: str, code: str = "") -> None:
        super().__init__(f"Google ({status}): {message}")
        self.status = status
        self.code = code


class GoogleSignInRequired(RuntimeError):
    def __init__(self) -> None:
        super().__init__("Sign in to this Google account again.")


def request(
    url: str,
    *,
    method: str = "GET",
    token: str = "",
    headers: Record | None = None,
    body: bytes | None = None,
) -> tuple[int, Record, Record]:
    values = dict(headers or {})
    if token:
        values["Authorization"] = f"Bearer {token}"
    try:
        with urlopen(Request(url, data=body, method=method, headers=values), timeout=45) as res:
            raw = res.read()
            return res.status, res.headers, json.loads(raw) if raw else {}
    except HTTPError as exc:
        if exc.code == 308:
            return 308, exc.headers, {}
        error = None
        reason = ""
        try:
            data = json.loads(exc.read(65536))
            error = data.get("error")
            message = error.get("message") if isinstance(error, dict) else error
            details = error.get("details") if isinstance(error, dict) else None
            if isinstance(details, list) and any(
                isinstance(detail, dict) and detail.get("reason") == INSUFFICIENT_SCOPE
                for detail in details
            ):
                reason = INSUFFICIENT_SCOPE
        except (ValueError, AttributeError):
            message = ""
        raise GoogleError(
            exc.code, str(message or exc.reason), error if isinstance(error, str) else reason,
        ) from None


def request_token(values: Record) -> Record:
    return request(
        TOKEN,
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        body=urlencode(values).encode(),
    )[2]


def read_oauth_client(path: Path) -> tuple[Record, bytes]:
    try:
        with path.open("rb") as source:
            content = source.read(65_537)
        if len(content) > 65_536:
            raise ValueError("OAuth JSON is too large")
        raw = json.loads(content.decode("utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError("Could not read the Google OAuth JSON. Download it again.") from exc
    client = raw.get("installed") if isinstance(raw, dict) else None
    if not isinstance(client, dict) or not isinstance(client.get("client_id"), str):
        raise ValueError("Choose a Google OAuth JSON for a Desktop app.")
    if not client["client_id"].strip() or (
        "client_secret" in client and not isinstance(client["client_secret"], str)
    ):
        raise ValueError("Choose a valid Google OAuth JSON for a Desktop app.")
    return {key: client[key] for key in ("client_id", "client_secret") if key in client}, content


class Google:
    def __init__(self, store: Store, emit: Callable) -> None:
        self.store, self.emit = store, emit
        self.client_path = store.path.parent / "oauth" / "google-oauth.json"
        self.session: dict[str, tuple[str, float]] = {}
        self.lock = Lock()
        self.sync_lock = Lock()
        self.event_locks: dict[tuple[str, str], Lock] = {}
        self.call_refresh_at = -float("inf")
        self.synchronizing = False
        self.next_range: tuple[str, str] | None = None
        self.visible_range: tuple[str, str] | None = None
        self.poll_cursor = 0
        self.poll_failures: set[tuple[str, str]] = set()
        self.authorizing = False
        self.sign_in_cancelled = Event()

    def cancel_authorize(self) -> None:
        self.sign_in_cancelled.set()

    def set_oauth_client(self, path: str) -> None:
        _, content = read_oauth_client(Path(path))
        target = self.client_path
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=target.parent, suffix=".tmp", delete=False
        ) as output:
            temporary = Path(output.name)
            try:
                output.write(content)
                output.close()
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)

    def default_client(self) -> Record:
        if self.client_path.is_file():
            return read_oauth_client(self.client_path)[0]
        saved = secret("oauth-default")
        if not saved:
            raise ValueError("Choose a Google OAuth JSON to connect the first account.")
        return json.loads(saved)

    def authorize(
        self, path: str | None = None, full_drive: bool = False, account: str | None = None
    ) -> str:
        if self.authorizing:
            raise RuntimeError("Finish the Google sign-in already open in your browser.")
        hint = {}
        if account:
            existing = self.store.record("accounts", account)
            saved = secret(f"google:{account}")
            stored = json.loads(saved) if saved else self.default_client()
            client = {key: stored[key] for key in ("client_id", "client_secret") if key in stored}
            full_drive = existing.get("full_drive", False)
            hint = {"login_hint": existing["email"]}
        elif path:
            client, _ = read_oauth_client(Path(path))
        else:
            client = self.default_client()
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
        digest = hashlib.sha256(verifier.encode()).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        result: Record = {}

        class Callback(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:
                parts = urlsplit(self.path)
                fields = {k: v[0] for k, v in parse_qs(parts.query).items()}
                valid = parts.path == "/oauth" and secrets.compare_digest(
                    fields.get("state", ""), state
                )
                self.send_response(200 if valid else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                if valid:
                    result.update(fields)
                    self.wfile.write(b"Return to studio-mtng to see the result.")

        server = HTTPServer(("127.0.0.1", 0), Callback)
        server.timeout = 0.25
        callback = f"http://127.0.0.1:{server.server_port}/oauth"
        drive_scope = "drive" if full_drive else "drive.file"
        scope = "openid email " + " ".join(
            f"https://www.googleapis.com/auth/{item}"
            for item in ("calendar.calendarlist.readonly", "calendar.events.readonly", drive_scope)
        )
        url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(
            {
                "client_id": client["client_id"],
                "redirect_uri": callback,
                "response_type": "code",
                "scope": scope,
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "select_account consent",
                **hint,
            }
        )
        self.sign_in_cancelled.clear()
        self.authorizing = True

        def wait() -> None:
            try:
                with server:
                    deadline = time.monotonic() + 180
                    while not result and not self.sign_in_cancelled.is_set():
                        if time.monotonic() >= deadline:
                            break
                        server.handle_request()
                if self.sign_in_cancelled.is_set():
                    return
                if result.get("error") == "access_denied":
                    raise RuntimeError("Google sign-in was declined. Start again to grant access.")
                if not result.get("code"):
                    raise RuntimeError("Google sign-in did not return from the browser. Try again.")
                tokens = request_token(
                    {
                        **client,
                        "code": result["code"],
                        "code_verifier": verifier,
                        "grant_type": "authorization_code",
                        "redirect_uri": callback,
                    }
                )
                profile = request(
                    "https://openidconnect.googleapis.com/v1/userinfo",
                    token=tokens["access_token"],
                )[2]
                authorized = profile["sub"]
                if account and authorized != account:
                    raise ValueError("Choose the same Google account when signing in again.")
                refresh = tokens.get("refresh_token")
                if not refresh:
                    raise RuntimeError("Google did not grant offline access for this account.")
                with self.lock:
                    if self.sign_in_cancelled.is_set():
                        return
                    if account:
                        self.store.record("accounts", account)
                    if path and not secret("oauth-default"):
                        save_secret("oauth-default", json.dumps(client))
                    save_secret(
                        f"google:{authorized}", json.dumps({**client, "refresh_token": refresh})
                    )
                    self.session[authorized] = (
                        tokens["access_token"],
                        time.monotonic() + tokens.get("expires_in", 3600),
                    )
                    self.store.put(
                        "accounts",
                        {
                            "id": authorized,
                            "email": profile["email"],
                            "name": profile.get("name", profile["email"]),
                            "full_drive": full_drive,
                        },
                    )
                self.sync()
                self.emit("account", {"id": authorized})
            except Exception as exc:
                if not self.sign_in_cancelled.is_set():
                    self.emit("googleAuthFailed", {"message": str(exc)})
            finally:
                self.authorizing = False

        Thread(target=wait, daemon=True).start()
        return url

    def disconnect(self, account: str) -> None:
        with self.lock:
            remove_secret(f"google:{account}")
            self.session.pop(account, None)
            self.store.remove_account(account)

    def access(self, account: str) -> str:
        with self.lock:
            if account in self.session:
                token, expiry = self.session[account]
                if expiry > time.monotonic() + 60:
                    return token
            saved = secret(f"google:{account}")
            if not saved:
                self.store.require_google_sign_in(account)
                raise GoogleSignInRequired()
            if self.store.record("accounts", account).get("needs_sign_in"):
                raise GoogleSignInRequired()
            try:
                auth = request_token({**json.loads(saved), "grant_type": "refresh_token"})
            except GoogleError as exc:
                if exc.code != "invalid_grant":
                    raise
                self.store.require_google_sign_in(account)
                raise GoogleSignInRequired() from exc
            token = auth["access_token"]
            self.session[account] = (token, time.monotonic() + auth.get("expires_in", 3600))
            return token

    def pages(self, base: str, params: Record, key: str, token: str) -> Iterator[Record]:
        query = dict(params)
        while True:
            payload = request(base + "?" + urlencode(query), token=token)[2]
            yield from payload.get(key, [])
            if not payload.get("nextPageToken"):
                return
            query["pageToken"] = payload["nextPageToken"]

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
                for account in self.store.records("accounts"):
                    try:
                        self._sync_account(account["id"], *bounds)
                    except GoogleSignInRequired:
                        pass
                    except Exception as exc:
                        self._report_sync_failure((account["id"], ""), exc)
                self.emit("sync", {})
                with self.sync_lock:
                    if self.next_range is None:
                        self.synchronizing = False
                        return
                    bounds, self.next_range = self.next_range, None

        Thread(target=run, daemon=True).start()

    def start_polling(self) -> None:
        def run() -> None:
            while True:
                time.sleep(30)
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
            calendars = sorted(self.store.records("calendars"), key=lambda item: (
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
                self.store.records("calendars"), key=lambda row: (row["account"], row["id"])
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
            self._sync_calendar(calendar, *bounds)
            self.emit("sync", {})
        except GoogleSignInRequired:
            self.emit("sync", {})
        except Exception:
            self.emit("sync", {})
        finally:
            with self.sync_lock:
                next_range, self.next_range = self.next_range, None
                self.synchronizing = False
            if next_range:
                self.sync(*next_range)

    def _sync_account(self, account: str, start: str, end: str) -> None:
        try:
            token = self.access(account)
            calendars = [
                {
                    "id": row["id"],
                    "name": row.get("summaryOverride") or row["summary"],
                    "account": account,
                    "color": row.get("backgroundColor", "#4772be"),
                    "timeZone": row.get("timeZone", "UTC"),
                    "primary": row.get("primary", False),
                    "selected": row.get("selected", True),
                }
                for row in self.pages(f"{CALENDAR}/users/me/calendarList", {}, "items", token)
                if row.get("accessRole") not in {"freeBusyReader", "none"}
            ]
        except GoogleSignInRequired:
            raise
        except Exception as exc:
            self.store.calendar_sync_error(account, self._sync_reason(exc))
            raise
        self.store.sync_calendars(account, calendars)
        self.poll_failures.discard((account, ""))
        for calendar in calendars:
            try:
                self._sync_calendar(calendar, start, end, token=token)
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
        if isinstance(exc, GoogleError) and exc.status == 403 and (
            exc.code == INSUFFICIENT_SCOPE
            or "insufficient authentication scopes" in str(exc).lower()
        ):
            return "permission"
        return "network" if isinstance(exc, (URLError, TimeoutError)) else "failed"

    def _sync_calendar(
        self, calendar: Record, start: str, end: str, *, token: str | None = None
    ) -> None:
        key = (calendar["account"], calendar["id"])
        try:
            with self.event_locks.setdefault(key, Lock()):
                access = token or self.access(calendar["account"])
                self._refresh_events(calendar, access, start, end)
        except GoogleSignInRequired:
            raise
        except Exception as exc:
            self.store.calendar_sync_error(key[0], self._sync_reason(exc), key[1])
            self._report_sync_failure(key, exc)
            raise
        self.poll_failures.discard(key)

    def _refresh_events(self, calendar: Record, token: str, start: str, end: str) -> None:
        rows = self.pages(
            f"{CALENDAR}/calendars/{quote(calendar['id'], safe='')}/events",
            {"timeMin": start, "timeMax": end, "singleEvents": "true", "maxResults": 2500},
            "items",
            token,
        )
        events = [
            google_event(calendar["account"], calendar, row)
            for row in rows
            if row.get("status") != "cancelled" and row.get("start") and row.get("end")
        ]
        self.store.sync_events(calendar["account"], calendar["id"], start, end, events)

    def folders(self, account: str) -> list[Record]:
        token = self.access(account)
        return [
            {"id": row["id"], "name": row["name"]}
            for row in self.pages(
                f"{DRIVE}/files",
                {
                    "q": "mimeType = 'application/vnd.google-apps.folder' and trashed = false",
                    "fields": "nextPageToken,files(id,name,capabilities(canAddChildren))",
                    "supportsAllDrives": "true",
                    "includeItemsFromAllDrives": "true",
                    "pageSize": 1000,
                },
                "files",
                token,
            )
            if row.get("capabilities", {}).get("canAddChildren")
        ]

    def add_folder(self, account: str, folder: str, kind: str, label: str = "") -> Record:
        folder = folder.strip().rstrip("/")
        if folder.startswith("https://"):
            parts = urlsplit(folder)
            if parts.hostname != "drive.google.com":
                raise ValueError("Choose a Google Drive folder link.")
            folder = parts.path.rstrip("/").split("/")[-1]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", folder):
            raise ValueError("Choose a Google Drive folder ID or link.")
        token = self.access(account)
        details = request(
            f"{DRIVE}/files/{folder}?supportsAllDrives=true&"
            "fields=id,name,mimeType,capabilities(canAddChildren)",
            token=token,
        )[2]
        if details["mimeType"] != "application/vnd.google-apps.folder" or not details.get(
            "capabilities", {}
        ).get("canAddChildren"):
            raise ValueError("The selected account cannot add files to this Google Drive folder.")
        item = {
            "id": uuid5(NAMESPACE_URL, f"{account}/{folder}/{kind}").hex,
            "account": account,
            "folder": folder,
            "kind": kind,
            "label": label or details["name"],
            "type": "drive",
        }
        self.store.put("destinations", item)
        return item

    def upload(
        self, source: Path, dest: Record, export_id: str, progress: Callable, *, name: str
    ) -> Record:
        token = self.access(dest["account"])
        size, digest = source.stat().st_size, md5_file(source)
        if not size:
            raise ValueError("Cannot upload an empty file.")
        try:
            saved = self.store.record("uploads", export_id)
        except ValueError:
            saved = {}
        if saved.get("account", dest["account"]) != dest["account"]:
            raise ValueError("Choose the account that owns this Drive export.")
        changed = saved.get("digest") != digest
        if not saved.get("file_id"):
            generated = request(f"{DRIVE}/files/generateIds?count=1", token=token)[2]
            saved["file_id"] = generated["ids"][0]
            remote = None
        else:
            remote = self._uploaded(token, saved, dest)
        if changed:
            # A late response may have committed the previous attempt before the app closed.
            if remote:
                saved.update(verified_digest=remote["md5Checksum"],
                             verified_size=int(remote["size"]))
            remove_secret(f"upload:{export_id}")
            saved.update(id=export_id, size=size, digest=digest, account=dest["account"])
            self.store.put("uploads", saved)
        elif remote:
            remove_secret(f"upload:{export_id}")
            return remote
        session_key = f"upload:{export_id}"
        session = secret(session_key)
        offset = 0
        if session:
            try:
                status, headers, _ = self._put(session, token, b"", f"bytes */{size}")
                offset = self._offset(headers, size, status)
            except GoogleError as exc:
                if exc.status not in {404, 410}:
                    raise
                session = ""
        if not session:
            updating = bool(saved.get("verified_digest"))
            endpoint = f"{UPLOAD}/files" + (f"/{saved['file_id']}" if updating else "")
            metadata = {"name": name} if updating else {
                "id": saved["file_id"], "name": name, "parents": [dest["folder"]],
            }
            _, headers, _ = request(
                f"{endpoint}?uploadType=resumable&supportsAllDrives=true",
                method="PATCH" if updating else "POST",
                token=token,
                headers={
                    "Content-Type": "application/json",
                    "X-Upload-Content-Length": str(size),
                    "X-Upload-Content-Type": "application/octet-stream",
                },
                body=json.dumps(metadata).encode(),
            )
            session = headers["Location"]
            self._session_host(session)
            save_secret(session_key, session)
        with source.open("rb") as stream:
            while offset < size:
                stream.seek(offset)
                piece = stream.read(8 * 1024 * 1024)
                if not piece:
                    raise RuntimeError("The local file changed during upload.")
                status, headers, _ = self._put(
                    session,
                    token,
                    piece,
                    f"bytes {offset}-{offset + len(piece) - 1}/{size}",
                )
                next_offset = self._offset(headers, size, status)
                if next_offset <= offset:
                    raise RuntimeError("Google did not acknowledge the uploaded bytes. Retry.")
                offset = next_offset
                progress(offset / size)
        remote = self._uploaded(token, saved, dest)
        if not remote:
            raise RuntimeError("Google has not confirmed the uploaded file. Retry to verify.")
        remove_secret(session_key)
        return remote

    @staticmethod
    def _session_host(session: str) -> None:
        parts = urlsplit(session)
        if parts.scheme != "https" or parts.hostname != "www.googleapis.com":
            raise RuntimeError("Unexpected Google Drive upload endpoint.")

    def _put(self, session: str, token: str, data: bytes, content_range: str) -> tuple:
        self._session_host(session)
        return request(
            session,
            method="PUT",
            token=token,
            body=data,
            headers={"Content-Range": content_range, "Content-Type": "application/octet-stream"},
        )

    @staticmethod
    def _offset(headers: Record, size: int, status: int) -> int:
        if status != 308:
            return size
        last = headers.get("Range")
        return int(last.rsplit("-", 1)[1]) + 1 if last else 0

    @staticmethod
    def _uploaded(token: str, saved: Record, dest: Record) -> Record | None:
        try:
            remote = request(
                f"{DRIVE}/files/{saved['file_id']}?supportsAllDrives=true&"
                "fields=id,name,size,md5Checksum,parents,webViewLink,trashed",
                token=token,
            )[2]
        except GoogleError as exc:
            if exc.status == 404:
                if saved.get("verified_digest") or saved.get("complete"):
                    raise RuntimeError(
                        "The verified Drive file is missing or inaccessible."
                    ) from exc
                return None
            raise
        if not remote.get("trashed") and dest["folder"] in remote.get("parents", []):
            actual = (remote.get("md5Checksum"), int(remote.get("size", -1)))
            if actual == (saved.get("digest"), saved.get("size")):
                return remote
            if actual == (saved.get("verified_digest"), saved.get("verified_size")):
                return None
        raise RuntimeError("Drive returned a file whose folder or contents could not be verified.")
