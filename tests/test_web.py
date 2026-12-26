import json
import time
from contextlib import contextmanager
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from local_whisper_studio.desktop import processing_server, remote
from local_whisper_studio.desktop.processing_auth import Account, create_account
from local_whisper_studio.desktop.service import Studio
from local_whisper_studio.models import Segment, Transcript
from local_whisper_studio.settings import DEFAULT_MODEL
from local_whisper_studio.web.archive import lines
from local_whisper_studio.web.integrations import Integrations
from local_whisper_studio.web.repository import Conflict, Repository
from local_whisper_studio.web.server import WebServer

LOGIN = {"username": "studio", "password": "controlled password"}
ID = "a" * 32


@contextmanager
def serving(tmp_path):
    record = create_account(**LOGIN)
    with WebServer(0, tmp_path / "files", Account(record),
                   Repository(tmp_path / "db"), tmp_path) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def client(server, route, data=None, cookie="", status=200, **headers):
    with_connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    with_connection.request("GET" if data is None else "POST", route, body, {
        "Cookie": cookie, "X-Studio": "web", **headers,
    })
    response = with_connection.getresponse()
    try:
        content = response.read()
        assert response.status == status, route
        return content, response.getheader("Set-Cookie")
    finally:
        with_connection.close()


def test_browser_login_media_ranges_resumable_upload_and_logout(tmp_path):
    (tmp_path / "index.html").write_text("Studio")
    with serving(tmp_path) as server:
        assert client(server, "/")[0] == b"Studio"
        client(server, "/assets/../index.html", status=404)
        client(server, "/api/list", {}, status=401)
        client(server, "/media/" + ID + "/audio", status=401)
        raw, cookie = client(server, "/api/login", LOGIN)
        assert raw == b"{}" and all(x in cookie for x in ["Secure", "HttpOnly", "SameSite=Strict"])
        cookie = cookie.split(";")[0]
        client(server, "/api/list", {}, cookie, 401, **{"X-Studio": ""})
        client(server, "/api/get", {"id": "../"}, cookie, 400)
        route = f"/api/upload/{ID}/"
        client(server, route + "0/6", b"abc", cookie)
        client(server, route + "0/6", b"abc", cookie, 409)
        assert json.loads(client(server, route + "0/6", b"", cookie)[0]) == {"offset": 3}
        reply = json.loads(client(server, route + "3/6", b"def", cookie)[0])
        payload = {"id": ID, "title": "test", "original": reply["original"], "ext": "wav"}
        client(server, "/api/register", {**payload, "ext": "../"}, cookie, 400)
        client(server, "/api/register", payload, cookie)
        client(server, "/api/register", payload, cookie)
        assert len(server.archive.repo.list()) == 1
        route = "/media/" + ID + "/original"
        assert client(server, route, None, cookie, 206, Range="bytes=2-4")[0] == b"cde"
        client(server, route, None, cookie, 416, Range="bytes=9-10")
        client(server, "/api/logout", {}, cookie)
        client(server, route, None, cookie, 401)


def test_desktop_bearer_processing_and_archive_edits(tmp_path, monkeypatch):
    def infer(audio, *, model_name, quantization, progress):
        return Transcript(str(audio), "ru", 4, model_name, [Segment(0, 4, "Договорились")])

    monkeypatch.setattr(processing_server, "transcribe_audio", infer)
    monkeypatch.setattr(processing_server.subprocess, "run", lambda *a, **kw: None)
    monkeypatch.setattr(remote, "secret", lambda _: LOGIN["password"])
    studio = Studio(tmp_path / "desktop", lambda *args: None)
    with serving(tmp_path) as server:
        settings = {"url": f"http://127.0.0.1:{server.server_port}", "archive": True,
                    "username": "studio"}
        studio.dispatch("configureProcessing", settings)
        settings = studio.store.settings()["processing"]
        connection = remote.Remote.for_target(settings)
        assert connection.request("/health")["protocol"] == 1
        source = tmp_path / "sample.flac"
        source.write_bytes(b"controlled audio")
        audio = connection.upload(source, "audio", lambda _: None)
        job = {"id": ID, "title": "test", "audio": audio}
        connection.request("/api/register", job)
        for _ in range(100):
            item = connection.request("/api/get", {"id": ID})
            if item["state"] == "ready":
                break
            time.sleep(.025)
        assert "Договорились" in item["summary"]
        assert item["model"] == DEFAULT_MODEL
        listing = studio.dispatch("archive", {"action": "list", "data": {}})
        assert listing["meetings"][0]["id"] == ID
        with pytest.raises(ValueError):
            studio.dispatch("archive", {"action": "../process", "data": {}})
        studio.store.add_job(id=ID, title="Desktop", started="2026-01-01", origin="native",
                             source=str(source), ended=None, remote={**settings, "audio": audio},
                             state="ready", result=str(source))
        monkeypatch.setattr(studio.jobs.transcripts, "transcript", lambda _: item)
        studio.archive.scan(settings)
        saved = connection.request("/api/get", {"id": ID})
        assert saved["title"] == "Desktop"
        studio.archive.scan(settings)
        assert connection.request("/api/get", {"id": ID}) == saved
        edited = {**saved, "summary": "Browser review"}
        row = connection.request("/api/save", edited)
        assert row["summary"] == "Browser review"
        with pytest.raises(remote.ArchiveConflict):
            connection.request("/api/save", edited)
        studio.store.patch(ID, title="Changed")
        studio.archive.scan(settings)
        assert studio.archive.issues[ID] == "conflict"
        assert server.archive.repo.get(ID) == row
    assert Repository(tmp_path / "db").get(ID) == row


def test_resume_pending_and_revision_guard(tmp_path):
    db = Repository(tmp_path / "db")
    item = db.save({"id": ID, "started": "2026", "state": "running", "segments": [],
                    "summary": "", "revision": 0})
    other = Repository(tmp_path / "db")
    assert other.pending() == ID
    db.save({**item, "state": "ready"})
    with pytest.raises(Conflict):
        other.save(item)
    assert other.pending() is None


@pytest.mark.parametrize("end", [float("nan"), -1, None, "1"])
def test_invalid_segment_times(end):
    with pytest.raises(ValueError):
        lines([{"start": 0, "end": end, "speaker": "", "text": "test"}])


def test_optional_services_require_server_config_and_current_revision(tmp_path, monkeypatch):
    from types import SimpleNamespace

    integrations = Integrations(tmp_path, {
        "google": {"calendar": "primary", "folder": "fixture", "refresh_token": "private"},
        "summary": {"url": "https://provider.example", "key": "x" * 40, "model": "demo"},
    })
    assert integrations.services() == {
        "folder": "fixture", "calendar": True, "provider": "provider.example",
    }
    archive = SimpleNamespace(repo=Repository(tmp_path / "db"))
    row = archive.repo.save({
        "id": ID, "revision": 0, "state": "ready", "started": "2026", "title": "Demo",
        "segments": [{"start": 0, "end": 1, "speaker": "A", "text": "controlled"}],
        "summary": "",
    })
    args = {"id": ID, "revision": row["revision"], "prompt": "Summarize"}

    def provider(client, path, data, timeout):
        assert client.url == "https://provider.example"
        assert "controlled" in data["messages"][1]["content"]
        return {"choices": [{"message": {"content": "Summary"}}]}

    monkeypatch.setattr(remote.Remote, "request", provider)
    result = integrations.run(archive, "summarize", args)
    assert result["summary"] == "Summary"
    with pytest.raises(Conflict):
        integrations.run(archive, "summarize", args)
    args.update(revision=result["revision"], folder="other", kind="summary")
    with pytest.raises(ValueError):
        integrations.run(archive, "drive", args)
    monkeypatch.setattr(integrations.google, "add_folder", lambda *_: {"id": "test"})

    def upload(path, dest, export_id, progress, **kwargs):
        assert path.read_text() == "Summary"
        assert kwargs == {"name": "Demo-summary.md", "cache_session": False}

    monkeypatch.setattr(integrations.google, "upload", upload)
    assert integrations.run(archive, "drive", {**args, "folder": "fixture"})["ok"]
    monkeypatch.setattr(integrations.google, "access", lambda *_: "mock")
    monkeypatch.setattr(integrations.google, "pages", lambda *_: [
        {"id": "demo", "summary": "Planning", "start": {"date": "2026-01-02"},
         "end": {"date": "2026-01-03"}},
    ])
    events = integrations.run(archive, "events", {"start": "2026-01-01", "end": "2026-02-01"})
    assert events["events"][0]["title"] == "Planning"


def test_shared_workspace_and_revision_conflicts(tmp_path):
    with serving(tmp_path) as server:
        api = server.archive.command
        p = api("addPerson", {"name": "Ada"})
        q = api("addPerson", {"name": "Alan"})
        update = {**p, "is_self": True, "emails": ["Ada@example.test"], "transfers": {}}
        api("updatePerson", update)
        with pytest.raises(Conflict):
            api("updatePerson", update)
        with pytest.raises(Conflict):
            api("updatePerson", {**update, **q, "emails": ["ada@example.test"]})
        assert len(api("people", {})) == 2
        event = api("calendarWrite", {
            "calendar": "studio", "action": "create",
            "values": {"summary": "Demo", "description": "", "location": "",
                       "start": {"date": "2026-12-27"}, "end": {"date": "2026-12-28"}},
        })
        assert api("list", {})["events"] == [event]
        assert all("path" not in model for model in api("list", {})["models"])
        assert event["all_day"]
        api("calendarWrite", {**event, "action": "delete"})
        assert not api("list", {})["events"]
        prompt = api("saveSummaryPrompt", {"id": "", "name": "Summary", "body": "One"})
        api("summaryDefault", prompt)
        latest = api("saveSummaryPrompt", {**prompt, "body": "Two"})
        assert api("summarySettings", {})["default_prompt"] == prompt["id"]
        with pytest.raises(Conflict):
            api("saveSummaryPrompt", prompt)
        assert api("promptHistory", prompt) == [latest, prompt]
        with pytest.raises(Conflict):
            api("removeSummaryItem", prompt)
        api("removeSummaryItem", latest)
        assert not api("summarySettings", {})["prompts"]


def test_meeting_versions_people_tags_and_trash(tmp_path):
    with serving(tmp_path) as server:
        api = server.archive.command
        person = api("addPerson", {"name": "Ada"})
        item = server.archive.repo.save({
            "id": ID, "title": "Demo", "started": "2026-12-27", "revision": 0, "state": "ready",
            "segments": [{"start": 1, "end": 2, "text": "Hello", "speaker": "A"}], "summary": "",
        })
        edited = api("save", {
            **item, "tags": ["Demo"], "notes": "agenda", "attendees": "Ada",
            "segments": [{**item["segments"][0], "person_id": person["id"], "speaker": "Ada"}],
        })
        assert api("get", item)["notes"] == "agenda"
        assert api("people", {})[0]["recordings"][0]["id"] == ID
        assert api("versions", edited) == [1]
        with pytest.raises(ValueError):
            api("save", {**edited, "tags": ["a" * 51]})
        with pytest.raises(Conflict):
            api("trash", item)
        trashed = api("trash", edited)
        assert not api("people", {})[0]["recordings"]
        restored = api("restore", trashed)
        assert restored["tags"] == ["Demo"]
        old = api("revert", {**restored, "version": 1})
        assert old["segments"] == item["segments"]
        assert old["revision"] > restored["revision"]


def test_selected_local_copy_uploads_once_and_protects_archive_edits(tmp_path, monkeypatch):
    studio = Studio(tmp_path / "desktop", lambda *args: None)
    monkeypatch.setattr(remote, "secret", lambda _: LOGIN["password"])
    with serving(tmp_path) as server:
        target = {"url": f"http://127.0.0.1:{server.server_port}", "username": "studio"}
        studio.dispatch("configureProcessing", {**target, "archive": True})
        folder = studio.jobs.paths.recordings_dir / ID
        folder.mkdir(parents=True)
        source = folder / "audio_16k_mono.wav"
        source.write_bytes(b"fixture")
        studio.store.add_job(id=ID, title="Selected", started="2026-12-27", origin="native",
                             source=str(source), ended=None, state="ready", result=str(source))
        doc = {"segments": [{"start": 0, "end": 1, "speaker": "A", "text": "Test"}]}
        monkeypatch.setattr(studio.jobs.transcripts, "transcript", lambda _: doc)
        monkeypatch.setattr(remote.subprocess, "run", lambda args, **kw: Path(args[-1]).write_bytes(
            b"test flac",
        ))
        with pytest.raises(ValueError):
            studio.dispatch("exportArchive", {**target, "id": ID, "username": "other"})
        assert not server.archive.repo.list()
        studio.dispatch("exportArchive", {**target, "id": ID})
        studio.dispatch("exportArchive", {**target, "id": ID})
        assert len(server.archive.repo.list()) == 1
        item = server.archive.repo.get(ID)
        assert item["state"] == "ready" and item["segments"] == doc["segments"]
        studio.dispatch("archive", {"action": "save", "data": {**item, "summary": "Manual"}})
        with pytest.raises(remote.ArchiveConflict):
            studio.dispatch("exportArchive", {**target, "id": ID})
        assert studio.dispatch("archive", {"action": "people", "data": {}}) == []
        assert server.archive.repo.get(ID)["summary"] == "Manual"
