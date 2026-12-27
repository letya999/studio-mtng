"""Versioned calendar connectors. Only the host can send requests or read credentials."""

import base64
import http.client
import ipaddress
import json
import re
import socket
import time
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import unquote, urlsplit, urlunsplit
from xml.etree import ElementTree

from pydantic import BaseModel, ConfigDict, Field

from .plugin_package import EXTENSION, MAX_PACKAGE, PluginPackage, pack_plugin, read_archive
from .store import Record

GOOGLE_PLUGIN = "studio.google-calendar"
YANDEX_PLUGIN = "studio.yandex-calendar"
BITRIX_PLUGIN = "studio.bitrix24-calendar"
BITRIX_READ_METHODS = {"calendar.section.get", "calendar.event.get"}
YANDEX_MCP = "https://mcp.360.yandex.net/v1/calendar/mcp"
YANDEX_ID = "https://login.yandex.ru/info"
YANDEX_READ_TOOLS = {"calendar.list_calendars", "calendar.list_events"}
MAX_RESPONSE = 4 * 1024 * 1024


class CalendarConnectionMethod(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")
    kind: str = Field(pattern=r"^(basic|token|browser|webhook|ical)$")
    label: str = Field(min_length=1, max_length=100)
    label_ru: str | None = Field(default=None, max_length=100)
    help: str | None = Field(default=None, max_length=400)
    help_ru: str | None = Field(default=None, max_length=400)
    endpoint: str | None = Field(default=None, max_length=450)
    read_tools: tuple[str, ...] = Field(default=(), max_length=100)
    scopes: tuple[str, ...] = Field(default=(), max_length=12)

    def trust(self) -> tuple:
        return self.kind, self.endpoint, frozenset(self.read_tools), frozenset(self.scopes)


class CalendarPluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api: int
    id: str = Field(pattern=r"^[a-z][a-z0-9-]*(?:\.[a-z0-9-]+)+$", max_length=90)
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=320)
    description_ru: str = Field(default="", max_length=320)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$", max_length=28)
    origin: str = Field(max_length=250)
    auth: str = Field(pattern=r"^(google|password|token|webhook|none)$")
    write: bool = False
    oauth_url: str | None = Field(default=None, max_length=600)
    token_scheme: str = Field(default="Bearer", pattern=r"^(Bearer|OAuth)$")
    oauth_api: str | None = Field(default=None, pattern=r"^yandex-calendar-mcp$")
    read_scopes: tuple[str, ...] = ()
    write_scopes: tuple[str, ...] = ()
    occurrence_namespace: str | None = Field(default=None, pattern=r"^[a-z0-9.-]+$", max_length=90)
    connections: tuple[CalendarConnectionMethod, ...] = Field(default=(), max_length=8)

    def connection(self, id: str) -> CalendarConnectionMethod:
        for method in self.connections:
            if method.id == id:
                return method
        raise ValueError("Choose a sign-in method from this calendar plugin.")


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.port not in {None, 443} or parts.fragment
            or not re.fullmatch(r"[a-zA-Z0-9.-]+", parts.hostname)):
        raise ValueError("Calendar plugins require a valid HTTPS server.")
    return "https://" + parts.hostname


def dav_address(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    parts = urlsplit(value)
    if (len(value) > 800 or not value.isascii() or not value.isprintable()
            or any(char.isspace() for char in value) or parts.query or "\\" in value):
        raise ValueError("Enter the HTTPS portal or CalDAV address without a query.")
    return origin_of(value) + (parts.path if parts.path != "/" else "")


def ical_address(value: str) -> str:
    if (not value or len(value) > 4096 or not value.isascii()
            or not value.isprintable() or any(char.isspace() for char in value)
            or "\\" in value):
        raise ValueError("Enter a valid HTTPS iCal export link.")
    origin = origin_of(value)
    parts = urlsplit(value)
    return origin + (parts.path or "/") + ("?" + parts.query if parts.query else "")


def calendar_access(manifest: CalendarPluginManifest) -> Record:
    def public_url(url: str) -> str:
        return urlunsplit(urlsplit(url)._replace(query="", fragment=""))

    network = []
    dynamic = manifest.auth == "webhook"
    if not dynamic:
        url = manifest.origin
        if manifest.auth == "google":
            url += "/calendar/v3/"
        network.append({"url": url, "kind": "calendar"})
    if manifest.auth == "google":
        network.extend([
            {"url": "https://accounts.google.com/o/oauth2/v2/auth", "kind": "signIn"},
            {"url": "https://oauth2.googleapis.com/token", "kind": "token"},
        ])
    if manifest.oauth_url:
        network.append({"url": public_url(manifest.oauth_url), "kind": "signIn"})
    if manifest.oauth_api == "yandex-calendar-mcp":
        network.extend([
            {"url": YANDEX_MCP, "kind": "calendar"}, {"url": YANDEX_ID, "kind": "identity"},
        ])
    for method in manifest.connections:
        if method.endpoint:
            endpoint = {"url": public_url(method.endpoint), "kind": "calendar"}
            if endpoint not in network:
                network.append(endpoint)
        dynamic |= method.kind in {"basic", "browser", "webhook", "ical"}
    return {"network": network, "dynamic": dynamic,
            "write": manifest.write and not manifest.oauth_api}


def calendar_update(before: CalendarPluginManifest | None, after: CalendarPluginManifest) -> Record:
    if before is None:
        return {"previous": "", "additions": [], "reconnect": False}
    old_access, new_access = calendar_access(before), calendar_access(after)
    additions = [{"kind": "network", "value": entry["url"]} for entry in new_access["network"]
                 if entry not in old_access["network"]]
    if new_access["write"] and not old_access["write"]:
        additions.append({"kind": "write", "value": ""})
    scopes_added = (set(after.read_scopes) - set(before.read_scopes)
                    | set(after.write_scopes) - set(before.write_scopes))
    additions.extend({"kind": "scope", "value": scope} for scope in sorted(scopes_added))
    old_methods = {method.id: method.trust() for method in before.connections}
    new_methods = {method.id: method.trust() for method in after.connections}
    additions.extend({"kind": "connection", "value": method.id} for method in after.connections
                     if old_methods.get(method.id) != method.trust())
    previous_sign_in = (before.origin, before.auth, before.token_scheme, before.oauth_url,
                        before.oauth_api)
    next_sign_in = (after.origin, after.auth, after.token_scheme, after.oauth_url, after.oauth_api)
    reconnect = previous_sign_in != next_sign_in
    # Existing Yandex CalDAV accounts continue using their Basic credential at the same origin.
    if (before.id == YANDEX_PLUGIN and before.origin == after.origin and before.auth == "password"
            and after.oauth_api == "yandex-calendar-mcp"):
        reconnect = False
    reconnect |= any(new_methods.get(id) != config for id, config in old_methods.items())
    if reconnect:
        additions.append({"kind": "credentials", "value": ""})
    return {"previous": before.version, "additions": additions, "reconnect": reconnect}


def bitrix_webhook(url: str) -> tuple[str, str, str]:
    try:
        origin = origin_of(url)
        parts = urlsplit(url)
        route = re.fullmatch(r"/rest/([1-9][0-9]{0,14})/[A-Za-z0-9_-]{1,256}/?", parts.path)
        if route and len(origin) <= 232 and url.isascii() and url.isprintable() and not (
            "?" in url or "#" in url or any(char.isspace() for char in url)
        ):
            return origin, route[1], origin + parts.path.rstrip("/") + "/"
    except ValueError:
        pass
    raise ValueError("Paste the HTTPS URL of an incoming Bitrix24 webhook.")


def xml_tree(raw: bytes) -> list:
    text = raw.decode("utf-8-sig")
    if "\0" in text or re.search(r"<!\s*(DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise ValueError("Unexpected declarations in the calendar response.")

    def node(element: ElementTree.Element, depth: int = 0) -> list:
        if depth > 32:
            raise ValueError("The calendar response is too deeply nested.")
        return [element.tag.rsplit("}", 1)[-1], element.text or "",
                [node(child, depth + 1) for child in element]]

    return node(ElementTree.fromstring(text))


def network_request(method: str, url: str, headers: Record, body: bytes | None, *,
                    timeout: int = 6) -> Record:
    """Resolve once and connect to the checked address while keeping TLS hostname validation."""
    parts = urlsplit(url)
    hostname = parts.hostname
    addresses = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    ips = tuple(dict.fromkeys(row[4][0] for row in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError("Calendar plugins can connect only to public HTTPS servers.")
    connection = http.client.HTTPSConnection(hostname, timeout=timeout)

    def connect(_address, timeout, source_address=None):
        for ip in ips:
            try:
                return socket.create_connection((ip, 443), timeout, source_address)
            except OSError:
                continue
        raise OSError("The calendar server is unavailable.")

    connection._create_connection = connect
    try:
        target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
        connection.request(method, target, body=body, headers=headers)
        response = connection.getresponse()
        content_type = response.getheader("Content-Type", "")
        if "text/event-stream" in content_type and body:
            request_id = json.loads(body).get("id")
            raw = rpc_response(response, request_id)
        else:
            raw = response.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise ValueError("The calendar server sent too much data.")
        payload: Record = {
            "status": response.status,
            "etag": response.getheader("ETag"),
            "session": response.getheader("Mcp-Session-Id"),
            "location": response.getheader("Location"),
            "body": raw.decode("utf-8", errors="replace"),
        }
        if 200 <= response.status < 300 and raw and "xml" in response.getheader("Content-Type", ""):
            payload["xml"] = xml_tree(raw)
            payload["body"] = ""
        return payload
    finally:
        connection.close()


def rpc_response(response: http.client.HTTPResponse, request_id: int | None) -> bytes:
    parts: list[bytes] = []
    remaining = MAX_RESPONSE
    while remaining > 0:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        if not line or remaining < 0:
            break
        if line.startswith(b"data:"):
            parts.append(line[5:].lstrip().rstrip(b"\r\n"))
        elif not line.strip() and parts:
            data = b"\n".join(parts)
            message = json.loads(data)
            if (isinstance(message, dict) and message.get("id") == request_id
                    and ("result" in message or "error" in message)):
                return data
            parts.clear()
    raise ValueError("The calendar server did not return a complete response.")


_host_lock = Lock()
_host_http = None


class CalendarHTTPError(RuntimeError):
    def __init__(self, status: int, detail: str = "") -> None:
        self.status = status
        message = {
            401: "Sign in to the calendar again.",
            403: "Check access permissions for this calendar.",
            412: "The event changed in the calendar. Refresh it before trying again.",
        }.get(status, f"The calendar server rejected the request (HTTP {status}).")
        super().__init__(detail or message)


def run_wasm(module: bytes, command: Record, http=None) -> Record:
    import extism

    global _host_http
    with _host_lock:
        if _host_http is None:
            @extism.host_fn(signature=([extism.ValType.I64], [extism.ValType.I64]))
            def calendar_http(plugin, params, results, *_):
                request = plugin.host_context()
                try:
                    raw = plugin.memory(plugin.memory_at_offset(params[0]))
                    if request is None or raw is None or len(raw) > 384 * 1024:
                        raise ValueError("Network access is unavailable for this operation.")
                    value = request(json.loads(bytes(raw)))
                except Exception as error:
                    value = {"error": type(error).__name__}
                    if request is not None:
                        request.failure = error
                plugin.return_bytes(results[0], json.dumps(value).encode())

            _host_http = calendar_http
    manifest = {
        "wasm": [{"data": base64.b64encode(module).decode()}],
        "allowed_hosts": [],
        "allowed_paths": {},
        "timeout_ms": 25_000,
        "memory": {"max_pages": 1024, "max_var_bytes": 0},
    }
    try:
        with extism.Plugin(manifest, wasi=True, functions=[_host_http]) as instance:
            raw = instance.call("dispatch", json.dumps(command), host_context=http)
            if len(raw) > MAX_RESPONSE:
                raise ValueError("The calendar plugin returned too much data.")
            result = json.loads(raw)
    except Exception as exc:
        if http is not None and http.failure is not None:
            raise http.failure from exc
        if http is not None and http.status >= 300:
            raise CalendarHTTPError(http.status) from exc
        raise RuntimeError("The calendar plugin could not complete the command.") from exc
    if http is not None and http.failure is not None:
        raise http.failure
    if isinstance(result, dict) and "error" in result:
        error = result["error"]
        if error == "caldav_credentials":
            raise CalendarHTTPError(
                401, "CalDAV rejected the portal login or calendar app password."
            )
        if error == "caldav_forbidden":
            raise CalendarHTTPError(
                403, "This account is not allowed to access CalDAV on the portal."
            )
        if error == "caldav_endpoint":
            raise ValueError(
                "CalDAV discovery failed. Enter the full CalDAV address from the portal."
            )
        if http is not None and http.status >= 300:
            raise CalendarHTTPError(http.status)
        if error == "bitrix_calendar_permission":
            raise CalendarHTTPError(403)
        if isinstance(error, str) and (message := {
            "yandex_calendar_service": "Studio could not start a session with Yandex Calendar.",
            "yandex_calendar_tools": "Yandex Calendar did not offer the required calendar tool.",
            "yandex_calendar_format": "Yandex Calendar returned an unsupported response format.",
            "yandex_calendar_identity": "Studio could not identify the signed-in Yandex account.",
            "bitrix_calendar_response": "Bitrix24 did not return readable calendar data.",
            "invalid_ical_feed": "The export link did not return an iCal calendar.",
            "calendar_mcp_tools": "This portal did not provide the calendar tools. Try CalDAV.",
            "calendar_mcp_identity": "The calendar service did not identify the signed-in account.",
        }.get(error)):
            raise RuntimeError(message)
    if not isinstance(result, dict) or "error" in result:
        raise RuntimeError("The calendar plugin rejected the command.")
    return result


class PluginRequest:
    def __init__(
        self, origin: str, credential: str, write: bool, google: bool, *,
        yandex_mcp: bool = False, bitrix_base: str = "",
        mcp_endpoint: str = "", read_tools: tuple[str, ...] = (), ical_feed: str = "",
    ) -> None:
        self.origin, self.credential, self.write, self.google = origin, credential, write, google
        self.yandex_mcp = yandex_mcp
        self.bitrix_base = bitrix_base
        self.ical_feed = ical_feed
        self.mcp_endpoint = YANDEX_MCP if yandex_mcp else mcp_endpoint
        self.read_tools = YANDEX_READ_TOOLS if yandex_mcp else frozenset(read_tools)
        self.failure: Exception | None = None
        self.status = 0
        self.deadline = time.monotonic() + 21
        self.requests = 0

    def __call__(self, request: Record) -> Record:
        if self.requests >= 24 or time.monotonic() >= self.deadline:
            raise TimeoutError("The calendar synchronization exceeded its request limit.")
        self.requests += 1
        url = request["url"]
        method = request.get("method", "GET")
        body = request.get("body")
        if self.ical_feed:
            if url != self.origin or method != "GET" or body is not None:
                raise ValueError("This connection permits reading only the supplied iCal link.")
            response = network_request("GET", self.ical_feed, {"Accept": "text/calendar"}, None)
            self.status = response["status"]
            return {"status": self.status, "body": response["body"]}
        if self.bitrix_base:
            endpoint = url.removeprefix(self.origin + "/rest/")
            if (url != self.origin + "/rest/" + endpoint or endpoint not in BITRIX_READ_METHODS
                    or method != "POST" or not isinstance(body, str)):
                raise ValueError("This connection permits reading Bitrix24 calendars only.")
            url = self.bitrix_base + endpoint
        elif self.mcp_endpoint:
            if url == self.mcp_endpoint and method == "POST" and isinstance(body, str):
                message = json.loads(body)
                rpc_method = message.get("method")
                if rpc_method == "tools/call":
                    if message.get("params", {}).get("name") not in self.read_tools:
                        raise ValueError("This connection supports reading calendars only.")
                elif rpc_method not in {"initialize", "notifications/initialized", "tools/list"}:
                    raise ValueError("Unsupported calendar request.")
            elif not (self.yandex_mcp and url == YANDEX_ID and method == "GET" and body is None):
                raise ValueError("The calendar plugin requested an unapproved server.")
        elif origin_of(url) != self.origin:
            raise ValueError("The calendar plugin requested an unapproved server.")
        elif method not in {"GET", "PROPFIND", "REPORT"} and (
            not self.write or method not in {"POST", "PUT", "PATCH", "DELETE"}
        ):
            raise ValueError("This calendar operation has no write permission.")
        if self.google:
            path = unquote(urlsplit(url).path)
            if not path.startswith("/calendar/v3/") or any(
                part in {".", ".."} for part in path.split("/")
            ) or "\\" in path:
                raise ValueError("This connection permits Google Calendar requests only.")
            if method != "GET" and not (
                (method == "POST" and re.fullmatch(r"/calendar/v3/calendars/[^/]+/events", path))
                or (method in {"PUT", "PATCH", "DELETE"}
                    and re.fullmatch(r"/calendar/v3/calendars/[^/]+/events/[^/]+", path))
            ):
                raise ValueError("This connection permits writing calendar events only.")
        headers = {
            key: value for key, value in request.get("headers", {}).items()
            if key.lower() in {
                "accept", "content-type", "depth", "if-match", "if-none-match",
                "mcp-protocol-version", "mcp-session-id",
            }
        }
        if self.credential:
            headers["Authorization"] = self.credential
        encoded = body.encode() if body is not None else None
        response = network_request(method, url, headers, encoded)
        self.status = response["status"]
        return response


class CalendarPlugins:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._packages: dict[str, tuple[CalendarPluginManifest, bytes, str]] = {}
        self._lock = Lock()
        self._load()

    @staticmethod
    def read(content: bytes) -> tuple[CalendarPluginManifest, bytes, str]:
        return CalendarPlugins.validate(read_archive(content, allow_legacy=True))

    @staticmethod
    def validate(package: PluginPackage) -> tuple[CalendarPluginManifest, bytes, str]:
        module = package.module
        if package.type != "calendar" or module is None:
            raise ValueError("Choose a calendar plugin.")
        manifest = CalendarPluginManifest.model_validate(package.manifest)
        if manifest.api != 1 or not module.startswith(b"\0asm"):
            raise ValueError("This calendar plugin requires a different API version.")
        if origin_of(manifest.origin) != manifest.origin:
            raise ValueError("The plugin manifest must declare one HTTPS origin.")
        if manifest.oauth_url and manifest.auth != "token":
            raise ValueError("Browser sign-in requires token authentication.")
        if manifest.oauth_url:
            origin_of(manifest.oauth_url)
        if manifest.oauth_api and (
            manifest.id != YANDEX_PLUGIN or manifest.auth != "token"
            or manifest.token_scheme != "OAuth" or not manifest.oauth_url
        ):
            raise ValueError("The plugin does not match the Yandex Calendar integration.")
        if (manifest.id == GOOGLE_PLUGIN or manifest.auth == "google") and (
            manifest.id != GOOGLE_PLUGIN or manifest.auth != "google"
            or manifest.origin != "https://www.googleapis.com"
        ):
            raise ValueError("This package does not match the Google Calendar integration.")
        if (manifest.id == BITRIX_PLUGIN or manifest.auth == "webhook") and (
            manifest.id != BITRIX_PLUGIN or manifest.auth != "webhook" or manifest.write
        ):
            raise ValueError("This package does not match the Bitrix24 Calendar integration.")
        if any(
            manifest.auth != "google" or not re.fullmatch(
                r"https://www\.googleapis\.com/auth/calendar(?:\.[a-z]+)*", scope
            ) for scope in (*manifest.read_scopes, *manifest.write_scopes)
        ):
            raise ValueError("The plugin requested a non-calendar OAuth scope.")
        if any(not scope.endswith(".readonly") for scope in manifest.read_scopes):
            raise ValueError("A read-only calendar connection must request read-only OAuth scopes.")
        if len({method.id for method in manifest.connections}) != len(manifest.connections):
            raise ValueError("A calendar plugin must declare unique sign-in methods.")
        for method in manifest.connections:
            if method.scopes and (method.kind != "browser" or any(
                not re.fullmatch(r"[\x21\x23-\x5B\x5D-\x7E]{1,160}", scope)
                for scope in method.scopes
            )):
                raise ValueError("Only browser sign-in can declare OAuth scopes.")
            if method.kind in {"token", "browser"}:
                if (not method.endpoint or not method.read_tools
                        or urlsplit(method.endpoint).query
                        or any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", tool)
                               for tool in method.read_tools)):
                    raise ValueError("Declare an HTTPS MCP endpoint and permitted calendar tools.")
                origin_of(method.endpoint)
            elif method.endpoint or method.read_tools or (
                method.kind == "webhook" and manifest.auth != "webhook"
            ):
                raise ValueError("The sign-in method has invalid connection settings.")
        return manifest, module, package.digest

    def _load(self) -> None:
        for extension in (".studioplugin", EXTENSION):
            for path in sorted(self.directory.glob("*" + extension)):
                try:
                    with path.open("rb") as source:
                        archive = read_archive(source.read(MAX_PACKAGE + 1),
                                               allow_legacy=extension != EXTENSION)
                    package = self.validate(archive)
                    if path.stem == package[0].id:
                        self._packages[path.stem] = package
                except (ValueError, OSError):
                    continue

    def installed(self) -> list[Record]:
        with self._lock:
            return [package[0].model_dump() for package in self._packages.values()]

    def get(self, id: str) -> CalendarPluginManifest | None:
        package = self._packages.get(id)
        return package[0] if package else None

    def previous(self, id: str) -> CalendarPluginManifest | None:
        active = self.get(id)
        receipt = self.directory / (id + ".removed.json")
        if active is None and receipt.is_file():
            return CalendarPluginManifest.model_validate_json(receipt.read_bytes())
        return active

    def preview(self, path: str) -> Record:
        with Path(path).open("rb") as source:
            manifest, _, digest = self.read(source.read(MAX_PACKAGE + 1))
        return {**manifest.model_dump(), "digest": digest}

    def install(
        self, path: str, digest: str, *, approve: bool = False,
        can_reconnect: Callable[[str], bool] | None = None, expected: Record | None = None,
    ) -> Record:
        with Path(path).open("rb") as source:
            content = source.read(MAX_PACKAGE + 1)
        archive = read_archive(content, allow_legacy=Path(path).suffix.lower() == ".studioplugin")
        package = self.validate(archive)
        manifest, module, actual = package
        if digest != actual:
            raise ValueError("The plugin file changed. Choose it again.")
        with self._lock:
            review = calendar_update(self.previous(manifest.id), manifest)
            if expected is not None and review != expected:
                raise ValueError("The installed plugin changed. Review the update again.")
            if review["reconnect"] and not (can_reconnect and can_reconnect(manifest.id)):
                raise ValueError(
                    "The account server or sign-in changed. Remove the plugin’s calendar accounts "
                    "in My calendars before updating, then connect them again."
                )
            if review["additions"] and not approve:
                raise ValueError("Review and confirm the plugin’s new access before updating.")
            if run_wasm(module, {"action": "describe"}) != {"api": 1}:
                raise ValueError("The plugin did not confirm Calendar API v1.")
            self.directory.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(dir=self.directory, delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    handle.write(pack_plugin("calendar", archive.manifest, module)
                                 if archive.legacy else content)
                    handle.close()
                    temporary.replace(self.directory / (manifest.id + EXTENSION))
                finally:
                    temporary.unlink(missing_ok=True)
            self._packages[manifest.id] = package
        return manifest.model_dump()

    def remove(self, id: str) -> None:
        with self._lock:
            package = self._packages.get(id)
            if package is None:
                return
            # Existing connections keep their credentials. Pin the old server and auth on reinstall.
            receipt = self.directory / (id + ".removed.json")
            receipt.write_text(package[0].model_dump_json(), encoding="utf-8")
            for extension in (".studioplugin", EXTENSION):
                (self.directory / (id + extension)).unlink(missing_ok=True)
            del self._packages[id]

    def call(self, id: str, action: str, values: Record, credential: str = "", *,
             connection: str = "", portal: str = "",
             expected: CalendarPluginManifest | None = None) -> Record:
        package = self._packages.get(id)
        if package is None:
            raise ValueError("Install the calendar plugin for this connection.")
        manifest, module, _ = package
        if expected is not None and manifest is not expected:
            raise ValueError("The calendar plugin changed during the request. Try again.")
        write = action in {"create", "update", "delete"}
        yandex_mcp = manifest.oauth_api == "yandex-calendar-mcp" and credential.startswith("OAuth ")
        if write and (not manifest.write or yandex_mcp or connection):
            raise ValueError("This plugin only supports reading calendars.")
        origin, owner, bitrix_base = manifest.origin, None, ""
        selected = manifest.connection(connection) if connection else None
        mcp_endpoint = selected.endpoint if selected else None
        ical_feed = ""
        if mcp_endpoint:
            origin = origin_of(mcp_endpoint)
        elif selected and selected.kind == "basic":
            origin = origin_of(portal)
        elif selected and selected.kind == "ical":
            ical_feed = ical_address(credential)
            origin, credential = origin_of(ical_feed), ""
        elif manifest.auth == "webhook":
            origin, owner, bitrix_base = bitrix_webhook(credential)
            credential = ""
        http = PluginRequest(
            origin, credential, write, manifest.auth == "google",
            yandex_mcp=yandex_mcp, bitrix_base=bitrix_base,
            mcp_endpoint=mcp_endpoint or "", read_tools=selected.read_tools if selected else (),
            ical_feed=ical_feed,
        )
        return run_wasm(module, {
            **values, "action": action, "origin": origin, "webhook_user": owner,
            "connection": connection, "connection_kind": selected.kind if selected else None,
            "dav_url": (
                portal if selected and selected.kind == "basic" and portal != origin else None
            ),
            "mcp_url": YANDEX_MCP if yandex_mcp else mcp_endpoint,
        }, http)
