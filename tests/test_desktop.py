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
        ("inbox", fixture.resolve())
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
    assert Path(result["source"]).name.endswith(" — Команда Б.wav")
    assert Path(result["result"]).name.endswith(" — Команда Б.md")
    assert media.read_bytes() == b"test audio"
    assert [entry["stage"] for name, entry in emitted if name == "jobStage"] == [
        "extract",
        "transcribe",
        "export",
    ]
    assert emitted[-1] == ("transcribed", {"id": job_id, "review": False})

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
    assert find_transcripts(store.path, "Команда")[0]["path"] == result["result"]
    assert find_transcripts(store.path, "другая") == []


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
    assert jobs.preview(job["id"]) == {"audible": not silent}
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
    assert job["origin"] == "native" and job["source"] == str(audio)
    assert job["state"] == "inbox"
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
    assert Path(job["source"]).is_relative_to(paths.recordings_dir)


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
