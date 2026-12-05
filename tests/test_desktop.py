import io
import json
import os
import wave
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import pytest

from local_whisper_studio.desktop import google
from local_whisper_studio.desktop import obs as obs_module
from local_whisper_studio.desktop.calendar import candidates, google_event
from local_whisper_studio.desktop.detection import Detection, call_controls
from local_whisper_studio.desktop.jobs import Jobs, md5_file
from local_whisper_studio.desktop.mcp_tools import find_transcripts
from local_whisper_studio.desktop.obs import OBS, local_obs, obs_endpoint, obs_host
from local_whisper_studio.desktop.service import Studio
from local_whisper_studio.desktop.store import Store
from local_whisper_studio.diarization import assign_speaker_turns
from local_whisper_studio.models import Segment, Transcript
from local_whisper_studio.settings import AppPaths


@pytest.fixture
def archive(tmp_path):
    paths = AppPaths(
        root_dir=tmp_path,
        data_dir=tmp_path / "data",
        recordings_dir=tmp_path / "data" / "recordings",
        outputs_dir=tmp_path / "data" / "outputs",
        models_dir=tmp_path / "data" / "models",
    )
    paths.ensure()
    store = Store(paths.data_dir / "studio.sqlite3")
    emitted = []
    return store, Jobs(store, paths, lambda *row: emitted.append(row)), emitted


def test_diarization_totals_all_turns_for_each_voice():
    overlapping = Segment(start=0, end=10, text="sample", speaker="UNKNOWN")
    outside = Segment(start=11, end=12, text="unmatched", speaker="UNKNOWN")
    turns = [(0, 2, "A"), (2, 6, "B"), (7, 10, "A")]
    assign_speaker_turns([overlapping, outside], turns)
    assert (overlapping.speaker, outside.speaker) == ("A", "UNKNOWN")


def test_recurring_event_key_survives_move_and_link_breaks_time_tie():
    calendar = {"id": "a", "name": "Team A", "color": "#54667d", "timeZone": "Europe/Moscow"}
    raw = {
        "id": "instance",
        "recurringEventId": "series",
        "originalStartTime": {"dateTime": "2026-11-28T15:00:00+03:00"},
        "start": {"dateTime": "2026-11-28T16:00:00+03:00"},
        "end": {"dateTime": "2026-11-28T17:00:00+03:00"},
        "hangoutLink": "https://meet.google.com/abc-defg-hij",
        "summary": "Moved event",
    }
    event = google_event("google-account-one", calendar, raw)
    moved = google_event(
        "google-account-one",
        calendar,
        {
            **raw,
            "start": {"dateTime": "2026-11-28T16:30:00+03:00"},
        },
    )
    other = google_event(
        "google-account-two", calendar, {**raw, "hangoutLink": "https://zoom.us/j/1"}
    )
    assert event["id"] == moved["id"]
    assert event["start"] != moved["start"]
    assert event["id"] != other["id"]
    job = {"started": event["start"], "ended": event["end"]}
    picked = candidates(job, [other, event], raw["hangoutLink"] + "?authuser=1")
    assert [item["id"] for item in picked] == [event["id"], other["id"]]


@pytest.mark.parametrize("fields, expected", [
    ({"location": "https://telemost.yandex.ru/j/123456789"}, "https://telemost.yandex.ru/j/123456789"),
    ({
        "conferenceData": {"entryPoints": [
            {"entryPointType": "phone", "uri": "tel:+10000000000"},
            {"entryPointType": "video", "uri": "https://meet.google.com/abc-defg-hij"},
        ]},
        "location": "https://telemost.yandex.ru/j/123456789",
    }, "https://meet.google.com/abc-defg-hij"),
    ({"description": '<a href="https://meet.google.com/abc-defg-hij?a=1&amp;b=2">Join</a>'},
     "https://meet.google.com/abc-defg-hij?a=1&b=2"),
    ({"location": "https://meet.google.com.example.test/abc-defg-hij"}, ""),
])
def test_google_event_uses_a_real_conference_address(fields, expected):
    calendar = {"id": "a", "name": "Work", "color": "#54667d"}
    event = google_event("account", calendar, {
        "id": "event",
        "start": {"dateTime": "2026-12-02T11:00:00+03:00"},
        "end": {"dateTime": "2026-12-02T12:00:00+03:00"},
        "htmlLink": "https://calendar.google.com/calendar/event?eid=example",
        **fields,
    })
    assert event["meeting_url"] == expected
    assert event["url"] == "https://calendar.google.com/calendar/event?eid=example"
    assert event["links"][:1] == ([expected] if expected else [])


def test_obs_duplicate_stop_inserts_one_inbox_item(archive, tmp_path):
    store, jobs, emitted = archive
    fixture = tmp_path / "capture.mkv"
    fixture.write_bytes(b"recorded")
    obs = OBS(store.settings, lambda: "", jobs.obs_finished, store.save_settings)
    begin = {
        "op": 5,
        "d": {
            "eventType": "RecordStateChanged",
            "eventData": {
                "outputState": "OBS_WEBSOCKET_OUTPUT_STARTED",
            },
        },
    }
    stop = {
        "op": 5,
        "d": {
            "eventType": "RecordStateChanged",
            "eventData": {
                "outputState": "OBS_WEBSOCKET_OUTPUT_STOPPED",
                "outputPath": str(fixture),
            },
        },
    }
    obs._message(begin)
    assert obs.recording
    obs._message(stop)
    obs._message(stop)
    assert not obs.recording
    assert [(row["state"], Path(row["source"])) for row in store.jobs()] == [
        ("queued", fixture.resolve())
    ]
    assert [name for name, _ in emitted] == ["recorded"]


def test_obs_start_acknowledgement_requires_active_recording(monkeypatch):
    obs = OBS(lambda: {}, lambda: "", lambda *_: None, lambda *_: None)
    obs.ready.set()
    clock = iter([0, 1, 6])
    commands = []

    def request(name):
        commands.append(name)
        return {"outputActive": False}

    monkeypatch.setattr(obs, "request", request)
    monkeypatch.setattr(obs_module, "monotonic", lambda: next(clock))
    monkeypatch.setattr(obs_module, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="OBS did not start recording"):
        obs.begin(origin="Slack")
    assert commands == ["GetRecordStatus", "StartRecord", "GetRecordStatus"]
    assert obs.mode == "obs"


def test_retry_resume_archive_and_transcript_speaker_edits(archive, tmp_path, monkeypatch):
    store, jobs, emitted = archive
    media = tmp_path / "audio.wav"
    media.write_bytes(b"test audio")
    job = jobs.import_media(str(media))
    job_id = job["id"]
    jobs.queue(job_id, {"title": "Команда Б", "diarize": False})
    assert store.claim()["id"] == job_id
    assert store.claim() is None
    store.patch(job_id, worker_pid=None)
    store.recover()
    claimed = store.claim()
    assert claimed["id"] == job_id

    def fake_extract(source, target, *, track):
        assert Path(source).read_bytes() == b"test audio"
        target.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(target), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x00\x10" * (16000 * 11))

    def fake_inference(audio, *, model_name, quantization, progress, audio_progress):
        audio_progress(6)
        progress(0.5, "recognizing")
        assert store.job(job_id)["audio_processed"] == 6
        assert store.job(job_id)["audio_duration"] == 11
        audio_progress(11)
        return Transcript(
            str(audio),
            "ru",
            11,
            model_name,
            [
                Segment(0, 2, "Первая фраза", "SPEAKER_01"),
                Segment(4, 6, "Вторая фраза", "SPEAKER_00"),
                Segment(8, 11, "Третья фраза", "SPEAKER_01"),
            ],
        )

    monkeypatch.setattr("local_whisper_studio.desktop.jobs.extract_audio_16k_mono", fake_extract)
    monkeypatch.setattr("local_whisper_studio.desktop.jobs.transcribe_audio", fake_inference)
    jobs._process(claimed)
    result = store.job(job_id)
    assert result["state"] == "ready"
    assert Path(result["source"]) == media
    assert Path(result["result"]).name == "Команда Б.md"
    assert media.read_bytes() == b"test audio"
    assert [entry["stage"] for name, entry in emitted if name == "jobStage"] == [
        "extract",
        "transcribe",
        "export",
    ]
    assert emitted[-1] == ("transcribed", {"id": job_id, "review": False, "summarize": False})

    moved_dir = tmp_path / "moved-transcripts"
    moved_dir.mkdir()
    moved = moved_dir / "moved-transcript.md"
    Path(result["result"]).replace(moved)
    store.patch(job_id, result=str(moved))

    jobs.name_speakers(job_id, {"SPEAKER_01": "Анна"}, {"2": "Олег"})
    exported = json.loads(Path(result["result"]).with_suffix(".json").read_text(encoding="utf-8"))
    assert [segment["speaker"] for segment in exported["segments"]] == [
        "Анна",
        "SPEAKER_00",
        "Олег",
    ]
    assert [segment["text"] for segment in exported["segments"]] == [
        "Первая фраза",
        "Вторая фраза",
        "Третья фраза",
    ]
    assert "Анна" in moved.read_text(encoding="utf-8")
    assert "Олег" in moved.read_text(encoding="utf-8")
    assert store.job(job_id)["result"] == str(moved)
    assert store.job(job_id)["names"] == {"SPEAKER_01": "Анна"}
    assert store.job(job_id)["overrides"] == {"2": "Олег"}
    assert find_transcripts(store.path, "Команда")[0]["path"] == str(moved)
    assert find_transcripts(store.path, "другая") == []

    jobs.edit_transcript_line(job_id, 1, 4, 6, text="Исправленная фраза", speaker_id="SPEAKER_01")
    jobs.name_speakers(job_id, {"SPEAKER_01": "Мария"}, {"2": "Олег"})
    segments = jobs.transcript(job_id)["segments"]
    assert [line["speaker"] for line in segments] == ["Мария", "Мария", "Олег"]
    assert [line["text"] for line in segments] == [
        "Первая фраза", "Исправленная фраза", "Третья фраза",
    ]
    assert segments[1]["speaker_id"] == "SPEAKER_00"
    assert "Исправленная фраза" in moved.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        jobs.edit_transcript_line(job_id, 1, 8, 11, text="Wrong segment")
    assert "Wrong segment" not in moved.read_text(encoding="utf-8")


@pytest.mark.parametrize("silent", [True, False])
def test_no_speech_never_creates_a_finished_transcript(archive, tmp_path, monkeypatch, silent):
    store, jobs, emitted = archive
    source = tmp_path / "test.wav"
    source.write_bytes(b"fixture")
    job = jobs.import_media(str(source))
    base = jobs.paths.outputs_dir / job["id"]
    base.mkdir()
    (base / "speech.json").write_text('{"segments": [], "duration": 1}', encoding="utf-8")
    store.patch(job["id"], state="ready")
    jobs.queue(job["id"])
    recognition = []

    def fake_extract(source, target, *, track, seconds=None):
        assert seconds in (None, 30)
        with wave.open(str(target), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes((b"\x00\x00" if silent else b"\x00\x10") * 16000)

    def fake_inference(audio, **kwargs):
        recognition.append(audio)
        return Transcript(str(audio), "ru", 1, kwargs["model_name"], [])

    monkeypatch.setattr("local_whisper_studio.desktop.jobs.extract_audio_16k_mono", fake_extract)
    monkeypatch.setattr("local_whisper_studio.desktop.jobs.transcribe_audio", fake_inference)
    assert jobs.preview(job["id"])["running"] is True
    preview = {"running": True}
    for _ in range(100):
        if not preview.get("running"):
            break
        import time
        time.sleep(0.01)
        preview = jobs.preview(job["id"])
    assert preview == {"audible": not silent, "running": False}
    with pytest.raises(ValueError, match="track is silent" if silent else "No speech detected"):
        jobs._process(store.claim())
    assert bool(recognition) is not silent
    assert store.job(job["id"])["result"] is None
    assert all(name == "jobStage" for name, _ in emitted)


def test_drive_reuses_preallocated_id_and_verifies_folder_and_checksum(
    archive, tmp_path, monkeypatch
):
    store, _, _ = archive
    source = tmp_path / "meeting.mkv"
    source.write_bytes(b"local video")
    need = {
        "id": "upload",
        "digest": md5_file(source),
        "size": source.stat().st_size,
        "account": "work",
        "file_id": "previously-generated-id",
    }
    store.put("uploads", need)
    engine = google.Google(store, lambda *_: None)
    engine.session["work"] = ("fixture-token", float("inf"))
    monkeypatch.setattr(google, "remove_secret", lambda _: None)
    calls = []
    remote = dict(
        id=need["file_id"],
        parents=["folder-ok"],
        size=str(need["size"]),
        md5Checksum=need["digest"],
    )

    def fake_request(url, **args):
        calls.append((url, args))
        return 200, {}, remote

    monkeypatch.setattr(google, "request", fake_request)
    target = {"account": "work", "folder": "folder-ok"}
    assert engine.upload(source, target, "upload", lambda _: None, name=source.name) == remote
    assert len(calls) == 1
    assert calls[0][0].split("?")[0].endswith("/files/previously-generated-id")
    remote["parents"] = ["other-workspace"]
    with pytest.raises(RuntimeError, match="folder or contents"):
        engine.upload(source, target, "upload", lambda _: None, name=source.name)
    assert source.read_bytes() == b"local video"


def test_drive_requires_confirmation_for_other_accounts_and_keeps_legacy_original(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    store = studio.store
    source = tmp_path / "archive.mkv"
    source.write_bytes(b"legacy recording")
    started, ended = "2026-11-28T13:00:00Z", "2026-11-28T14:00:00Z"
    store.sync_events(
        "work",
        "primary",
        started,
        ended,
        [
            {
                "id": "event",
                "account": "work",
                "start": started,
                "end": ended,
            }
        ],
    )
    store.add_job(
        id="recording",
        title="Legacy recording",
        source=str(source),
        started=started,
        ended=ended,
        event_key="event",
        state="ready",
        origin="history",
    )
    store.put(
        "destinations",
        {
            "id": "drive",
            "type": "drive",
            "kind": "video",
            "account": "personal",
        },
    )
    with pytest.raises(ValueError, match="Confirm the destination account"):
        studio.export("recording", "drive")
    with pytest.raises(ValueError, match="Cleanup is available"):
        studio.export("recording", "drive", remove_video=True, allow_cross_account=True)
    assert source.read_bytes() == b"legacy recording"


def test_detector_already_running_obs_is_never_stopped():
    class ExistingOBS:
        def begin(self, origin, url):
            self.begun = (origin, url)
            return False

        def stop(self, automatic):
            pytest.fail("A recording started manually must survive the call")

    existing = ExistingOBS()
    changes = []
    detection = Detection(
        lambda: {"capture_backend": "obs"}, existing, lambda *row: changes.append(row)
    )
    detection._sample("Slack", True, 1, "auto", "")
    detection._sample("Slack", True, 6, "auto", "")
    detection._sample("Slack", False, 7, "auto", "")
    detection._sample("Slack", False, 20, "auto", "")
    assert existing.begun == ("Slack", "")
    assert [payload["review"] for _, payload in changes] == [True, False]
    assert not call_controls(["Join Huddle", "Mute microphone"], "Slack")
    assert call_controls(["Leave Huddle", "Mute microphone"], "Slack")


def test_obs_host_supports_ipv4_ipv6_and_localhost():
    assert obs_host(" 192.168.1.44 ") == "192.168.1.44"
    assert obs_endpoint(obs_host("[2001:db8::1]"), 4455) == "ws://[2001:db8::1]:4455"
    assert local_obs("127.0.0.1")
    assert not local_obs("192.168.1.44")
    with pytest.raises(ValueError, match="host name or IP"):
        obs_host("ws://other:4455")


def test_native_capture_publishes_one_managed_job(archive):
    store, jobs, emitted = archive
    id = "a" * 32
    folder = jobs.paths.recordings_dir / id
    folder.mkdir(parents=True)
    (folder / "capture.json").write_text(
        json.dumps({"mode": "microphone", "started": "2025-01-01T08:00:00Z"}),
        encoding="utf8",
    )
    assert not store.jobs()
    audio = folder / "source.webm"
    audio.write_bytes(b"captured audio")
    job = jobs.native_finished(id)
    assert job["origin"] == "native" and Path(job["source"]).name == "Microphone recording.webm"
    assert Path(job["source"]).read_bytes() == b"captured audio"
    assert not audio.exists()
    assert job["state"] == "queued"
    assert jobs.native_finished(id) == job
    assert len(emitted) == 1 and emitted[0][0] == "recorded"


def test_google_poll_rotates_calendars_and_preserves_imported_zone(archive, monkeypatch):
    store, _, events = archive
    calendar_a = {
        "id": "daily",
        "account": "account-a",
        "timeZone": "Europe/Moscow",
        "name": "Daily",
        "color": "#4667ab",
    }
    calendar_b = {
        "id": "team",
        "account": "account-b",
        "timeZone": "America/New_York",
        "name": "Team",
        "color": "#4667ab",
    }
    store.sync_calendars("account-a", [calendar_a])
    store.sync_calendars("account-b", [calendar_b])
    client = google.Google(store, lambda *args: events.append(args))
    client.visible_range = ("2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00")
    refreshed = []

    def pages(url, params, key, token):
        calendar = url.split("/")[-2]
        refreshed.append((calendar, token, params["timeMin"], params["timeMax"]))
        return [
            {
                "id": calendar,
                "summary": f"Meeting {len(refreshed)}",
                "start": {"dateTime": "2026-01-14T10:00:00"},
                "end": {"dateTime": "2026-01-14T11:00:00"},
            }
        ]

    monkeypatch.setattr(client, "access", lambda account: account)
    monkeypatch.setattr(client, "pages", pages)
    for _ in range(3):
        client.poll()
    assert refreshed == [
        ("daily", "account-a", *client.visible_range),
        ("team", "account-b", *client.visible_range),
        ("daily", "account-a", *client.visible_range),
    ]
    rows = {row["calendar"]: row for row in store.records("events")}
    assert rows["daily"]["start"] == "2026-01-14T07:00:00+00:00"
    assert rows["daily"]["title"] == "Meeting 3"
    assert rows["team"]["start"] == "2026-01-14T15:00:00+00:00"
    assert rows["team"]["title"] == "Meeting 2"
    synced = {row["id"]: row["last_synced_at"] for row in store.records("calendars")}
    store.sync_calendars("account-a", [calendar_a])
    def offline(_):
        raise URLError("offline")

    monkeypatch.setattr(client, "access", offline)
    client.poll()
    team = next(row for row in store.records("calendars") if row["id"] == "team")
    daily = next(row for row in store.records("calendars") if row["id"] == "daily")
    assert daily["last_synced_at"] == synced["daily"]
    assert team["last_synced_at"] == synced["team"]
    assert team["sync_error"] == "network"
    store.save_settings({"calendar_poll": False})
    client.poll()
    assert len(refreshed) == 3


def test_google_reconnect_uses_original_client_and_clears_expiration(archive, monkeypatch):
    store, _, _ = archive
    email = "person@example.test"
    store.put("accounts", {"id": "target", "email": email, "full_drive": True})
    keys = {"google:target": json.dumps({"client_id": "original", "refresh_token": "old"})}
    completed = Event()
    syncs = []
    client = google.Google(store, lambda event, _: completed.set() if event == "account" else None)
    monkeypatch.setattr(google, "secret", lambda key: keys.get(key, ""))
    monkeypatch.setattr(google, "save_secret", keys.__setitem__)
    monkeypatch.setattr(client, "sync", lambda: syncs.append(True))

    def token(values):
        if values["grant_type"] == "refresh_token":
            raise google.GoogleError(400, "invalid_grant", "invalid_grant")
        assert values["client_id"] == "original"
        return {"access_token": "new", "refresh_token": "replacement"}

    monkeypatch.setattr(google, "request_token", token)
    profile = {"sub": "target", "email": email}
    monkeypatch.setattr(google, "request", lambda *_, **__: (200, {}, profile))
    with pytest.raises(google.GoogleSignInRequired):
        client.access("target")
    assert Store(store.path).record("accounts", "target")["needs_sign_in"]

    query = parse_qs(urlsplit(client.authorize(account="target")).query)
    assert query["client_id"] == ["original"]
    assert query["login_hint"] == [email]
    assert "https://www.googleapis.com/auth/drive" in query["scope"][0].split()
    parameters = urlencode({"state": query["state"][0], "code": "test"})
    with urlopen(query["redirect_uri"][0] + "?" + parameters, timeout=3) as response:
        assert response.status == 200
    assert completed.wait(3)
    assert "needs_sign_in" not in store.record("accounts", "target")
    assert client.access("target") == "new"
    assert syncs == [True]


def test_obs_test_explains_missing_websocket_server(monkeypatch):
    def refused(*_):
        raise ConnectionRefusedError

    monkeypatch.setattr(obs_module, "connect_obs", refused)
    with pytest.raises(RuntimeError, match="No WebSocket server is listening at 127.0.0.1:4455"):
        OBS.test("127.0.0.1", 4455, "")


def test_google_oauth_file_is_copied_and_invalid_replacement_keeps_the_client(archive, tmp_path):
    store, _, _ = archive
    client = google.Google(store, lambda *_: None)
    selected = tmp_path / "test-client.json"
    original = b'{"installed":{"client_id":"first","client_secret":"example"}}\n'
    selected.write_bytes(original)
    client.set_oauth_client(str(selected))
    assert client.client_path.read_bytes() == original
    selected.write_text('{"web":{"client_id":"wrong-type"}}', encoding="utf-8")
    with pytest.raises(ValueError, match="Desktop app"):
        client.set_oauth_client(str(selected))
    assert client.default_client()["client_id"] == "first"

    selected.write_text('{"installed":{"client_id":"second"}}', encoding="utf-8")
    client.set_oauth_client(str(selected))
    assert google.Google(store, lambda *_: None).default_client()["client_id"] == "second"


def test_meeting_files_are_suggested_attached_and_imported(archive, tmp_path):
    _, jobs, _ = archive
    paths = jobs.paths
    studio = Studio(paths.data_dir, lambda *_: None)
    studio.jobs.paths = paths
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    event = {
        "id": "meeting", "start": start, "end": end, "all_day": False, "title": "Planning",
        "description": "Notes", "attendees": ["Participant"],
        "meeting_url": "https://example.test/meeting",
    }
    studio.store.sync_events("account", "calendar", start, end, [event])
    folder = tmp_path / "meeting-files"
    folder.mkdir()
    recording, transcript, unrelated = folder / "clip.wav", folder / "notes.md", folder / "old.txt"
    for file in (recording, transcript, unrelated):
        file.write_bytes(b"fixture")
    when = datetime(2026, 1, 14, 10, 58, tzinfo=UTC).timestamp()
    for file in (recording, transcript):
        os.utime(file, (when, when))
    os.utime(unrelated, (when - 86400, when - 86400))
    studio.preferences({"meeting_files_dir": str(folder)})
    results = studio.dispatch("suggestMeetingFiles", {"id": "meeting"})
    assert {item["name"]: item["kind"] for item in results} == {
        "clip.wav": "media", "notes.md": "transcript",
    }
    studio.dispatch("attachMeetingFile", {"id": "meeting", "path": str(transcript)})
    assert studio.meeting_file_path("meeting") == str(transcript)
    with pytest.raises(ValueError, match="HTTPS"):
        studio.attach_meeting_file("meeting", url="file:///somewhere.txt")
    assert studio.meeting_file("meeting")["name"] == "notes.md"
    job = studio.dispatch("importMedia", {"media": str(recording), "event": "meeting"})
    assert (job["event_key"], job["title"], job["attendees"]) == (
        "meeting", "Planning", ["Participant"],
    )
    assert Path(job["source"]) == recording.resolve()


def test_remove_transcript_stages_only_generated_files_and_keeps_recording(archive):
    store, jobs, _ = archive
    id = "8" * 32
    source = jobs.paths.recordings_dir / "recording.wav"
    source.write_bytes(b"recording")
    output = jobs.paths.outputs_dir / id
    output.mkdir()
    result = output / "Summary.md"
    for file in (result, output / "speech.json", output / "segments.csv", output / "private.md"):
        file.write_text(file.name, encoding="utf-8")
    store.add_job(
        id=id, source=str(source), title="Summary", started="2026-11-28T10:00:00+00:00",
        ended=None, origin="file", result=str(result), state="ready",
    )
    staged = Path(jobs.remove_transcript(id))
    assert {file.name for file in staged.iterdir()} == {"Summary.md", "speech.json", "segments.csv"}
    assert source.is_file() and (output / "private.md").is_file()
    assert store.job(id)["state"] == "inbox"
    assert store.job(id)["result"] is None
    assert not find_transcripts(store.path)


def test_submit_transcription_validates_fields_and_preserves_event_tags(archive, tmp_path):
    _, jobs, _ = archive
    studio = Studio(jobs.paths.data_dir, lambda *_: None)
    studio.jobs.paths = jobs.paths
    start = "2026-11-28T10:00:00+00:00"
    end = "2026-11-28T11:00:00+00:00"
    event = dict(id="event", title="Original", attendees=["A"], description="Notes",
                 start=start, end=end, meeting_url="https://example.test")
    studio.store.sync_events("a", "b", start, end, [event])
    tags = studio.update_event_tags("event", [" Design ", "design", "Week 1"])
    assert tags == ["Design", "Week 1"]
    studio.store.sync_events("a", "b", start, end, [{**event, "title": "New event title"}])
    assert studio.store.event_tags()["event"] == ["Design", "Week 1"]
    media = tmp_path / "recording.vav"
    media.write_bytes(b"fixture")
    with pytest.raises(ValueError, match="audio track"):
        studio.submit_transcription(str(media), {"track": 99})
    assert studio.store.jobs() == []
    result = studio.submit_transcription(str(media), {
        "event_key": "event", "title": "Override", "diarize": False, "track": 1,
    })
    job = studio.store.job(result["id"])
    assert (job["state"], job["title"], job["attendees"], job["diarize"], job["track"]) == (
        "queued", "Override", ["A"], 0, 1,
    )


def write_test_wav(path: Path, seconds: float = 1) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x00\x10" * int(16000 * seconds))


def test_batch_import_is_idempotent_and_partial_failure_is_isolated(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    first, second = tmp_path / "first.wav", tmp_path / "second.wav"
    write_test_wav(first)
    write_test_wav(second, 2)
    missing = tmp_path / "missing.wav"
    batch = studio.submit_transcription_batch([str(first), str(missing), str(second)], {})
    assert len(batch["results"]) == 3
    assert batch["results"][1]["error"]
    ids = [row.get("id") for row in batch["results"] if row.get("id")]
    assert len(ids) == 2
    repeat = studio.submit_transcription_batch([str(first), str(second)], {})
    assert [row.get("id") for row in repeat["results"]] == ids
    assert len(studio.store.jobs()) == 2
    status = studio.batch_status(batch["batch_id"])
    assert {row["id"] for row in status["jobs"]} == set(ids)
    assert {row["kind"] for row in status["tasks"]} >= {"transcription"}



def wait_signature(source):
    stat = source.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}"


def test_track_previews_are_cached_separately(archive, tmp_path, monkeypatch):
    store, jobs, _ = archive
    source = tmp_path / "multi-track.mp4"
    source.write_bytes(b"fixture")
    job = jobs.import_media(str(source))
    calls = []

    def fake_extract(source, target, *, track, seconds=None):
        calls.append(track)
        with wave.open(str(target), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\x00" * 16000)

    def wait(track):
        preview = {"running": True}
        for _ in range(100):
            if not preview.get("running"):
                break
            import time
            time.sleep(0.01)
            preview = jobs.preview(job["id"], track)
        return preview

    monkeypatch.setattr("local_whisper_studio.desktop.jobs.extract_audio_16k_mono", fake_extract)
    assert jobs.preview(job["id"], 0)["running"] is True
    assert wait(0) == {"audible": True, "running": False}
    assert jobs.preview(job["id"], 1)["running"] is True
    assert wait(1)["audible"] is True
    folder = jobs.paths.recordings_dir / job["id"]
    assert (folder / "preview-track-0.wav").is_file()
    assert (folder / "preview-track-1.wav").is_file()
    assert calls == [0, 1]
    assert wait(0)["audible"] is True
    assert calls == [0, 1]


def test_legacy_job_without_fingerprint_is_matched_by_size_and_hash(archive, tmp_path):
    store, jobs, _ = archive
    legacy = tmp_path / "legacy.wav"
    candidate = tmp_path / "candidate.wav"
    write_test_wav(legacy)
    write_test_wav(candidate)
    legacy_id = "a" * 32
    store.add_job(
        id=legacy_id, source=str(legacy), title="Legacy", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:00:01+00:00", origin="file",
    )
    found, created = jobs.import_media_once(str(candidate))
    assert not created and found["id"] == legacy_id
    assert store.job(legacy_id)["fingerprint"] == found["fingerprint"]
    assert len(store.jobs()) == 1


def test_same_media_is_recognized_after_rename_and_source_can_be_relocated(archive, tmp_path):
    store, jobs, _ = archive
    source = tmp_path / "original.wav"
    write_test_wav(source)
    job = jobs.import_media(str(source))
    renamed = tmp_path / "renamed.wav"
    source.rename(renamed)
    again, created = jobs.import_media_once(str(renamed))
    assert not created and again["id"] == job["id"]
    moved = tmp_path / "folder" / "elsewhere.wav"
    moved.parent.mkdir()
    renamed.rename(moved)
    assert jobs.import_media(str(moved))["id"] == job["id"]
    other = tmp_path / "other.wav"
    write_test_wav(other, 2)
    store.patch(job["id"], state="failed", error="missing")
    with pytest.raises(ValueError, match="same recording"):
        jobs.locate_source(job["id"], str(other))
    other.unlink()
    moved.rename(other)
    located = jobs.locate_source(job["id"], str(other))
    assert located["source"] == str(other) and located["error"] is None


def test_diarization_failure_keeps_transcript_and_retry(
    archive, tmp_path, monkeypatch
):
    store, jobs, _ = archive
    source = tmp_path / "speech.wav"
    write_test_wav(source)
    job = jobs.import_media(str(source))
    jobs.queue(job["id"], {"diarize": True, "title": "Diarization"})
    claimed = store.claim()

    def fake_extract(source, target, *, track):
        target.parent.mkdir(parents=True, exist_ok=True)
        write_test_wav(target)

    monkeypatch.setattr("local_whisper_studio.desktop.jobs.extract_audio_16k_mono", fake_extract)
    monkeypatch.setattr(
        "local_whisper_studio.desktop.jobs.transcribe_audio",
        lambda audio, **_: Transcript(
            str(audio), "ru", 1, "test", [Segment(0, 1, "text", "SPEAKER_00")]
        ),
    )
    jobs._process(claimed)
    ready = store.job(job["id"])
    assert ready["state"] == "ready" and ready["diarization_state"] == "queued"
    assert Path(ready["result"]).is_file()

    def broken_diarization(*_, **__):
        raise RuntimeError("diarization broke")

    monkeypatch.setattr(
        "local_whisper_studio.desktop.jobs.run_diarization_process", broken_diarization
    )
    jobs._diarize(store.claim_diarization())
    failed = store.job(job["id"])
    assert failed["state"] == "ready"
    assert failed["diarization_state"] == "failed"
    assert "diarization broke" in failed["diarization_error"]
    assert Path(failed["result"]).is_file()
    jobs.rediarize(job["id"])
    assert store.job(job["id"])["diarization_state"] == "queued"


def test_diarization_worker_writes_atomic_transcript_and_progress(tmp_path, monkeypatch, capsys):
    from local_whisper_studio.desktop import diarization_runner
    from local_whisper_studio.storage import transcript_from_dict, transcript_to_dict

    audio = tmp_path / "audio.wav"
    speech = tmp_path / "speech.json"
    output = tmp_path / "diarized.json"
    transcript = Transcript(str(audio), "ru", 1, "test", [Segment(0, 1, "text", "SPEAKER_00")])
    speech.write_text(json.dumps(transcript_to_dict(transcript)), encoding="utf-8")

    def fake_diarization(segments, audio_path, *, num_speakers, progress):
        assert audio_path == audio and num_speakers == 2
        progress(0.4, "half")
        progress(0.4, "half again")
        progress(1, "done")
        for segment in segments:
            segment.speaker = "SPEAKER_01"

    monkeypatch.setattr(diarization_runner, "apply_diarization", fake_diarization)
    diarization_runner.run_diarization_worker(audio, speech, output, 2)
    result = transcript_from_dict(json.loads(output.read_text(encoding="utf-8")))
    assert result.segments[0].speaker == "SPEAKER_01"
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [row["progress"] for row in rows] == [0.4, 1]


def test_diarization_process_streams_progress_and_reports_stderr(tmp_path):
    from local_whisper_studio.desktop.diarization_runner import (
        diarization_command,
        run_diarization_process,
    )
    from local_whisper_studio.storage import transcript_to_dict

    data = tmp_path / "data"
    audio = tmp_path / "audio.wav"
    speech = tmp_path / "speech.json"
    output = tmp_path / "diarized.json"
    transcript = Transcript(str(audio), "ru", 1, "test", [Segment(0, 1, "text", "SPEAKER_00")])
    speech.write_text(json.dumps(transcript_to_dict(transcript)), encoding="utf-8")

    frozen = diarization_command(data, audio, speech, output, 2, executable="engine", frozen=True)
    source = diarization_command(data, audio, speech, output, 2, executable="python", frozen=False)
    assert frozen[:2] == ["engine", "--data"]
    assert source[:3] == ["python", "-m", "local_whisper_studio.desktop.worker"]

    class FakeProcess:
        def __init__(self, code=0):
            self.stdout = io.StringIO('noise\n{"progress": 0.5}\n{"progress": 1}\n')
            self.code = code
            self.killed = False

        def wait(self, timeout=None):
            return self.code

        def kill(self):
            self.killed = True

    popen_options = []

    def successful_popen(*_, **kwargs):
        popen_options.append(kwargs)
        output.write_text(speech.read_text(encoding="utf-8"), encoding="utf-8")
        return FakeProcess()

    values = []
    started = []
    run_diarization_process(
        data, audio, speech, output, 2, values.append,
        popen=successful_popen, on_start=started.append,
    )
    assert values == [0.5, 1.0] and len(started) == 1 and output.is_file()
    assert "creationflags" in popen_options[0]

    def failing_popen(*_, **kwargs):
        kwargs["stderr"].write(b"worker broke")
        return FakeProcess(2)

    output.unlink()
    with pytest.raises(RuntimeError, match="worker broke"):
        run_diarization_process(data, audio, speech, output, 2, lambda _: None, popen=failing_popen)
    assert not output.exists()


def test_failed_tasks_can_be_deleted_without_touching_external_source(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    source = tmp_path / "external.wav"
    write_test_wav(source)
    job_id = "d" * 32
    studio.store.add_job(
        id=job_id, source=str(source), title="Broken", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:00:01+00:00", origin="file",
    )
    studio.store.patch(job_id, state="failed", error="broken")
    managed = [studio.jobs.paths.outputs_dir / job_id, studio.jobs.paths.recordings_dir / job_id]
    for folder in managed:
        folder.mkdir(parents=True)
        (folder / "artifact").write_text("artifact", encoding="utf-8")
    result = studio.delete_task(job_id + ":transcription")
    assert result["cleared"] == "transcription"
    assert not [row for row in studio.store.jobs() if row["id"] == job_id]
    assert source.is_file()
    staged = Path(result["staged"])
    assert (staged / "outputs" / "artifact").is_file()
    assert (staged / "recordings" / "artifact").is_file()


def test_failed_summary_and_diarization_tasks_can_be_cleared(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    job_id = "e" * 32
    output = studio.jobs.paths.outputs_dir / job_id
    output.mkdir(parents=True)
    transcript = output / "transcript.md"
    transcript.write_text("# Transcript\n", encoding="utf-8")
    source = tmp_path / "source.wav"
    write_test_wav(source)
    studio.store.add_job(
        id=job_id, source=str(source), title="Ready", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:00:01+00:00", origin="file", state="ready", result=str(transcript),
        stem="transcript",
    )
    studio.store.patch_diarization(
        job_id, expected="off", diarization_state="failed", diarization_error="broken"
    )
    cleared = studio.delete_task(job_id + ":transcription")
    assert cleared["cleared"] == "diarization"
    assert studio.store.job(job_id)["diarization_state"] == "off"

    summary = output / "meeting-summary.md"
    summary.write_text("# Summary\n", encoding="utf-8")
    studio.store.put("meeting_summaries", {
        "id": job_id, "status": "failed", "path": str(summary), "error": "agent broke",
        "updated_at": "2025-01-01T10:02:00+00:00",
    })
    deleted = studio.delete_task(job_id + ":summary")
    assert deleted["cleared"] == "summary"
    assert not summary.exists()
    with pytest.raises(ValueError):
        studio.store.record("meeting_summaries", job_id)



def test_model_catalog_and_task_rows_include_diarization(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    roles = {row["id"]: row["role"] for row in studio.jobs.catalog()}
    assert roles["sherpa-onnx-pyannote-segmentation-3-0"] == "segmentation"
    assert roles["wespeaker_en_voxceleb_resnet34_LM.onnx"] == "embedding"
    source = tmp_path / "source.wav"
    write_test_wav(source)
    job_id = "f" * 32
    studio.store.add_job(
        id=job_id, source=str(source), title="Task", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:00:01+00:00", origin="file", state="ready", result="x.md",
    )
    studio.store.patch_diarization(
        job_id, expected="off", diarization_state="running", diarization_progress=0.42
    )
    rows = studio.snapshot()["tasks"]
    transcription = next(row for row in rows if row["kind"] == "transcription")
    assert transcription["diarization_state"] == "running"
    assert transcription["diarization_progress"] == 0.42



def test_local_export_moves_materials_and_materials_reports_full_paths(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    studio.paths.ensure()
    job_id = "7" * 32
    video = tmp_path / "meeting.mp4"
    video.write_bytes(b"video")
    output = studio.paths.outputs_dir / job_id
    output.mkdir(parents=True)
    (output / "speech.json").write_text('{"segments": [], "duration": 1}', encoding="utf-8")
    transcript = output / "meeting.md"
    transcript.write_text("# Transcript\n", encoding="utf-8")
    summary = output / "meeting-summary.md"
    summary.write_text("# Summary\n", encoding="utf-8")
    studio.store.add_job(
        id=job_id, source=str(video), title="Meeting", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:10:00+00:00", origin="file", state="ready",
        result=str(transcript), stem="meeting",
    )
    studio.store.put("meeting_summaries", {
        "id": job_id, "status": "ready", "path": str(summary),
        "updated_at": "2025-01-01T10:11:00+00:00",
    })
    destinations = {}
    for kind in ("video", "transcript", "summary"):
        folder = tmp_path / kind
        folder.mkdir()
        destinations[kind] = studio._local_folder(str(folder), kind)["id"]
        studio.export(job_id, destinations[kind])
    for _ in range(100):
        if not studio.export_progress and not studio.uploading:
            break
        import time
        time.sleep(0.02)
    assert not video.exists() and not transcript.exists() and not summary.exists()
    assert (tmp_path / "video" / "Meeting.mp4").is_file()
    assert (tmp_path / "transcript" / "Meeting.md").is_file()
    assert (tmp_path / "summary" / "Meeting — Summary.md").is_file()
    assert Path(studio.store.job(job_id)["source"]) == tmp_path / "video" / "Meeting.mp4"
    assert Path(studio.store.job(job_id)["result"]) == (
        tmp_path / "transcript" / "Meeting.md"
    )
    assert Path(studio.store.record("meeting_summaries", job_id)["path"]) == (
        tmp_path / "summary" / "Meeting — Summary.md"
    )
    materials = studio.materials(job_id)
    assert materials["video_path"] == str((tmp_path / "video" / "Meeting.mp4").resolve())
    assert materials["transcript_path"] == str((tmp_path / "transcript" / "Meeting.md").resolve())
    assert materials["summary_path"] == str(
        (tmp_path / "summary" / "Meeting — Summary.md").resolve()
    )
    opened = studio.transcript(job_id)["job"]
    assert opened["video_path"] == materials["video_path"]
    assert opened["transcript_path"] == materials["transcript_path"]
    assert opened["summary_path"] == materials["summary_path"]


def test_rename_old_meeting_updates_managed_file_paths(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    id = "6" * 32
    started = "2025-01-01T10:00:00+00:00"
    recording = studio.paths.recordings_dir / id / "source.webm"
    transcript = studio.paths.outputs_dir / id / "old.md"
    summary = transcript.with_name("meeting-summary.md")
    recording.parent.mkdir(parents=True)
    transcript.parent.mkdir(parents=True)
    recording.write_bytes(b"recording")
    transcript.write_text("# Old transcript", encoding="utf-8")
    summary.write_text("# Old summary", encoding="utf-8")
    studio.store.add_job(id=id, source=str(recording), title="Old", started=started, ended=started,
                         origin="native", state="ready", result=str(transcript), stem="old")
    studio.store.put("meeting_summaries", {
        "id": id, "status": "ready", "path": str(summary), "updated_at": started,
    })
    collision = summary.with_name("Review QA — Summary.md")
    collision.write_text("Existing", encoding="utf-8")
    with pytest.raises(FileExistsError):
        studio.link_meeting(id, {"title": "Review: QA"})
    assert studio.store.job(id)["title"] == "Old"
    assert recording.exists() and transcript.exists() and summary.exists()
    assert collision.read_text(encoding="utf-8") == "Existing"

    collision.unlink()
    renamed = studio.link_meeting(id, {"title": "Review: QA"})
    assert Path(renamed["source"]).name == "Review QA.webm"
    assert Path(renamed["source"]).read_bytes() == b"recording"
    assert Path(renamed["result"]).name == "Review QA.md"
    assert Path(renamed["result"]).read_text(encoding="utf-8") == "# Old transcript"
    assert collision.read_text(encoding="utf-8") == "# Old summary"
    assert studio.store.record("meeting_summaries", id)["path"] == str(collision)
    assert not any(path.exists() for path in (recording, transcript, summary))



def test_live_snapshot_omits_heavy_calendar_events(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    studio.paths.ensure()
    studio.store.sync_events("account", "calendar", "2025-01-01", "2025-01-02", [{
        "id": "event", "account": "account", "calendar": "calendar", "calendar_name": "Calendar",
        "color": "", "title": "Meeting", "description": "", "attendees": [],
        "start": "2025-01-01T10:00:00+00:00", "end": "2025-01-01T11:00:00+00:00",
        "all_day": False, "start_date": None, "end_date": None, "url": "", "meeting_url": "",
    }])
    full = studio.snapshot()
    live = studio.live_snapshot()
    assert len(full["events"]) == 1
    assert live["events"] == []
    assert live["event_tags"] == {}
    assert live["jobs"] == full["jobs"]
    assert live["tasks"] == full["tasks"]


def test_restart_recovers_closed_capture_once_and_marks_unclosed_capture(archive):
    store, jobs, _ = archive
    complete = "b" * 32
    incomplete = "c" * 32
    for capture_id, name in ((complete, "source.webm"), (incomplete, "source.webm.part")):
        folder = jobs.paths.recordings_dir / capture_id
        folder.mkdir(parents=True)
        (folder / "capture.json").write_text(json.dumps({
            "mode": "microphone", "started": "2025-01-01T08:00:00Z",
        }), encoding="utf-8")
        (folder / name).write_bytes(b"capture")
    first = jobs.native_finished(complete)
    second = jobs.native_finished(complete)
    partial = jobs.native_interrupted(incomplete)
    assert first["id"] == second["id"] == complete
    assert len([row for row in store.jobs() if row["id"] == complete]) == 1
    assert first["capture_state"] == "complete" and first["state"] == "queued"
    assert partial["capture_state"] == "incomplete" and partial["state"] == "failed"
    assert partial["error"]


def test_obs_filename_timestamp_and_duration_define_recording_interval(tmp_path):
    from local_whisper_studio.desktop.calendar import infer_media_interval

    media = tmp_path / "2026-01-14 10-30-00.wav"
    write_test_wav(media, 2)
    start, end, dated = infer_media_interval(media, 2)
    assert dated
    expected = datetime(2026, 1, 14, 10, 30).astimezone(UTC).isoformat()
    assert start == expected
    delta = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    assert delta == __import__("datetime").timedelta(seconds=2)


def test_title_only_link_meeting_renames_without_requeueing(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    source = tmp_path / "capture.wav"
    source.write_bytes(b"capture")
    job_id = "a" * 32
    studio.store.add_job(
        id=job_id,
        title="Original title",
        source=str(source),
        started="2026-01-14T10:00:00+00:00",
        ended="2026-01-14T11:00:00+00:00",
        origin="file",
        state="failed",
        error="ffmpeg failed",
    )
    updated = studio.link_meeting(job_id, {"title": "Renamed recording"})
    assert updated["title"] == "Renamed recording"
    assert updated["state"] == "failed"
    assert updated["error"] == "ffmpeg failed"
    assert updated["event_key"] is None
    stored = studio.store.job(job_id)
    assert stored["title"] == "Renamed recording"
    assert stored["state"] == "failed"


def test_recording_tags_copy_from_meeting_edit_and_rename_globally(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    studio.store.sync_events("account", "calendar", start, end, [{
        "id": "event", "account": "account", "calendar": "calendar", "calendar_name": "Calendar",
        "color": "", "title": "Planning", "description": "", "attendees": [],
        "start": start, "end": end, "all_day": False, "start_date": None,
        "end_date": None, "url": "", "meeting_url": "",
    }])
    studio.update_event_tags("event", ["Release"])
    first, second = "a" * 32, "b" * 32
    for job_id, title in ((first, "First"), (second, "Second")):
        source = tmp_path / f"{title}.wav"
        source.write_bytes(b"capture")
        studio.store.add_job(
            id=job_id, title=title, source=str(source), started=start, ended=end,
            origin="file", state="inbox",
        )
    studio.link_meeting(first, {"event_key": "event"})
    assert studio.store.recording_tags()[first] == ["Release"]
    assert studio.update_recording_tags(first, ["release", "Offline", "Offline"]) == [
        "release", "Offline"
    ]
    studio.update_recording_tags(second, ["Release"])
    studio.set_tag_color("Release", "lilac")
    assert studio.snapshot()["tag_colors"] == {"Release": "lilac", "release": "lilac"}
    result = studio.rename_recording_tag("release", "Launch")
    assert result == {"tag": "Launch", "count": 2}
    tags = studio.store.recording_tags()
    assert tags[first] == ["Launch", "Offline"]
    assert tags[second] == ["Launch"]
    assert studio.store.event_tags()["event"] == ["Launch"]
    reopened = Studio(studio.paths.data_dir, lambda *_: None)
    assert reopened.snapshot()["tag_colors"] == {"Launch": "lilac"}
    assert studio.update_recording_tags(first, []) == []
    assert first not in studio.store.recording_tags()


def test_engine_recovery_keeps_live_owned_job_and_requeues_orphaned_job(tmp_path):
    import os

    from local_whisper_studio.desktop.store import Store

    store = Store(tmp_path / "studio.sqlite3")
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    for job_id in ("a" * 32, "b" * 32):
        source = tmp_path / f"{job_id}.wav"
        source.write_bytes(b"capture")
        store.add_job(
            id=job_id, title="Recording", source=str(source), started=start,
            ended=end, origin="file", state="queued",
        )
    live = store.claim()
    assert live["worker_pid"] == os.getpid()
    store.recover()
    assert store.job(live["id"])["state"] == "running"
    assert store.has_foreign_work() is False

    orphaned = "b" * 32
    store.patch(orphaned, state="running", worker_pid=None)
    store.recover()
    assert store.job(orphaned)["state"] == "queued"
    assert store.job(orphaned)["worker_pid"] is None
    assert store.has_active_work() is True


def test_recover_requeues_diarization_owned_by_an_exited_process(tmp_path):
    import subprocess
    import sys

    from local_whisper_studio.desktop.store import Store, pid_alive

    store = Store(tmp_path / "studio.sqlite3")
    job_id = "d" * 32
    store.add_job(
        id=job_id, source=str(tmp_path / "source.wav"), title="Recording",
        started="2026-01-14T10:00:00+00:00", ended=None, origin="file",
        state="ready", diarization_state="running", diarization_progress=0.36,
    )
    with subprocess.Popen([sys.executable, "-c", "pass"]) as prior_worker:
        assert prior_worker.wait(timeout=10) == 0
        assert not pid_alive(prior_worker.pid)
        store.patch(job_id, worker_pid=prior_worker.pid)
        store.recover()
        job = store.job(job_id)
        assert (job["state"], job["diarization_state"], job["diarization_progress"]) == (
            "ready", "queued", 0,
        )
        assert store.claim_diarization()["id"] == job_id


def test_engine_survives_stdin_eof_while_work_is_active(tmp_path):
    import os
    import subprocess
    import sys
    import time

    from local_whisper_studio.desktop.store import Store

    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    store = Store(tmp_path / "studio.sqlite3")
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    for job_id, state in (("a" * 32, "running"), ("b" * 32, "queued")):
        source = tmp_path / f"{job_id}.wav"
        source.write_bytes(b"capture")
        store.add_job(
            id=job_id, title="Recording", source=str(source), started=start,
            ended=end, origin="file", state=state,
        )
    store.patch("a" * 32, worker_pid=dummy.pid)
    env = os.environ.copy()
    source_root = str(Path(__file__).parents[1] / "src")
    env["PYTHONPATH"] = source_root + os.pathsep + env.get("PYTHONPATH", "")
    process = subprocess.Popen(
        [sys.executable, "-m", "local_whisper_studio.desktop", "--data", str(tmp_path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    try:
        assert process.stdin is not None
        process.stdin.close()
        time.sleep(1.5)
        code = process.poll()
        details = ""
        if code is not None and process.stderr is not None:
            details = process.stderr.read().decode("utf-8", "replace")
        assert code is None, details
    finally:
        process.kill()
        dummy.kill()
        process.wait()
        dummy.wait()
