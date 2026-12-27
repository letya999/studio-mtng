import json
import time
from contextlib import closing, contextmanager
from functools import partial
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

import pytest

from local_whisper_studio.desktop import job_inference, processing_server, remote
from local_whisper_studio.desktop.processing_auth import Account, create_account
from local_whisper_studio.desktop.service import Studio
from local_whisper_studio.models import Segment, Transcript
from local_whisper_studio.settings import DEFAULT_MODEL
from local_whisper_studio.web.archive import Archive, lines
from local_whisper_studio.web.integrations import Integrations
from local_whisper_studio.web.repository import Conflict, Repository
from local_whisper_studio.web.server import WebServer

LOGIN = {"username": "studio", "password": "controlled password"}
ID = "a" * 32


@contextmanager
def serving(tmp_path, integrations=None):
    record = create_account(**LOGIN)
    with WebServer(0, tmp_path / "files", Account(record),
                   Repository(tmp_path / "db"), tmp_path, integrations=integrations) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


def client(port, route, data=None, cookie="", status=200, **headers):
    body = data if data is None or isinstance(data, bytes) else json.dumps(data).encode()
    with closing(HTTPConnection("127.0.0.1", port, timeout=10)) as connection:
        connection.request("GET" if data is None else "POST", route, body, {
            "Cookie": cookie, "X-Studio": "web", **headers,
        })
        response = connection.getresponse()
        content = response.read()
        assert response.status == status, route
        return content, response.getheader("Set-Cookie")


def test_browser_login_media_ranges_resumable_upload_and_logout(tmp_path):
    (tmp_path / "index.html").write_text("Studio")
    with serving(tmp_path) as server:
        browser = partial(client, server.server_port)
        assert browser("/")[0] == b"Studio"
        browser("/assets/../index.html", status=404)
        browser("/api/list", {}, status=401)
        browser("/api/diagnostics", {}, status=401)
        browser("/media/" + ID + "/audio", status=401)
        raw, cookie = browser("/api/login", LOGIN)
        assert raw == b"{}" and all(x in cookie for x in ["Secure", "HttpOnly", "SameSite=Strict"])
        cookie = cookie.split(";")[0]
        browser("/api/list", {}, cookie, 401, **{"X-Studio": ""})
        browser("/api/get", {"id": "../"}, cookie, 400)
        browser("/api/refreshModelCatalog", {}, cookie)
        models = json.loads(browser("/api/list", {}, cookie)[0])["models"]
        assert models and all("path" not in m and "quantization" in m for m in models)
        server.archive.log("jobFailed", stage="extract", error=ValueError("private transcript"))
        log = json.loads(browser("/api/diagnostics", {}, cookie)[0])
        assert log[0]["details"] == {"errorType": "ValueError", "stage": "extract"}
        assert log[0]["level"] == "error" and log[-1]["event"] == "server.started"
        assert "private transcript" not in str(log)
        route = f"/api/upload/{ID}/"
        browser(route + "0/6", b"abc", cookie)
        browser(route + "0/6", b"abc", cookie, 409)
        assert json.loads(browser(route + "0/6", b"", cookie)[0]) == {"offset": 3}
        reply = json.loads(browser(route + "3/6", b"def", cookie)[0])
        payload = {"id": ID, "title": "test", "original": reply["original"], "ext": "wav"}
        browser("/api/register", {**payload, "ext": "../"}, cookie, 400)
        browser("/api/register", payload, cookie)
        browser("/api/register", payload, cookie)
        assert len(server.archive.repo.list()) == 1
        route = "/media/" + ID + "/original"
        assert browser(route, None, cookie, 206, Range="bytes=2-4")[0] == b"cde"
        browser(route, None, cookie, 416, Range="bytes=9-10")
        browser("/api/logout", {}, cookie)
        browser(route, None, cookie, 401)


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
    with pytest.raises(ValueError):
        integrations.run(archive, "summarize", {**args, "agent_id": "unknown"})
    result = integrations.run(archive, "summarize", {**args, "agent_id": "provider.example"})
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
        update = {**event, "action": "update", "values": {
            "summary": "Updated", "description": "", "location": "",
            "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"},
        }}
        changed = api("calendarWrite", update)
        assert changed["title"] == "Updated"
        assert changed["id"] == event["id"] and changed["remote_id"] == event["remote_id"]
        with pytest.raises(Conflict):
            api("calendarWrite", update)
        api("calendarWrite", {**changed, "action": "delete"})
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


def test_voice_examples_require_linked_audio_and_exclude_only_the_selected_clip(tmp_path):
    archive = Archive(None, Repository(tmp_path / "db"))
    api = archive.command
    person = api("addPerson", {"name": "Demo"})["id"]
    row = {"id": ID, "title": "Demo", "started": "2026", "revision": 0, "state": "ready",
           "summary": "", "audio": "", "segments": [
               {"start": 1, "end": 2, "person_id": person, "text": "private", "speaker": "A"},
               {"start": 3, "end": 4, "text": "private", "speaker": "B"},
           ]}
    item = archive.repo.save(row)

    def clips():
        return api("people", {"examplesFor": person})[0]["recordings"][0]["examples"]

    assert clips() == []
    archive.repo.save({**item, "audio": "a" * 64})
    assert clips() == [{"start": 1, "end": 2, "excluded": False}]
    args = {"person_id": person, "id": ID, "start": 1, "end": 2}
    with pytest.raises(ValueError):
        api("excludeVoiceExample", {**args, "start": 3, "end": 4})
    api("excludeVoiceExample", args)
    assert clips()[0]["excluded"]
    assert not api("people", {})[0]["recordings"][0]["examples"]


def test_merge_audio_offsets_preserve_sources_and_people(tmp_path):
    import shutil
    import subprocess

    if not shutil.which("ffmpeg"):
        pytest.skip("Needs FFmpeg for the synthetic audio files")
    with serving(tmp_path) as server:
        api = server.archive.command
        parts = []
        for tag, seconds in (("a", 2), ("b", 1)):
            path = server.root / (tag * 64 + ".flac")
            subprocess.run([
                "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
                "-t", str(seconds), str(path),
            ], check=True)
            parts.append(api("import", {
                "id": tag * 32, "title": tag, "audio": tag * 64, "summary": "",
                "segments": [
                    {"start": 0, "end": 0.2, "speaker": "A", "text": tag},
                    {"start": 0.2, "end": 0.4, "speaker": "B", "text": tag, "person_id": ID},
                ],
            }))
        data = {"ids": [p["id"] for p in parts], "title": "Combined", "revisions": [1, 1]}
        with pytest.raises(Conflict):
            api("mergeRecordings", {**data, "revisions": [1, 2]})
        with pytest.raises(ValueError):
            api("mergeRecordings", {**data, "ids": [ID, ID]})
        result = api("get", api("mergeRecordings", data))
        assert result["duration"] == 3 and result["title"] == "Combined"
        a, b, c, d = result["segments"]
        assert c["start"] == 2 and d["end"] == 2.4
        assert a["speaker_id"] != c["speaker_id"] and b["speaker_id"] == d["speaker_id"]
        assert d["person_id"] == ID and server.archive.media(result["audio"], "audio").is_file()
        assert [api("get", p) for p in parts] == parts


def test_calendar_tag_colors_and_atomic_rename(tmp_path):
    with serving(tmp_path) as server:
        api = server.archive.command
        tag = {"id": ID, "tags": ["Test", "test", "Next"], "version": 0}
        state = api("setEventTags", tag)
        assert state["events"][ID] == ["Test", "Next"]
        with pytest.raises(Conflict):
            api("setEventTags", tag)
        api("setTagColor", {"tag": "Test", "color": "lilac", "version": 1})
        item = api("import", {
            "id": "b" * 32, "title": "Meeting", "event": ID, "text_only": True, "summary": "",
            "segments": [{"start": 1, "end": 2, "speaker": "A", "text": "Example"}],
        })
        assert item["tags"] == ["Test", "Next"]
        rename = {"old": "test", "new": "Monday", "version": 2}
        with pytest.raises(Conflict):
            api("renameRecordingTag", {**rename, "new": "next"})
        assert api("get", item) == item
        api("renameRecordingTag", rename)
        updated = api("get", item)
        state = api("list", {})["tagState"]
        assert state["events"][ID] == updated["tags"] == ["Monday", "Next"]
        assert state["colors"] == {"monday": "lilac"}
        assert api("versions", updated) == [1]
        with pytest.raises(Conflict):
            api("save", {**item, "tags": []})
        assert api("revert", {**updated, "version": 1})["tags"] == item["tags"]


def test_shared_dictation_language_selection(tmp_path):
    from types import SimpleNamespace

    from local_whisper_studio.desktop.dictation_stream import start_recognition

    pool = {key: SimpleNamespace(role="dictation", languages=[key], ready=lambda _: True)
            for key in ("ru", "en")}
    for requested in ("auto", "en"):
        stream, model, _ = start_recognition(
            tmp_path, pool, "ru", {"language": requested, "languages": ["en", "ru"]},
            None, lambda key: key,
        )
        assert stream.language == model == "en"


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
            api("trash", {**edited, "revision": float(edited["revision"])})
        with pytest.raises(Conflict):
            api("trash", item)
        trashed = api("trash", edited)
        assert not api("people", {})[0]["recordings"]
        restored = api("restore", trashed)
        assert restored["tags"] == ["Demo"]
        old = api("revert", {**restored, "version": 1})
        assert old["segments"] == item["segments"]
        assert old["revision"] > restored["revision"]


def test_local_transcription_can_sync_text_without_sending_media(tmp_path, monkeypatch):
    studio = Studio(tmp_path / "desktop", lambda *args: None)
    monkeypatch.setattr(remote, "secret", lambda _: LOGIN["password"])
    media = tmp_path / "private.wav"
    media.write_bytes(b"local audio")
    studio.store.add_job(id=ID, title="Local", started="2026-12-27", origin="native",
                         source=str(media), ended=None, state="inbox")
    studio.store.add_job(id="e" * 32, title="Old", started="2026-12-26", origin="native",
                         source=str(media), ended=None, state="ready", result=str(media))

    def extract(source, audio, **kwargs):
        audio.parent.mkdir(parents=True, exist_ok=True)
        audio.write_bytes(source.read_bytes())

    monkeypatch.setattr(job_inference, "extract_audio_16k_mono", extract)
    monkeypatch.setattr(job_inference, "wav_duration", lambda _: 0)
    monkeypatch.setattr(job_inference, "has_audible_audio", lambda _: True)
    monkeypatch.setattr(job_inference, "transcribe_audio", lambda audio, **kw: Transcript(
        str(audio), "ru", 4, DEFAULT_MODEL, [Segment(0, 4, "Локальная расшифровка")],
    ))
    with serving(tmp_path) as server:
        target = {"url": f"http://127.0.0.1:{server.server_port}", "username": "studio",
                  "archive": True, "text_only": True}
        for invalid in ({"video": True}, {"live": True}, {"archive": False}):
            with pytest.raises(ValueError):
                studio.dispatch("configureProcessing", {**target, **invalid})
        studio.dispatch("configureProcessing", target)
        settings = studio.store.settings()["processing"]
        studio.jobs.queue(ID, {"diarize": False})
        assert studio.store.patch(ID, expected="queued", state="running")
        with monkeypatch.context() as offline:
            offline.setattr(remote.Remote, "for_target", lambda _: pytest.fail("network in ASR"))
            studio.jobs.inference.process(studio.store.job(ID))
        assert studio.store.job(ID)["state"] == "ready"
        assert not server.archive.repo.list()
        studio.archive.scan(settings)
        assert [row["id"] for row in server.archive.repo.list()] == [ID]
        first = server.archive.repo.get(ID)
        assert first["segments"][0]["text"] == "Локальная расшифровка"
        assert first["audio"] == first["original"] == ""
        assert not list(server.root.glob("*.flac"))
        with pytest.raises(ValueError):
            server.archive.command("reprocess", first)
        studio.archive.scan(settings)
        assert first == server.archive.repo.get(ID)
        studio.dispatch("configureProcessing", {})
        studio.store.patch(ID, title="Offline change")
        studio.archive.scan(settings)
        assert first == server.archive.repo.get(ID)
        studio.dispatch("configureProcessing", target)
        studio.archive.scan(settings)
        changed = server.archive.repo.get(ID)
        assert changed["title"] == "Offline change"
        edited = server.archive.command("save", {**changed, "summary": "Reviewed"})
        studio.store.patch(ID, title="Do not overwrite")
        studio.archive.scan(settings)
        assert studio.archive.issues[ID] == "conflict"
        assert server.archive.repo.get(ID) == edited


def test_selected_copy_without_auto_sync_preserves_archive_edits(tmp_path, monkeypatch):
    studio = Studio(tmp_path / "desktop", lambda *args: None)
    monkeypatch.setattr(remote, "secret", lambda _: LOGIN["password"])
    with serving(tmp_path) as server:
        target = {"url": f"http://127.0.0.1:{server.server_port}", "username": "studio"}
        studio.dispatch("configureProcessing", target)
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

        def copy():
            studio.dispatch("exportArchive", {**target, "id": ID})
            return server.archive.repo.get(ID)

        first = copy()
        assert first["state"] == "ready" and first["segments"] == doc["segments"]
        assert copy() == first
        studio.store.patch(ID, title="Renamed")
        doc["segments"][0]["text"] = "Corrected"
        item = copy()
        assert item["title"] == "Renamed" and item["segments"] == doc["segments"]
        assert "Corrected" in item["summary"]
        assert copy() == item
        assert len(server.archive.repo.list()) == 1
        assert studio.dispatch("archive", {"action": "versions", "data": item}) == [1]
        trashed = server.archive.command("trash", item)
        with pytest.raises(remote.ArchiveConflict):
            copy()
        item = server.archive.command("restore", trashed)
        studio.dispatch("archive", {"action": "save", "data": {**item, "summary": "Manual"}})
        with pytest.raises(remote.ArchiveConflict):
            studio.dispatch("exportArchive", {**target, "id": ID})
        assert studio.dispatch("archive", {"action": "people", "data": {}}) == []
        assert server.archive.repo.get(ID)["summary"] == "Manual"


def test_invalid_updates_cannot_create_records_or_transfer_addresses(tmp_path):
    with serving(tmp_path) as server:
        api = server.archive.command
        person = api("addPerson", {"name": "Ada"})
        api("updatePerson", {**person, "emails": ["a@test.example"], "is_self": True})
        update = {"id": ID, "name": "New", "emails": ["a@test.example"], "is_self": True,
                  "transfers": {"a@test.example": person["id"]}}
        for version in (0, False, True, -1, 1.0, "1"):
            with pytest.raises(ValueError):
                api("updatePerson", {**update, "version": version})
        assert len(api("people", {})) == 1
        assert api("people", {})[0]["emails"] == ["a@test.example"]


def test_queue_failure_only_affects_the_revision_that_failed(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "db")
    archive = Archive(None, repo)
    repo.save({"id": ID, "started": "2026", "state": "queued", "segments": [],
               "audio": "", "summary": "", "revision": 0})

    def convert(row):
        return repo.save({**row, "audio": "converted"})

    def fail(row):
        archive.progress[ID] = .5
        raise OSError

    monkeypatch.setattr(archive, "convert", convert)
    monkeypatch.setattr(archive, "transcribe", fail)
    archive.process(ID)
    failed = repo.get(ID)
    assert failed["state"] == "failed" and failed["audio"] == "converted"
    assert ID not in archive.progress and ID not in archive.stages
    assert archive.journal[0]["details"]["errorType"] == "OSError"
    assert failed["failedStage"] == "extract"

    def stale(row):
        repo.save({**row, "title": "New worker"})
        fail(row)

    archive.command("retry", failed)
    monkeypatch.setattr(archive, "transcribe", stale)
    with pytest.raises(Conflict):
        archive.process(ID)
    assert repo.get(ID)["state"] == "running" and repo.get(ID)["title"] == "New worker"
    assert ID not in archive.progress


def test_web_settings_plugins_drive_and_private_credentials(tmp_path, monkeypatch):
    from base64 import b64encode
    from urllib.parse import parse_qs, urlsplit

    from local_whisper_studio.desktop import calendar_plugins, credentials, google
    from local_whisper_studio.desktop.plugin_package import pack_plugin
    from local_whisper_studio.web import profile
    from local_whisper_studio.web.vault import Vault

    origin = "https://studio.example.test"
    packages = tmp_path / "packages"
    packages.mkdir()
    settings = profile.Profile(tmp_path, origin, packages)
    vault = Vault(tmp_path, settings.store)
    monkeypatch.setattr(credentials, "server_store", vault)
    services = Integrations(tmp_path, {}, profile=settings)
    manifest = {"id": "test.calendar", "name": "Test", "version": "1.0.0", "api": 1,
                "origin": "https://calendar.example.test", "auth": "token"}
    calendar = pack_plugin("calendar", manifest, b"\x00asm")
    monkeypatch.setattr(calendar_plugins, "run_wasm", lambda *_: {"api": 1})
    with serving(tmp_path, services) as server:
        browser = partial(client, server.server_port)
        browser("/api/previewStudioPlugin", {}, status=401)
        _, cookie = browser("/api/login", LOGIN)

        def api(name, fields=None, status=200):
            raw = browser("/api/" + name, fields or {}, cookie.split(";")[0], status)[0]
            return json.loads(raw)

        def review(payload, status=200):
            return api("previewStudioPlugin", {
                "suffix": ".stplug", "content": b64encode(payload).decode(),
            }, status)

        api("previewStudioPlugin", {"path": "private"}, 400)
        api("authorize", {"path": "private"}, 400)
        api("setOAuthClient", {"content": '{"installed": {}}'}, 400)
        api("setOAuthClient", {"content": '{"web": {"redirect_uris": ["https://evil"]}}'}, 400)
        review(pack_plugin("harness", {"kind": "cli", "api": 1, "id": "cli"}), 400)
        candidate = review(calendar)
        api("installStudioPlugin", {"digest": "wrong"}, 400)
        api("cancelStudioPlugin", {"digest": candidate["digest"]})
        api("installStudioPlugin", {"digest": candidate["digest"]}, 400)
        api("installStudioPlugin", {"digest": review(calendar)["digest"]})
        assert api("list")["profile"]["calendar_plugins"][0]["name"] == "Test"
        update = pack_plugin("calendar", {**manifest, "write": True}, b"\x00asm")
        candidate = review(update)
        assert candidate["update"]["additions"]
        api("installStudioPlugin", {"digest": candidate["digest"]}, 400)
        api("installStudioPlugin", {"digest": candidate["digest"], "approve": True})
        restarted = profile.Profile(tmp_path, origin, packages)
        assert restarted.snapshot()["calendar_plugins"][0]["write"]
        api("removeStudioPlugin", {"type": "calendar", "id": manifest["id"]})
        assert not api("list")["profile"]["calendar_plugins"]
        harness = pack_plugin("harness", {
            "api": 1, "id": "example", "version": "1.0.0", "name": "Example", "kind": "api",
        })
        api("installStudioPlugin", {"digest": review(harness)["digest"]})
        agent = {"id": "", "adapter": "example", "name": "Test", "base_url": "https://ai.test/v1",
                 "kind": "api", "key": "private-token", "model": "demo"}
        api("saveSummaryAgent", {**agent, "kind": "cli"}, 400)
        api("saveSummaryAgent", {**agent, "base_url": "http://localhost"}, 400)
        api("saveSummaryAgent", agent)
        options = api("summarySettings")
        assert options["agents"][0]["has_key"] and "private-token" not in json.dumps(options)
        key = options["default_agent"]
        api("saveSummaryAgent", {**agent, "id": key, "base_url": "https://other", "key": ""}, 400)
        monkeypatch.setattr(profile, "network_request", lambda method, url, headers, body,
                            **kwargs: {"status": 200, "body": '{"result": "ok"}'})
        assert settings.complete(settings.current_agent(), [])["result"] == "ok"
        api("removeSummaryItem", {"kind": "agent", "id": key})
        assert not api("summarySettings")["agents"]

        callback = origin + "/api/oauth"
        api("setOAuthClient", {"content": json.dumps({"web": {
            "client_id": "test.apps.googleusercontent.com", "client_secret": "fixture-secret",
            "redirect_uris": [callback], "token_uri": "https://untrusted.example",
        }})})
        monkeypatch.setattr(google, "request_token", lambda data: {
            "access_token": "access-fixture", "refresh_token": "refresh-fixture",
        })
        monkeypatch.setattr(google, "request", lambda *args, **kwargs: (200, {}, {
            "sub": "user", "email": "user@example.test",
        }))
        fields = parse_qs(urlsplit(api("authorize", {"full_drive": True})).query)
        assert fields["redirect_uri"] == [callback] and fields["code_challenge_method"] == ["S256"]
        browser("/api/oauth?state=invalid", status=400)
        reply = "/api/oauth?code=example&state=" + fields["state"][0]
        browser(reply)
        browser(reply, status=400)
        for _ in range(100):
            if not settings.google.authorizing:
                break
            time.sleep(0.02)
        saved = api("list")["profile"]
        assert saved["accounts"][0]["full_drive"]
        assert not any(term in json.dumps(saved) for term in ("fixture-secret", "refresh-fixture"))
        assert "refresh-fixture" in Vault(tmp_path, restarted.store).get("google:user")
        with settings.store.connection() as db:
            assert all(b"fixture" not in row[0] for row in db.execute("SELECT value FROM secrets"))

        monkeypatch.setattr(google, "request", lambda *args, **kwargs: (200, {}, {
            "name": "Test Drive", "mimeType": "application/vnd.google-apps.folder",
            "capabilities": {"canAddChildren": True},
        }))
        dest = api("driveFolder", {"account": "user", "folder": "folder", "kind": "transcript"})
        policy = {"calendar": "studio/studio", "destination": dest["id"], "kinds": ["transcript"]}
        api("calendarDrive", {**policy, "calendar": "not/connected"}, 400)
        api("calendarDrive", policy)
        saved = api("list")["profile"]["calendar_drive"]["studio/studio"]
        assert saved["destinations"]["transcript"] == dest["id"]
        row = server.archive.repo.save({
            "id": ID, "revision": 0, "state": "ready", "title": "Fixture", "started": "2026",
            "segments": [{"start": 0, "end": 1, "speaker": "A", "text": "Hello"}], "summary": "",
        })
        args = {"id": ID, "revision": row["revision"], "destination": dest["id"]}
        api("drive", {**args, "kind": "summary"}, 400)
        sent = []
        monkeypatch.setattr(settings.google, "upload", lambda path, dest, *_args, **_kwargs:
                            sent.append((path.read_text(), dest["folder"])))
        assert api("drive", {**args, "kind": "transcript"}) == {"ok": True}
        assert "Hello" in sent[0][0] and sent[0][1] == "folder"
        api("disconnect", {"account": "user"})
        assert not api("list")["profile"]["destinations"] and not vault.get("google:user")
