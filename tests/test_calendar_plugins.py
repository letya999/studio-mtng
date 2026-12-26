import json
import time
from base64 import b64decode, urlsafe_b64encode
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from local_whisper_studio.desktop import calendar_oauth, calendar_plugins, calendar_sync, google
from local_whisper_studio.desktop.calendar_plugins import (
    BITRIX_PLUGIN,
    YANDEX_ID,
    YANDEX_MCP,
    YANDEX_PLUGIN,
    CalendarHTTPError,
    CalendarPlugins,
    PluginRequest,
    bitrix_webhook,
    rpc_response,
    xml_tree,
)
from local_whisper_studio.desktop.plugin_package import pack_plugin, read_plugin
from local_whisper_studio.desktop.service import Studio

PACKAGES = Path(__file__).resolve().parents[1] / "apps/desktop/release/plugins"
START, END = "2026-06-01T00:00:00Z", "2026-07-01T00:00:00Z"
EVENT_START, EVENT_END = "2026-06-15T12:00:00Z", "2026-06-15T13:00:00Z"
DAV_CALENDAR = "/calendars/qa@example.test/default/"
# Minimal Extism guest. It returns {"api":1} for describe and {"items":[]} for calendars.
EXTERNAL_GUEST = b64decode(
    "AGFzbQEAAAABGQVgAX4BfmACfn8AYAJ+fgBgAX4Bf2AAAX8CcQQPZXh0aXNtOmhvc3QvZW52BWFsbG9jAAAP"
    "ZXh0aXNtOmhvc3QvZW52CHN0b3JlX3U4AAEPZXh0aXNtOmhvc3QvZW52Cm91dHB1dF9zZXQAAg9leHRpc206"
    "aG9zdC9lbnYNaW5wdXRfbG9hZF91OAADAwIBBAUDAQABBwwBCGRpc3BhdGNoAAQKUQFPAgF+A39CDBADQeQARgRA"
    "QQkhAgVBCSEDQQwhAgsgAq0QACEAA0AgACABrXwgAyABai0AABABIAFBAWohASABIAJJDQALIAAgAq0QAkEACwsb"
    "AQBBAAsVeyJhcGkiOjF9eyJpdGVtcyI6W119"
)


def install(plugins, path, **approval):
    return plugins.install(str(path), plugins.preview(str(path))["digest"], **approval)


def write_package(path, id, **overrides):
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps({
            "api": 1, "id": id, "name": "Calendar", "version": "1.0.0",
            "origin": "https://example.test", "auth": "none",
        } | overrides))
        archive.writestr("connector.wasm", EXTERNAL_GUEST)


def test_stplug_dispatch_and_digest_validation(tmp_path):
    studio = Studio(tmp_path / "profile", lambda *_: None)
    harness = tmp_path / "any-name.stplug"
    manifest = {"id": "fixture-cli", "name": "Fixture", "version": "1.0.0",
                "api": 1, "kind": "cli"}
    harness.write_bytes(pack_plugin("harness", manifest))
    inspected = studio.dispatch("inspectStudioPlugin", {"path": str(harness)})
    assert inspected["type"] == "harness"
    assert inspected["manifest"] == manifest
    harness.write_bytes(pack_plugin("harness", {**manifest, "version": "2.0.0"}))
    with pytest.raises(ValueError, match="file changed"):
        studio.dispatch("inspectStudioPlugin", {
            "path": str(harness), "digest": inspected["digest"],
        })
    legacy = tmp_path / "old.studioharness"
    legacy.write_text(json.dumps(manifest), encoding="utf-8")
    assert read_plugin(str(legacy)).manifest == manifest

    old_calendar = tmp_path / "calendar.studioplugin"
    write_package(old_calendar, "example.calendar")
    calendar = tmp_path / "not-named-for-a-calendar.stplug"
    old = read_plugin(str(old_calendar))
    calendar.write_bytes(pack_plugin("calendar", old.manifest, old.module))
    inspected = studio.dispatch("inspectStudioPlugin", {"path": str(calendar)})
    assert inspected["type"] == "calendar" and inspected["manifest"]["id"] == "example.calendar"
    assert json.loads(inspected["source"])["type"] == "calendar"
    assert b64decode(inspected["wasm"]) == EXTERNAL_GUEST
    assert inspected["access"]["network"] == [{"url": "https://example.test", "kind": "calendar"}]
    studio.dispatch("calendarPluginInstall", {"path": str(calendar), "digest": inspected["digest"]})
    reloaded = CalendarPlugins(studio.calendars.plugins.directory)
    assert reloaded.call("example.calendar", "calendars", {}) == {"items": []}


def test_rejects_archive_with_a_connector_for_the_wrong_type(tmp_path):
    path = tmp_path / "wrong-type.stplug"
    path.write_bytes(pack_plugin("harness", {"id": "fixture"}, EXTERNAL_GUEST))
    with pytest.raises(ValueError, match="do not match its plugin type"):
        read_plugin(str(path))


def test_preview_rejects_ambiguous_manifest_fields(tmp_path):
    path = tmp_path / "duplicate.stplug"
    with ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", '{"format":1,"type":"calendar","type":"harness"}')
    with pytest.raises(ValueError, match="duplicate fields"):
        read_plugin(str(path))


def test_preview_and_install_require_approval_for_calendar_write_upgrade(tmp_path, monkeypatch):
    studio = Studio(tmp_path / "profile", lambda *_: None)
    monkeypatch.setattr(studio.calendars, "sync", lambda: None)
    path = tmp_path / "calendar.studioplugin"
    write_package(path, "example.calendar", auth="token")
    install(studio.calendars.plugins, path)
    original = studio.calendars.plugins.get("example.calendar")
    write_package(path, "example.calendar", auth="token", write=True, version="2.0.0")
    inspected = studio.meetings.inspect_plugin(str(path))
    assert inspected["update"] == {
        "previous": "1.0.0", "additions": [{"kind": "write", "value": ""}],
        "reconnect": False, "blocked": False,
    }
    with pytest.raises(ValueError, match="confirm the plugin’s new access"):
        studio.calendars.install_calendar_plugin(str(path), inspected["digest"])
    assert studio.calendars.plugins.get(original.id) is original
    studio.calendars.install_calendar_plugin(str(path), inspected["digest"], approve=True)
    assert studio.calendars.plugins.get(original.id).write is True


def test_changed_calendar_server_requires_accounts_to_be_detached(tmp_path, monkeypatch):
    studio = Studio(tmp_path / "profile", lambda *_: None)
    sync = studio.calendars
    monkeypatch.setattr(sync, "sync", lambda: None)
    removed = []
    monkeypatch.setattr(calendar_sync, "remove_secret", removed.append)
    path = tmp_path / "calendar.studioplugin"
    write_package(path, "example.calendar", auth="token")
    install(sync.plugins, path)
    account = {"id": "account", "email": "account@example.test",
               "calendar_plugin": "example.calendar"}
    studio.store.put("accounts", account)
    write_package(path, "example.calendar", auth="token", origin="https://replacement.test")
    inspected = studio.meetings.inspect_plugin(str(path))
    assert inspected["update"]["blocked"] is True
    with pytest.raises(ValueError, match="Remove the plugin’s calendar accounts"):
        sync.install_calendar_plugin(str(path), inspected["digest"], approve=True)
    sync.remove_connection(account["id"])
    assert removed == ["calendar:account"]
    assert studio.meetings.inspect_plugin(str(path))["update"]["blocked"] is False
    previous = sync.plugins.get("example.calendar")
    sync.install_calendar_plugin(str(path), inspected["digest"], approve=True)
    monkeypatch.setattr(
        calendar_plugins, "run_wasm", lambda *_: pytest.fail("ran replacement module"),
    )
    with pytest.raises(ValueError, match="plugin changed during the request"):
        sync.plugins.call("example.calendar", "calendars", {}, "Bearer example", expected=previous)
    assert sync.plugins.get("example.calendar").origin == "https://replacement.test"
    assert (account["id"], "") in studio.store.removed_calendars()


def test_remove_plugin_and_keep_connection_origin_pinned_across_restarts(tmp_path):
    path = tmp_path / "connector.studioplugin"
    directory = tmp_path / "installed"
    plugins = CalendarPlugins(directory)
    write_package(path, "test.calendar", auth="token")
    install(plugins, path)
    plugins.remove("test.calendar")
    assert not plugins.installed()
    assert not list(directory.glob("*.studioplugin"))
    assert not list(directory.glob("*.stplug"))
    restarted = CalendarPlugins(directory)
    assert not restarted.installed()
    write_package(path, "test.calendar", auth="token", origin="https://different.test")
    with pytest.raises(ValueError, match="account server"):
        install(restarted, path)
    write_package(path, "test.calendar", auth="token", version="1.0.1")
    assert install(restarted, path)["version"] == "1.0.1"


@pytest.mark.parametrize("path", [
    "https://example.test/rest/42/token?other=1",
    "https://example.test/rest/42/token#",
    "https://elsewhere@example.test/rest/42/token",
    "https://example.test/rest/42/token/calendar.event.get",
    "https://example.test/rest/42/%2E%2E",
])
def test_only_accept_incoming_webhook_urls(path):
    with pytest.raises(ValueError, match="incoming Bitrix24 webhook"):
        bitrix_webhook(path)


def test_bitrix_webhook_is_used_only_for_reading_its_calendar(monkeypatch):
    def send(method, url, headers, body):
        assert (method, url, headers, body) == (
            "POST", "https://portal.example.test/rest/42/fixture/calendar.event.get", {}, b"{}"
        )
        return {"status": 200, "body": '{"result":[]}'}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    origin, _, base = bitrix_webhook("https://portal.example.test/rest/42/fixture/")
    request = PluginRequest(origin, "", False, False, bitrix_base=base)
    assert request({"url": origin + "/rest/calendar.event.get", "method": "POST", "body": "{}"})[
        "status"
    ] == 200
    for url in (
        "https://different.test/rest/calendar.event.get",
        origin + "/rest/calendar.event.add",
        origin + "/rest/calendar.event.get?anything=1",
    ):
        with pytest.raises(ValueError, match="reading Bitrix24 calendars only"):
            request({"url": url, "method": "POST", "body": "{}"})


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="Build the Bitrix24 plugin to run the WASM integration test.")
def test_bitrix_sync_and_plugin_reinstall_keep_recording_links(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    path = PACKAGES / "bitrix24-calendar.stplug"
    saved = {}
    requests = []
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    monkeypatch.setattr(client, "sync", lambda: None)
    install(client.plugins, path)
    webhook = "https://office.example.test/rest/42/fixture/"

    def send(method, url, headers, body):
        assert method == "POST" and url.startswith(webhook) and "Authorization" not in headers
        params = json.loads(body)
        requests.append((url.removeprefix(webhook), params))
        if url.endswith("calendar.section.get"):
            company = params["type"] == "company_calendar"
            assert params["ownerId"] == (0 if company else 42)
            result = [{"ID": 12 if company else 21, "NAME": "Company" if company else "Personal"}]
        elif params["section"] == [12]:
            assert params["type"] == "company_calendar" and params["ownerId"] == 0
            result = [{"ID": "2", "NAME": "All day", "SECTION_ID": "12", "DT_SKIP_TIME": "Y",
                       "DATE_FROM": "15.06.2026", "DATE_TO": "16.06.2026"}]
        else:
            assert (params["section"], params["type"], params["ownerId"]) == ([21], "user", 42)
            assert (params["from"], params["to"]) == ("2026-05-31", "2026-07-02")
            result = [{
                "ID": "8", "SECTION_ID": "21", "NAME": "Planning",
                "DATE_FROM": f"06/{day}/2026 02:00:00 pm", "DATE_TO": f"06/{day}/2026 03:00:00 pm",
                "TZ_FROM": "Europe/Berlin", "TZ_TO": "Europe/Berlin", "RRULE": {"FREQ": "WEEKLY"},
                "LOCATION": "https://meet.google.com/abc-defg-hij",
            } for day in (15, 22)]
        return {"status": 200, "body": json.dumps({"result": result})}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    studio.dispatch("calendarPluginConnect", {"plugin": BITRIX_PLUGIN, "token": webhook})
    account, = studio.snapshot()["calendar_accounts"]
    assert account["name"] == "office.example.test · 42"
    assert saved == {f"calendar:{account['id']}": webhook}
    client._sync_account(account["id"], START, END)
    snapshot = studio.snapshot()
    assert {calendar["id"] for calendar in snapshot["calendars"]} == {
        "user/42/21", "company_calendar/0/12",
    }
    assert all(not calendar["writable"] for calendar in snapshot["calendars"])
    all_day, = [row for row in snapshot["events"] if row["title"] == "All day"]
    assert all_day["end"] == "2026-06-17T00:00:00+00:00"
    first, second = sorted(
        (row for row in snapshot["events"] if row["title"] == "Planning"),
        key=lambda row: row["start"],
    )
    assert first["start"] == "2026-06-15T12:00:00+00:00"
    assert first["end"] == "2026-06-15T13:00:00+00:00"
    assert first["id"] != second["id"] and first["series"] == second["series"]
    assert first["meeting_url"] == "https://meet.google.com/abc-defg-hij"
    recording = tmp_path / "fixture.webm"
    recording.touch()
    job = "b" * 32
    assert studio.store.add_job(id=job, source=str(recording), title=first["title"],
                                started=EVENT_START, ended=EVENT_END, origin="file",
                                event_key=first["id"])
    studio.dispatch("calendarPluginRemove", {"plugin": BITRIX_PLUGIN})
    requests.clear()
    client._sync_account(account["id"], START, END)
    assert not requests and not studio.snapshot()["calendar_plugins"]
    assert not studio.snapshot()["calendar_accounts"][0]["calendar_plugin_available"]
    removed_event, = [row for row in studio.snapshot()["events"] if row["id"] == first["id"]]
    assert removed_event["video_path"] == str(recording)
    studio.dispatch("calendarPluginInstall", {
        "path": str(path), "digest": client.plugins.preview(str(path))["digest"],
    })
    client._sync_account(account["id"], START, END)
    assert requests and studio.snapshot()["calendar_accounts"][0]["calendar_plugin_available"]
    restored_event, = [row for row in studio.snapshot()["events"] if row["id"] == first["id"]]
    assert restored_event["video_path"] == str(recording)
    assert studio.store.job(job)["event_key"] == first["id"]


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="Build the Bitrix24 WASM package.")
def test_bitrix_browser_connection_registers_and_syncs(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    saved = {}
    install(client.plugins, PACKAGES / "bitrix24-calendar.stplug")
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    domain = "https://mcp.bitrix24.tech"
    callback = ""

    def authorize(method, url, headers, body):
        nonlocal callback
        path = url.removeprefix(domain)
        if path == "/.well-known/oauth-protected-resource":
            payload = {"resource": domain, "authorization_servers": [domain]}
        elif path == "/.well-known/oauth-authorization-server":
            payload = {
                "issuer": domain, "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["client_secret_post"],
                "authorization_endpoint": domain + "/oauth/authorize/",
                "registration_endpoint": domain + "/oauth/register/",
                "token_endpoint": domain + "/oauth/token/",
            }
        elif path == "/oauth/register/":
            assert method == "POST"
            callback, = json.loads(body)["redirect_uris"]
            assert urlsplit(callback).hostname == "127.0.0.1"
            payload = {"client_id": "studio-test", "client_secret": "dynamic-fixture"}
        else:
            assert path == "/oauth/token/" and method == "POST"
            request = parse_qs(body.decode())
            assert request["client_secret"] == ["dynamic-fixture"]
            if request["grant_type"] == ["authorization_code"]:
                assert request["code"] == ["granted"] and request["redirect_uri"] == [callback]
                proof = urlsafe_b64encode(sha256(request["code_verifier"][0].encode()).digest())
                assert proof.rstrip(b"=").decode() == query["code_challenge"][0]
            else:
                assert request["refresh_token"] == ["fixture-refresh"]
            payload = {"access_token": "fixture-access", "expires_in": 3600,
                       "refresh_token": "fixture-refresh"}
        return {"status": 200, "body": json.dumps(payload)}

    def mcp(method, url, headers, body):
        assert (method, url, headers["Authorization"]) == (
            "POST", domain + "/mcp/", "Bearer fixture-access",
        )
        rpc = json.loads(body)
        if rpc["method"] == "initialize":
            response = {"protocolVersion": "2025-03-26"}
        elif rpc["method"] == "notifications/initialized":
            return {"status": 202, "body": ""}
        elif rpc["method"] == "tools/list":
            response = {"tools": [
                {"name": "profile", "inputSchema": {}},
                {"name": "list_calendars", "inputSchema": {}},
                {"name": "get_calendar_events", "inputSchema": {"properties": {
                    "calendar_id": {"type": "integer"}, "start": {}, "end": {},
                }}},
            ]}
        else:
            name = rpc["params"]["name"]
            if name == "profile":
                data = {"domain": "office.bitrix24.test", "id": 42, "email": "test@example.test"}
            elif name == "list_calendars":
                data = {"calendars": [{"ID": 21, "NAME": "Schedule"}]}
            else:
                assert name == "get_calendar_events"
                assert rpc["params"]["arguments"] == {"calendar_id": 21, "start": START, "end": END}
                data = {"events": [{"ID": 7, "NAME": "Browser-connected meeting",
                                    "DATE_FROM": EVENT_START, "DATE_TO": EVENT_END}]}
            response = {"structuredContent": data}
        return {"status": 200, "body": json.dumps({"id": rpc["id"], "result": response})}

    monkeypatch.setattr(calendar_oauth, "network_request", authorize)
    monkeypatch.setattr(calendar_plugins, "network_request", mcp)
    attempt = studio.dispatch("calendarPluginAuthorize", {"plugin": BITRIX_PLUGIN,
                                                           "connection": "browser"})
    query = parse_qs(urlsplit(attempt["url"]).query)
    assert query["code_challenge_method"] == ["S256"] and "client_secret" not in query
    assert not saved and not studio.store.records("accounts")
    with urlopen(callback + "?" + urlencode({"code": "granted", "state": query["state"][0]}),
                 timeout=4) as reply:
        assert reply.status == 200
    for _ in range(100):
        status = studio.dispatch("calendarPluginAuthStatus", {"id": attempt["id"]})
        if status["status"] != "waiting":
            break
        time.sleep(0.05)
    assert status["status"] == "connected", status
    account, = studio.store.records("accounts")
    assert account["calendar_connection"] == "browser" and "fixture-access" not in str(account)
    key = f"calendar:{account['id']}"
    saved[key] = json.dumps({**json.loads(saved[key]), "expires": 0})
    client._sync_account(account["id"], START, END)
    assert json.loads(saved[key])["expires"] > time.time()
    event, = studio.meetings.calendar_events()
    assert event["title"] == "Browser-connected meeting"
    client.connect_calendar_plugin(BITRIX_PLUGIN, connection="mcp-token", token="fixture-access")
    stored, = studio.store.records("accounts")
    assert stored["id"] == account["id"] and stored["calendar_connection"] == "mcp-token"
    event_after_switch, = studio.meetings.calendar_events()
    assert event_after_switch["id"] == event["id"]


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="Build the Bitrix24 WASM package.")
def test_bitrix_caldav_uses_the_user_portal(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    install(client.plugins, PACKAGES / "bitrix24-calendar.stplug")
    saved = {}
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    portal = "https://office.bitrix24.test"

    def send(method, url, headers, body):
        assert url.startswith(portal + "/") and headers["Authorization"].startswith("Basic ")
        assert b64decode(headers["Authorization"][6:]).decode() == "account:fixture-password"
        path = url.removeprefix(portal)
        if path == "/.well-known/caldav":
            return {"status": 301, "body": "", "location": "/bitrix/groupdav.php/"}
        if path == "/bitrix/groupdav.php/":
            return dav(path, "<d:current-user-principal><d:href>/principal/42/</d:href>"
                       "</d:current-user-principal>")
        if path == "/principal/42/":
            return dav(path, '<c:calendar-home-set xmlns:c="urn:ietf:params:xml:ns:caldav">'
                       "<d:href>/home/</d:href></c:calendar-home-set>")
        if path == "/home/":
            return dav("/home/work/", '<d:displayname>Work</d:displayname><d:resourcetype>'
                       '<c:calendar xmlns:c="urn:ietf:params:xml:ns:caldav"/></d:resourcetype>')
        assert method == "REPORT" and path == "/home/work/"
        return dav("/home/work/7.ics", '<c:calendar-data xmlns:c="urn:ietf:params:xml:ns:caldav">'
                   "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:7\n"
                   "SUMMARY:CalDAV meeting\nDTSTART:20260615T120000Z\nDTEND:20260615T130000Z\n"
                   "END:VEVENT\nEND:VCALENDAR</c:calendar-data>")

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    client.connect_calendar_plugin(BITRIX_PLUGIN, login="account", password="fixture-password",
                                   portal="office.bitrix24.test", connection="caldav")
    account, = studio.store.records("accounts")
    assert account["calendar_portal"] == portal and "fixture-password" not in str(account)
    client._sync_account(account["id"], START, END)
    event, = studio.meetings.calendar_events()
    assert event["title"] == "CalDAV meeting"


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="build calendar plugin packages first")
def test_bitrix_caldav_reports_auth_failure_and_accepts_direct_calendar(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    install(client.plugins, PACKAGES / "bitrix24-calendar.stplug")
    saved = {}
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    root = "https://office.bitrix24.test"
    direct = root + "/bitrix/groupdav.php/calendar/42/"
    requests = []

    def send(method, url, headers, body):
        requests.append(url)
        assert method == "PROPFIND" and headers["Authorization"].startswith("Basic ")
        if url == root + "/bitrix/groupdav.php/":
            return {"status": 401, "body": ""}
        if url == direct:
            return dav("/bitrix/groupdav.php/calendar/42/",
                       "<d:displayname>Work</d:displayname>"
                       "<d:resourcetype><c:calendar/></d:resourcetype>")
        return {"status": 404, "body": ""}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    fields = {"login": "account", "password": "fixture-password", "connection": "caldav"}
    with pytest.raises(calendar_plugins.CalendarHTTPError, match="CalDAV rejected"):
        client.connect_calendar_plugin(BITRIX_PLUGIN, portal=root, **fields)
    assert not saved and studio.store.records("accounts") == []
    requests.clear()
    client.connect_calendar_plugin(BITRIX_PLUGIN, portal=direct, **fields)
    assert requests == [direct]
    account, = studio.store.records("accounts")
    assert account["calendar_portal"] == direct


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="build calendar plugin packages first")
def test_bitrix_can_reconnect_with_an_unlisted_exchange_calendar(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    install(client.plugins, PACKAGES / "bitrix24-calendar.stplug")
    saved = {}
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    origin = "https://office.bitrix24.test"
    home = "/bitrix/groupdav.php/s1/account/calendar/"
    personal, exchange = home + "50/", home + "48/"
    calendar_properties = "<d:resourcetype><c:calendar/></d:resourcetype>"

    def send(method, url, headers, body):
        assert headers["Authorization"].startswith("Basic ")
        assert url.startswith(origin + "/")
        path = url.removeprefix(origin)
        if method == "PROPFIND" and path == "/bitrix/groupdav.php/":
            return dav(path, f"<c:calendar-home-set><d:href>{home}</d:href></c:calendar-home-set>")
        if method == "PROPFIND" and path in {home, exchange}:
            href, name = (personal, "Personal") if path == home else (exchange, "Exchange")
            return dav(href, calendar_properties + f"<d:displayname>{name}</d:displayname>")
        if method == "REPORT" and path == personal:
            return {"status": 207, "body": "", "xml": xml_tree(b"<d:multistatus xmlns:d='DAV:'/>")}
        assert method == "REPORT" and path == exchange
        return dav(exchange + "meeting.ics", "<c:calendar-data>"
                   "BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nUID:exchange-meeting\n"
                   "SUMMARY:Exchange meeting\nDTSTART:20260615T120000Z\nDTEND:20260615T130000Z\n"
                   "END:VEVENT\nEND:VCALENDAR</c:calendar-data>")

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    fields = {"login": "account", "password": "fixture-password", "connection": "caldav"}
    client.connect_calendar_plugin(BITRIX_PLUGIN, portal=origin, **fields)
    account, = studio.store.records("accounts")
    client._sync_account(account["id"], START, END)
    assert [item["id"] for item in studio.store.records("calendars")] == [personal]
    assert studio.meetings.calendar_events() == []

    client.connect_calendar_plugin(
        BITRIX_PLUGIN, portal=origin + exchange, expected_account=account["id"], **fields,
    )
    client._sync_account(account["id"], START, END)
    reconnected, = studio.store.records("accounts")
    assert reconnected["id"] == account["id"]
    assert {item["id"] for item in studio.store.records("calendars")} == {personal, exchange}
    meeting, = studio.meetings.calendar_events()
    assert meeting["title"] == "Exchange meeting" and meeting["calendar"] == exchange

    monkeypatch.setattr(calendar_sync, "remove_secret", lambda key: saved.pop(key, None))
    client.remove_connection(account["id"])
    assert not saved and studio.store.records("calendars") == []
    client.connect_calendar_plugin(BITRIX_PLUGIN, portal=origin, **fields)
    client._sync_account(account["id"], START, END)
    restored, = studio.store.records("accounts")
    assert restored["id"] == account["id"] and restored["calendar_portal"] == origin + exchange
    assert {item["id"] for item in studio.store.records("calendars")} == {personal, exchange}
    restored_meeting, = studio.meetings.calendar_events()
    assert restored_meeting["id"] == meeting["id"]


@pytest.mark.skipif(not (PACKAGES / "bitrix24-calendar.stplug").is_file(),
                    reason="build calendar plugin packages first")
def test_bitrix_ical_link_loads_distinct_events_and_keeps_cache_on_invalid_export(
    tmp_path, monkeypatch,
):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    install(client.plugins, PACKAGES / "bitrix24-calendar.stplug")
    saved = {}
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    url = "https://office.bitrix24.test/calendar/?action=export&sign=fixture-private-link"
    data = (
        "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:Work calendar\r\n"
        "BEGIN:VEVENT\r\nUID:work-one\r\nSUMMARY:First appointment\r\n"
        "DTSTART:20260615T120000Z\r\nDTEND:20260615T130000Z\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:work-two\r\nSUMMARY:Second appointment\r\n"
        "DTSTART:20260616T120000Z\r\nDTEND:20260616T130000Z\r\nEND:VEVENT\r\n"
        "BEGIN:VEVENT\r\nUID:work-past\r\nSUMMARY:Past appointment\r\n"
        "DTSTART:20260515T120000Z\r\nDTEND:20260515T130000Z\r\nEND:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    calls = []

    def send(method, endpoint, headers, body):
        assert (method, endpoint, headers, body) == ("GET", url, {"Accept": "text/calendar"}, None)
        calls.append(endpoint)
        return {"status": 200, "body": data}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    run = calendar_plugins.run_wasm

    def inspect_guest(module, command, http=None):
        assert "fixture-private-link" not in json.dumps(command)
        return run(module, command, http)

    monkeypatch.setattr(calendar_plugins, "run_wasm", inspect_guest)
    client.connect_calendar_plugin(BITRIX_PLUGIN, connection="ical", token=url)
    account, = studio.store.records("accounts")
    assert account["calendar_portal"] == "https://office.bitrix24.test"
    assert "fixture-private-link" not in json.dumps(account)
    assert saved == {"calendar:" + account["id"]: url}

    client._sync_account(account["id"], START, END)
    calendar, = studio.store.records("calendars")
    assert calendar["name"] == "Work calendar" and not calendar["writable"]
    assert calendar["sync_event_count"] == 2
    assert {row["title"] for row in studio.meetings.calendar_events()} == {
        "First appointment", "Second appointment",
    }
    assert len(calls) == 3

    data = "<html>Sign in</html>"
    with pytest.raises(RuntimeError, match="did not return an iCal calendar"):
        client._sync_calendar(calendar, START, END)
    assert len(studio.meetings.calendar_events()) == 2


def test_ical_link_broker_does_not_follow_redirects_or_expose_signed_url(monkeypatch):
    origin = "https://office.example.test"
    link = origin + "/calendar?sign=fixture"
    calls = []

    def send(method, url, headers, body):
        calls.append((method, url, headers, body))
        return {"status": 302, "location": "https://unapproved.example.test/?sign=fixture",
                "body": ""}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    request = PluginRequest(origin, "", False, False, ical_feed=link)
    assert request({"url": origin}) == {"status": 302, "body": ""}
    with pytest.raises(ValueError, match="supplied iCal link"):
        request({"url": origin + "/other"})
    with pytest.raises(ValueError, match="supplied iCal link"):
        request({"url": origin, "method": "POST"})
    assert calls == [("GET", link, {"Accept": "text/calendar"}, None)]


def dav(href, properties):
    return {"status": 207, "body": "", "xml": xml_tree(f"""
      <d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">
        <d:response><d:href>{href}</d:href><d:propstat><d:prop>{properties}</d:prop>
          <d:status>HTTP/1.1 200 OK</d:status></d:propstat></d:response>
      </d:multistatus>
    """.encode())}


def test_connector_has_one_origin_and_read_commands_cannot_write(monkeypatch):
    calls = []

    def send(*args):
        calls.append(args)
        return {"status": 200}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    request = PluginRequest("https://www.googleapis.com", "Bearer test", False, True)
    for url, method in [
        ("https://example.test/calendar/v3/events", "GET"),
        ("https://www.googleapis.com/drive/v3/files", "GET"),
        ("https://www.googleapis.com/calendar/v3/%2e%2e/drive", "GET"),
        ("https://www.googleapis.com/calendar/v3/events", "POST"),
    ]:
        with pytest.raises(ValueError):
            request({"url": url, "method": method})
    request({"url": "https://www.googleapis.com/calendar/v3/events", "headers": {
        "Authorization": "overwrite", "Cookie": "discard",
    }})
    assert calls == [("GET", "https://www.googleapis.com/calendar/v3/events",
                      {"Authorization": "Bearer test"}, None)]


def test_rpc_stream_keeps_only_the_matching_response_and_leaves_stream_open():
    stream = BytesIO(
        b': keepalive\n\ndata: {"jsonrpc":"2.0","method":"notifications/message"}\n\n'
        b'data: {"jsonrpc":"2.0","id":4,\ndata: "result":{"tools":[]}}\n\n'
        b': trailing heartbeat\n'
    )
    assert json.loads(rpc_response(stream, 4)) == {
        "jsonrpc": "2.0", "id": 4, "result": {"tools": []},
    }
    assert stream.read() == b': trailing heartbeat\n'


def test_yandex_oauth_cannot_use_the_caldav_origin_or_modify_events(monkeypatch):
    def send(*_args):
        pytest.fail("The rejected request reached the network.")

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    request = PluginRequest("https://caldav.yandex.ru", "OAuth fixture", False, False,
                            yandex_mcp=True)
    with pytest.raises(ValueError, match="unapproved server"):
        request({"url": "https://caldav.yandex.ru/", "method": "PROPFIND"})
    with pytest.raises(ValueError, match="supports reading calendars only"):
        request({"url": YANDEX_MCP, "method": "POST", "body": json.dumps({
            "method": "tools/call", "params": {"name": "calendar.delete_event"},
        })})



def test_calendar_xml_only_accepts_utf8_without_declarations():
    xml = '<status>доступен</status>'
    assert xml_tree(xml.encode()) == ["status", "доступен", []]
    with pytest.raises(ValueError):
        xml_tree(xml.encode("utf-16"))
    with pytest.raises(ValueError, match="Unexpected declarations"):
        xml_tree(b"<!DOCTYPE status><status>ok</status>")


@pytest.mark.parametrize("disconnection", ["calendar", "account", "plugin"])
def test_inflight_refresh_cannot_restore_events_after_disconnect(
    tmp_path, monkeypatch, disconnection,
):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    account = "connected"
    plugin = "thirdparty.calendar"
    package = tmp_path / "connector.studioplugin"
    write_package(package, plugin)
    install(client.plugins, package)
    calendar = {"id": "main", "name": "Work", "account": account, "plugin": plugin,
                "color": "#000000"}
    studio.store.put("accounts", {"id": account, "calendar_plugin": plugin})
    studio.store.sync_calendars(account, [calendar])
    monkeypatch.setattr(google, "remove_secret", lambda _: None)
    row = {"id": "meeting-1", "summary": "Planning",
           "start": {"dateTime": EVENT_START}, "end": {"dateTime": EVENT_END}}
    returned = []

    def response(account_id, action, fields):
        assert (account_id, action, fields["calendar"]) == (account, "events", "main")
        if disconnection == "account":
            studio.google.disconnect(account)
        elif disconnection == "plugin":
            studio.dispatch("calendarPluginRemove", {"plugin": plugin})
        else:
            studio.dispatch("calendarConnection", {
                "account": account, "calendar": "main", "connected": False,
            })
        returned.append(row)
        return {"items": returned}

    monkeypatch.setattr(client, "connector", response)
    client._sync_calendar(calendar, START, END)
    assert returned == [row]
    assert studio.store.records("events") == []
    assert studio.store.records("calendars") == ([] if disconnection == "account" else [calendar])


def test_failed_upgrade_and_corrupt_package_leave_existing_plugin_available(tmp_path):
    directory = tmp_path / "installed"
    plugins = CalendarPlugins(directory)
    package = tmp_path / "calendar.studioplugin"
    write_package(package, "thirdparty.calendar")
    install(plugins, package)
    write_package(package, "thirdparty.calendar", version="2.0.0", origin="https://other.test")
    with pytest.raises(ValueError, match="account server or sign-in changed"):
        install(plugins, package)

    damaged = directory / "thirdparty.damaged.studioplugin"
    write_package(damaged, "thirdparty.damaged")
    raw = bytearray(damaged.read_bytes())
    with ZipFile(damaged) as archive:
        entry = archive.getinfo("manifest.json")
        raw[entry.header_offset + 30 + len(entry.filename)] = 0xff
    damaged.write_bytes(raw)

    restarted = CalendarPlugins(directory)
    assert [item["id"] for item in restarted.installed()] == ["thirdparty.calendar"]
    assert restarted.get("thirdparty.calendar").version == "1.0.0"
    assert restarted.call("thirdparty.calendar", "calendars", {}) == {"items": []}


@pytest.mark.skipif(not (PACKAGES / "yandex-calendar.stplug").is_file(),
                    reason="Build the separate calendar plugins to run the WASM integration test.")
def test_built_plugins_sync_and_copy_between_accounts(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    saved_secrets = {}
    monkeypatch.setattr(calendar_sync, "secret", saved_secrets.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved_secrets.__setitem__)
    monkeypatch.setattr(client, "sync", lambda: None)
    monkeypatch.setattr(studio.google, "access", lambda account: f"synthetic-{account}")
    google_id = "existing-google-account"
    studio.store.put("accounts", {"id": google_id, "name": "Work", "email": "work@example.test",
                                  "full_drive": False})
    legacy_event_id = uuid5(NAMESPACE_URL, f"{google_id}/primary/meeting-1").hex
    recording = tmp_path / "recorded-planning.wav"
    recording.write_bytes(b"test audio")
    job_id = "9" * 32
    assert studio.store.add_job(
        id=job_id, source=str(recording), title="Recorded planning", started=EVENT_START,
        ended=EVENT_END, origin="file", event_key=legacy_event_id,
    )
    requests = []
    yandex_auth = []
    resources = {}
    google_resources = {}

    def send(method, url, headers, body):
        requests.append((method, url))
        uri = urlsplit(url)
        if uri.hostname == "www.googleapis.com":
            assert headers["Authorization"] == f"Bearer synthetic-{google_id}"
            if method == "POST":
                item = json.loads(body)
                assert uri.query == "sendUpdates=none" and "attendees" not in item
                google_resources[item["id"]] = item
                return {"status": 200, "body": json.dumps(item)}
            items = [{"id": "primary", "summary": "Work", "accessRole": "owner"},
                     {"id": "shared", "summary": "Shared", "accessRole": "reader"}]
            if uri.path.endswith("/events"):
                items = []
                if "/primary/" in uri.path:
                    items = [{"id": "meeting-1", "summary": "Planning", "iCalUID": "planning",
                              "start": {"dateTime": EVENT_START}, "end": {"dateTime": EVENT_END}}]
                    items.extend(google_resources.values())
            return {"status": 200, "body": json.dumps({"items": items})}
        assert uri.hostname == "caldav.yandex.ru"
        authorization = headers["Authorization"]
        yandex_auth.append(authorization)
        assert authorization.startswith("Basic ")
        principal = "/principals/users/qa%40example.test/"
        if method == "PROPFIND":
            if uri.path == "/":
                return dav("/", f"<d:current-user-principal><d:href>{principal}</d:href>"
                                "</d:current-user-principal>")
            if uri.path == principal:
                return dav(principal, "<c:calendar-home-set><d:href>/calendars/</d:href>"
                                      "</c:calendar-home-set>")
            return dav(DAV_CALENDAR, "<d:resourcetype><c:calendar/></d:resourcetype>"
                       "<d:displayname>Yandex QA</d:displayname><d:current-user-privilege-set>"
                       "<d:privilege><d:write/></d:privilege></d:current-user-privilege-set>")
        if method == "REPORT":
            assert b"<c:expand " in body
            return {"status": 207, "body": "", "xml": ["multistatus", "", [
                dav(href, f"<d:getetag>qa</d:getetag><c:calendar-data><![CDATA[{data}]]>"
                    "</c:calendar-data>")["xml"][2][0] for href, data in resources.items()
            ]]}
        if method == "PUT":
            assert (headers.get("If-None-Match") == "*") if uri.path not in resources else (
                headers.get("If-Match") == "qa"
            )
            resources[uri.path] = body.decode()
            return {"status": 201, "body": ""}
        if method == "DELETE":
            assert headers["If-Match"] == "qa"
            del resources[uri.path]
            return {"status": 204, "body": ""}
        return {"status": 200, "body": resources[uri.path], "etag": "qa"}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    legacy_yandex = tmp_path / "old-yandex.studioplugin"
    write_package(legacy_yandex, "studio.yandex-calendar",
                  origin="https://caldav.yandex.ru", auth="password")
    install(client.plugins, legacy_yandex)
    for name in ("google-calendar", "yandex-calendar"):
        install(client.plugins, PACKAGES / f"{name}.stplug", approve=True)
    client.plugins = CalendarPlugins(client.plugins.directory)
    client._sync_account(google_id, START, END)
    assert studio.store.record("events", legacy_event_id)["title"] == "Planning"
    google_cals = {
        row["id"]: row for row in studio.store.records("calendars") if row["account"] == google_id
    }
    assert not google_cals["primary"]["writable"]
    assert google_cals["primary"]["can_authorize_write"]
    assert not google_cals["shared"]["can_authorize_write"]
    original = studio.store.record("events", legacy_event_id)
    assert original["calendar_plugin"] == "studio.google-calendar"
    plugin = "studio.yandex-calendar"
    dav_account = uuid5(NAMESPACE_URL, f"calendar/{plugin}/qa@example.test").hex
    studio.store.put("accounts", {"id": dav_account, "name": "qa@example.test",
                                  "email": "qa@example.test", "calendar_plugin": plugin})
    saved_secrets[f"calendar:{dav_account}"] = "synthetic-password"
    studio.dispatch("calendarConnection", {"account": dav_account, "connected": False})
    client.connect_calendar_plugin(
        plugin, login="qa@example.test", password="replacement", expected_account=dav_account,
    )
    assert saved_secrets[f"calendar:{dav_account}"] == "replacement"
    assert (dav_account, "") not in studio.store.disconnected_calendars()
    client._sync_account(dav_account, START, END)
    assert yandex_auth and all(header.startswith("Basic ") for header in yandex_auth)
    accounts = studio.store.records("accounts")
    connected = [row["id"] for row in accounts if row.get("calendar_plugin")]
    assert connected == [dav_account]
    assert studio.store.record("accounts", dav_account)["email"] == "qa@example.test"
    yandex_auth.clear()
    client._sync_account(dav_account, START, END)
    assert yandex_auth and all(header.startswith("Basic ") for header in yandex_auth)
    values = {"summary": "Planning", "start": {"dateTime": EVENT_START},
              "end": {"dateTime": EVENT_END}, "location": "https://meet.google.com/abc-defg-hij"}
    operation = "1c5ccf81-cc48-40d8-8bbc-6d3fd06e1571"
    copied = studio.meetings.calendar_write("create", dav_account, DAV_CALENDAR, operation,
                                   values=values, original=legacy_event_id)
    assert copied["meeting_url"] == values["location"] and len(resources) == 1
    assert studio.meetings.calendar_write("create", dav_account, DAV_CALENDAR, operation,
                                 values=values, original=legacy_event_id)["id"] == copied["id"]
    assert sum(method == "PUT" for method, _ in requests) == 1
    client._sync_account(dav_account, START, END)
    assert {row["occurrence"] for row in studio.meetings.calendar_events()} == {"google/planning"}
    changed = studio.meetings.calendar_write("update", dav_account, DAV_CALENDAR, operation,
                                    id=copied["id"], values={**values, "summary": "Planning 2"})
    assert changed["id"] == copied["id"] and changed["title"] == "Planning 2"
    google_account = studio.store.record("accounts", google_id)
    studio.store.put("accounts", {**google_account, "calendar_write": True})
    client._sync_account(google_id, START, END)
    google_cal = next(row for row in studio.store.records("calendars") if row["id"] == "primary")
    assert google_cal["writable"] and not google_cal["can_authorize_write"]
    with pytest.raises(ValueError, match="Choose a single event in this calendar"):
        studio.meetings.calendar_write("delete", google_id, "primary", operation, id=copied["id"])
    found = studio.meetings.calendar_write("create", google_id, "primary", operation,
                                  values=values, original=copied["id"])
    assert found["id"] == legacy_event_id and not google_resources
    studio.store.patch(job_id, event_key=copied["id"])
    studio.meetings.calendar_write("delete", dav_account, DAV_CALENDAR, operation, id=copied["id"])
    assert not resources and [row["id"] for row in studio.meetings.calendar_events()] == [
        legacy_event_id
    ]
    assert studio.store.job(job_id)["event_key"] == legacy_event_id
    recopy = studio.meetings.calendar_write(
        "create", dav_account, DAV_CALENDAR, str(uuid5(NAMESPACE_URL, "recopy")),
        values=values, original=legacy_event_id,
    )
    assert recopy["remote_id"] != copied["remote_id"]
    studio.meetings.calendar_write("delete", dav_account, DAV_CALENDAR, operation, id=recopy["id"])
    created = studio.meetings.calendar_write(
        "create", google_id, "primary", operation, values=values
    )
    assert created["remote_id"] in google_resources and created["id"] != legacy_event_id

    connection = {"account": google_id, "calendar": "primary"}
    studio.dispatch("calendarConnection", {**connection, "connected": False})
    client._sync_account(google_id, START, END)
    assert not any(row["account"] == google_id and row["id"] == "primary"
                   for row in client._active_calendars())
    assert studio.store.record("events", legacy_event_id)["title"] == "Planning"
    with pytest.raises(ValueError, match="Reconnect this calendar"):
        studio.meetings.calendar_write("create", google_id, "primary", operation, values=values)
    assert list(google_resources) == [created["remote_id"]]
    studio.dispatch("calendarConnection", {**connection, "connected": True})
    client._sync_account(google_id, START, END)
    assert {row["id"] for row in studio.meetings.calendar_events()} == {
        legacy_event_id,
        created["id"],
    }

    studio.dispatch("calendarConnection", {"account": google_id, "connected": False})
    with pytest.raises(ValueError, match="Reconnect this calendar"):
        client.connector(google_id, "calendars", {})
    assert studio.store.record("events", legacy_event_id)["title"] == "Planning"
    assert studio.store.record("accounts", google_id)["email"] == "work@example.test"
    assert studio.store.job(job_id)["event_key"] == legacy_event_id
    assert [event["id"] for event in studio.meetings.match(job_id)] == [legacy_event_id]
    studio.dispatch("calendarConnection", {"account": google_id, "connected": True})
    client._sync_account(google_id, START, END)
    reopened = Studio(tmp_path, lambda *_: None)
    event = next(row for row in reopened.snapshot()["events"] if row["id"] == legacy_event_id)
    assert event["video_path"] == str(recording)
    assert reopened.store.job(job_id)["event_key"] == event["id"]
    studio.dispatch("calendarRemoveConnection", {"account": google_id})
    snapshot = reopened.snapshot()
    assert google_id not in {row["id"] for row in snapshot["calendar_accounts"]}
    assert google_id in {row["id"] for row in snapshot["accounts"]}
    event = next(row for row in snapshot["events"] if row["id"] == legacy_event_id)
    assert event["calendar_removed"] and event["video_path"] == str(recording)


@pytest.mark.skipif(not (PACKAGES / "yandex-calendar.stplug").is_file(),
                    reason="Build the separate calendar plugins to run the WASM integration test.")
def test_yandex_oauth_syncs_events_on_its_mcp_endpoint(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    client = studio.calendars
    saved = {}
    sent = []
    monkeypatch.setattr(calendar_sync, "secret", saved.get)
    monkeypatch.setattr(calendar_sync, "save_secret", saved.__setitem__)
    monkeypatch.setattr(calendar_sync, "remove_secret", lambda key: saved.pop(key, None))
    monkeypatch.setattr(client, "sync", lambda: None)
    install(client.plugins, PACKAGES / "yandex-calendar.stplug")

    def send(method, url, headers, body):
        authorization = headers["Authorization"]
        if authorization == "OAuth denied":
            assert url == YANDEX_MCP
            return {"status": 401, "body": ""}
        assert authorization in {"OAuth fixture-token", "OAuth different-id", "OAuth renewed-token"}
        if url == YANDEX_ID:
            assert method == "GET" and not body
            id = "532" if authorization == "OAuth different-id" else "531"
            return {"status": 200, "body": json.dumps({"login": "calendar-user", "id": id})}
        assert url == YANDEX_MCP and method == "POST"
        request = json.loads(body)
        sent.append(request["method"])
        session = None
        if request["method"] == "initialize":
            result = {"protocolVersion": "2025-03-26", "capabilities": {"tools": {}}}
            session = "fixture-session"
        else:
            assert headers["Mcp-Session-Id"] == "fixture-session"
            assert headers["MCP-Protocol-Version"] == "2025-03-26"
            if request["method"] == "notifications/initialized":
                return {"status": 202, "body": ""}
            if request["method"] == "tools/list":
                result = {"tools": [
                    {"name": "calendar.list_calendars", "inputSchema": {"type": "object"}},
                    {"name": "calendar.list_events", "inputSchema": {
                        "type": "object", "required": ["calendar_ids", "time_range"],
                        "properties": {
                            "calendar_ids": {"type": "array", "items": {"type": "integer"}},
                            "time_range": {"type": "object", "required": ["from", "to"],
                                           "properties": {"from": {"type": "string"},
                                                          "to": {"type": "string"}}},
                        },
                    }},
                ]}
            else:
                assert request["method"] == "tools/call"
                call = request["params"]
                if call["name"] == "calendar.list_calendars":
                    assert not call["arguments"]
                    result = {"structuredContent": {"calendars": [{"id": 12, "title": "Work"}]}}
                else:
                    assert call == {"name": "calendar.list_events", "arguments": {
                        "calendar_ids": [12], "time_range": {"from": START, "to": END},
                    }}
                    result = {"content": [{"type": "text", "text": json.dumps({"events": [{
                        "event_id": 379, "title": "Yandex meeting",
                        "start": {"date_time": EVENT_START}, "end": {"date_time": EVENT_END},
                    }]})}]}
        return {"status": 200, "session": session, "body": json.dumps({
            "jsonrpc": "2.0", "id": request["id"], "result": result,
        })}

    monkeypatch.setattr(calendar_plugins, "network_request", send)
    with pytest.raises(CalendarHTTPError) as rejection:
        client.connect_calendar_plugin(YANDEX_PLUGIN, token="denied")
    assert rejection.value.status == 401
    assert not saved and not studio.store.records("accounts")
    client.connect_calendar_plugin(YANDEX_PLUGIN, token="fixture-token")
    account, = studio.store.records("accounts")
    assert account["name"] == "calendar-user"
    assert saved == {f"calendar:{account['id']}": "fixture-token"}
    client._sync_account(account["id"], START, END)
    calendar, = studio.store.records("calendars")
    meeting, = studio.meetings.calendar_events()
    assert (calendar["id"], calendar["name"], calendar["writable"]) == ("12", "Work", False)
    assert (meeting["calendar"], meeting["remote_id"], meeting["title"]) == (
        "12", "379", "Yandex meeting",
    )
    assert sent.count("tools/call") == 3
    recording = tmp_path / "recorded-yandex.wav"
    recording.write_bytes(b"test audio")
    job_id = "8" * 32
    assert studio.store.add_job(
        id=job_id, source=str(recording), title="Recorded Yandex meeting", started=EVENT_START,
        ended=EVENT_END, origin="file", event_key=meeting["id"],
    )
    studio.dispatch("calendarConnection", {
        "account": account["id"], "calendar": "12", "connected": False,
    })
    studio.dispatch("calendarConnection", {"account": account["id"], "connected": False})
    assert studio.meetings.meeting(meeting["id"])["title"] == "Yandex meeting"
    with pytest.raises(ValueError, match="same calendar account"):
        client.connect_calendar_plugin(
            YANDEX_PLUGIN, login=account["email"], token="different-id",
            expected_account=account["id"],
        )
    assert studio.store.records("accounts") == [account]
    assert saved == {f"calendar:{account['id']}": "fixture-token"}
    assert (account["id"], "") in studio.store.disconnected_calendars()
    client.connect_calendar_plugin(
        YANDEX_PLUGIN, login=account["email"], token="renewed-token",
        expected_account=account["id"],
    )
    assert (account["id"], "") not in studio.store.disconnected_calendars()
    assert (account["id"], "12") in studio.store.disconnected_calendars()
    studio.dispatch("calendarConnection", {
        "account": account["id"], "calendar": "12", "connected": True,
    })
    client._sync_account(account["id"], START, END)
    refreshed, = studio.snapshot()["events"]
    assert (refreshed["id"], refreshed["video_path"]) == (meeting["id"], str(recording))
    assert studio.store.job(job_id)["event_key"] == refreshed["id"]
    studio.dispatch("calendarRemoveConnection", {"account": account["id"], "calendar": "12"})
    sent.clear()
    client._sync_account(account["id"], START, END)
    assert sent.count("tools/call") == 1  # Calendar discovery, with no event request.
    snapshot = studio.snapshot()
    assert not snapshot["calendars"]
    assert snapshot["events"][0]["calendar_removed"]
    assert snapshot["events"][0]["video_path"] == str(recording)
    client.connect_calendar_plugin(
        YANDEX_PLUGIN, token="renewed-token", expected_account=account["id"],
    )
    assert (account["id"], "12") in studio.store.removed_calendars()

    studio.dispatch("calendarRemoveConnection", {"account": account["id"]})
    assert not saved and not studio.snapshot()["calendar_accounts"]
    with pytest.raises(ValueError, match="Add the account again"):
        studio.dispatch("calendarConnection", {"account": account["id"], "connected": True})
    with pytest.raises(ValueError, match="Add the calendar account again"):
        client.connect_calendar_plugin(
            YANDEX_PLUGIN, token="renewed-token", expected_account=account["id"],
        )
    client.connect_calendar_plugin(YANDEX_PLUGIN, token="renewed-token")
    assert not studio.store.removed_calendars()
    client._sync_account(account["id"], START, END)
    restored = studio.snapshot()
    assert [row["id"] for row in restored["calendar_accounts"]] == [account["id"]]
    assert not restored["events"][0].get("calendar_removed")
    assert restored["events"][0]["id"] == restored["jobs"][0]["event_key"] == meeting["id"]


def test_rejects_changed_plugin_before_running_it(tmp_path):
    package = tmp_path / "changed.studioplugin"
    write_package(package, "thirdparty.calendar")
    plugins = CalendarPlugins(tmp_path / "installed")
    with pytest.raises(ValueError, match="file changed"):
        plugins.install(str(package), "stale-digest")
    assert plugins.installed() == []
    assert install(plugins, package)["id"] == "thirdparty.calendar"
    restarted = CalendarPlugins(plugins.directory)
    assert restarted.call("thirdparty.calendar", "calendars", {}) == {"items": []}
