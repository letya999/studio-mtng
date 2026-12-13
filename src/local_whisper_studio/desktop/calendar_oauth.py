"""Browser authorization for calendar plugins declaring a public MCP endpoint."""

import base64
import hashlib
import json
import secrets
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Event, Thread
from urllib.parse import parse_qs, urlencode, urlsplit

from .calendar_plugins import CalendarHTTPError, network_request, origin_of
from .store import Record


def request_json(url: str, data: bytes | None = None, content_type: str = "") -> Record:
    try:
        response = network_request("GET" if data is None else "POST", url, {
            "Accept": "application/json", **({"Content-Type": content_type} if data else {}),
        }, data)
        if response["status"] in {400, 401, 403}:
            raise CalendarHTTPError(401)
        if response["status"] != 200 and response["status"] != 201:
            raise ValueError("The calendar sign-in server did not respond successfully.")
        result = json.loads(response["body"])
        if not isinstance(result, dict) or "error" in result:
            raise ValueError("The calendar sign-in server returned an invalid response.")
        return result
    except (OSError, ValueError, KeyError) as exc:
        raise ValueError("Could not reach or validate the calendar sign-in server.") from exc


def endpoint(origin: str, url: str) -> str:
    if origin_of(url) != origin or not url.startswith(origin + "/") or "?" in url:
        raise ValueError("Calendar sign-in requires HTTPS endpoints on the declared server.")
    return url


def exchange(issuer: str, token_endpoint: str, client: Record,
             fields: Record, previous: Record | None = None) -> Record:
    credentials = {"client_id": client["client_id"], "client_secret": client["client_secret"]}
    result = request_json(endpoint(issuer, token_endpoint), urlencode({
        **fields, **credentials,
    }).encode(), "application/x-www-form-urlencoded")
    token = result.get("access_token")
    if (not isinstance(token, str) or not token or not token.isascii()
            or not token.isprintable() or any(ch.isspace() for ch in token)):
        raise ValueError("The calendar sign-in server did not issue a usable access token.")
    return {
        **credentials, "token_endpoint": token_endpoint, "access_token": token,
        "expires": time.time() + float(result.get("expires_in") or 3600),
        "refresh_token": result.get("refresh_token") or (previous or {}).get("refresh_token"),
    }


def renew(endpoint_url: str, saved: Record) -> Record:
    if not saved.get("refresh_token"):
        raise CalendarHTTPError(401)
    return exchange(origin_of(endpoint_url), saved["token_endpoint"], saved, {
        "grant_type": "refresh_token", "refresh_token": saved["refresh_token"],
    }, saved)


class CalendarOAuth:
    def __init__(self) -> None:
        self.current: Record = {}
        self.cancelled = Event()

    def start(self, service: str, scopes: tuple[str, ...],
              completed: Callable[[Record, Event], None]) -> Record:
        if self.current.get("status") == "waiting":
            raise ValueError("Finish or cancel the current calendar sign-in.")
        issuer = origin_of(service)
        discovery = request_json(issuer + "/.well-known/oauth-protected-resource")
        resource = discovery.get("resource")
        if not isinstance(resource, str) or origin_of(resource) != issuer:
            raise ValueError("The calendar server advertised an invalid authorization resource.")
        if issuer not in discovery.get("authorization_servers", []):
            raise ValueError("Calendar sign-in must use the declared server.")
        metadata = request_json(issuer + "/.well-known/oauth-authorization-server")
        client_auth_methods = metadata.get("token_endpoint_auth_methods_supported", [])
        if (metadata.get("issuer", "").rstrip("/") != issuer
                or "S256" not in metadata.get("code_challenge_methods_supported", [])
                or "client_secret_post" not in client_auth_methods):
            raise ValueError("The calendar server does not support the required browser sign-in.")
        authorize = endpoint(issuer, metadata.get("authorization_endpoint", ""))
        register = endpoint(issuer, metadata.get("registration_endpoint", ""))
        token = endpoint(issuer, metadata.get("token_endpoint", ""))
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        result: Record = {}
        if "scopes_supported" in metadata and not set(scopes) <= set(metadata["scopes_supported"]):
            raise ValueError("The calendar server does not provide the requested sign-in scopes.")
        scope = " ".join(scopes)

        class Callback(BaseHTTPRequestHandler):
            timeout = 3

            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:
                parts = urlsplit(self.path)
                fields = parse_qs(parts.query)
                returned = fields.get("state", [""])[0]
                valid = parts.path == "/calendar/oauth" and secrets.compare_digest(
                    returned.encode(), state.encode(),
                )
                self.send_response(200 if valid else 400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if valid:
                    result.update(code=fields.get("code", [""])[0])
                    self.wfile.write(b"Return to Studio to see the calendar sign-in result.")

        server = HTTPServer(("127.0.0.1", 0), Callback)
        server.timeout = 0.25
        callback = f"http://127.0.0.1:{server.server_port}/calendar/oauth"
        try:
            client = request_json(register, json.dumps({
                "client_name": "Studio Calendar", "redirect_uris": [callback],
                "response_types": ["code"], "grant_types": ["authorization_code", "refresh_token"],
                "token_endpoint_auth_method": "client_secret_post",
                **({"scope": scope} if scope else {}),
            }).encode(), "application/json")
            if not all(isinstance(client.get(key), str) and client[key]
                       for key in ("client_id", "client_secret")):
                raise ValueError("The calendar server could not register Studio.")
        except Exception:
            server.server_close()
            raise
        attempt = {"id": secrets.token_urlsafe(18), "status": "waiting"}
        self.current = attempt
        cancelled = self.cancelled = Event()

        def wait() -> None:
            try:
                with server:
                    until = time.monotonic() + 180
                    while not (result or cancelled.is_set() or time.monotonic() >= until):
                        server.handle_request()
                if cancelled.is_set():
                    return
                if not result.get("code"):
                    raise ValueError("Calendar sign-in expired or was declined. Start again.")
                credentials = exchange(issuer, token, client, {
                    "grant_type": "authorization_code", "code": result["code"],
                    "redirect_uri": callback, "code_verifier": verifier, "resource": resource,
                })
                if not cancelled.is_set():
                    completed(credentials, cancelled)
                    if not cancelled.is_set():
                        attempt["status"] = "connected"
            except (CalendarHTTPError, ValueError) as exc:
                attempt.update(message=str(exc), status="failed")
            except Exception:
                attempt.update(message="Could not complete calendar sign-in.", status="failed")

        Thread(target=wait, name="calendar-oauth", daemon=True).start()
        query = {
            "client_id": client["client_id"], "redirect_uri": callback,
            "response_type": "code", "code_challenge": challenge.rstrip(b"=").decode(),
            "code_challenge_method": "S256", "state": state, "resource": resource,
            **({"scope": scope} if scope else {}),
        }
        return {"id": attempt["id"], "url": authorize + "?" + urlencode(query)}

    def status(self, id: str) -> Record:
        return self.current.copy() if self.current.get("id") == id else {"status": "cancelled"}

    def cancel(self, id: str) -> None:
        if self.current.get("id") == id and self.current.get("status") == "waiting":
            self.cancelled.set()
            self.current["status"] = "cancelled"
