import io
import json
import os
import sys
import time
import wave
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import NAMESPACE_URL, uuid5

import pytest

from local_whisper_studio.desktop import google
from local_whisper_studio.desktop import obs as obs_module
from local_whisper_studio.desktop.calendar import (
    calendar_event,
    call_candidates,
    candidates,
    conference_reference,
    event_occurrences,
)
from local_whisper_studio.desktop.calendar_plugins import GOOGLE_PLUGIN, CalendarPluginManifest
from local_whisper_studio.desktop.calendar_sync import CalendarSync
from local_whisper_studio.desktop.detection import Detection, call_controls
from local_whisper_studio.desktop.jobs import Jobs
from local_whisper_studio.desktop.mcp_tools import find_transcripts
from local_whisper_studio.desktop.media_files import md5_file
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
    jobs = Jobs(store, paths, lambda *row: emitted.append(row))
    yield store, jobs, emitted
    jobs.close()
    if jobs.thread.ident is not None:
        jobs.thread.join(timeout=30)
        assert not jobs.thread.is_alive()


def test_diarization_totals_all_turns_for_each_voice():
    overlapping = Segment(start=0, end=2, text="sample", speaker="UNKNOWN")
    outside = Segment(start=11, end=12, text="unmatched", speaker="UNKNOWN")
    turns = [(0, 0.6, "A"), (0.6, 1.25, "B"), (1.4, 2, "A")]
    assign_speaker_turns([overlapping, outside], turns)
    assert (overlapping.speaker, outside.speaker) == ("A", "UNKNOWN")


def test_recurring_event_key_survives_move_and_link_breaks_time_tie():
    calendar = {"id": "a", "name": "Team A", "color": "#54667d", "timeZone": "Europe/Moscow"}
    raw = {
        "id": "instance",
        "recurringEventId": "series",
        "iCalUID": "series@example.test",
        "originalStartTime": {"dateTime": "2026-11-28T15:00:00+03:00"},
        "start": {"dateTime": "2026-11-28T16:00:00+03:00"},
        "end": {"dateTime": "2026-11-28T17:00:00+03:00"},
        "hangoutLink": "https://meet.google.com/abc-defg-hij",
        "summary": "Moved event",
    }
    event = calendar_event("google-account-one", calendar, raw)
    moved = calendar_event(
        "google-account-one",
        calendar,
        {
            **raw,
            "start": {"dateTime": "2026-11-28T16:30:00+03:00"},
        },
    )
    other = calendar_event(
        "google-account-two", calendar,
        {**raw, "iCalUID": "other@example.test", "hangoutLink": "https://zoom.us/j/1"},
    )
    assert event["id"] == moved["id"]
    assert event["start"] != moved["start"]
    assert event["id"] != other["id"]
    job = {"started": event["start"], "ended": event["end"]}
    picked = candidates(job, [other, event], raw["hangoutLink"] + "?authuser=1")
    assert [item["id"] for item in picked] == [event["id"], other["id"]]
    copy = calendar_event("google-account-two", {**calendar, "id": "b"}, {
        **raw, "attendees": [{"email": "alex@example.test", "displayName": "Alex"}],
    })
    next_occurrence = calendar_event("google-account-two", calendar, {
        **raw, "originalStartTime": {"dateTime": "2026-11-29T15:00:00+03:00"},
    })
    scoped = event_occurrences([event, copy, next_occurrence])
    assert scoped[0]["occurrence"] == scoped[1]["occurrence"] == moved["occurrence"]
    assert scoped[2]["occurrence"] != scoped[0]["occurrence"]
    assert {item["id"] for item in candidates(job, scoped)} == {copy["id"], next_occurrence["id"]}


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
def test_calendar_event_uses_a_real_conference_address(fields, expected):
    calendar = {"id": "a", "name": "Work", "color": "#54667d"}
    event = calendar_event("account", calendar, {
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
    obs = OBS(store.settings, lambda: "", jobs.recordings.obs_finished, store.save_settings)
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


def test_obs_pause_and_resume_preserve_the_recording_clock(monkeypatch):
    obs = OBS(dict, lambda: "", lambda *_: None, lambda *_: None)
    obs.capture_id, obs.started = "current", "2026-12-12T10:00:00Z"
    obs.recording = True
    now, paused = 10.0, False
    commands = []

    def request(name):
        nonlocal paused
        if name == "GetRecordStatus":
            return {"outputActive": True, "outputPaused": paused, "outputDuration": 5000}
        commands.append(name)
        paused = name == "PauseRecord"

    monkeypatch.setattr(obs, "request", request)
    monkeypatch.setattr(obs_module, "monotonic", lambda: now)
    with pytest.raises(RuntimeError, match="has ended"):
        obs.pause("old", True)
    obs.pause("current", True)
    now = 15
    assert obs.status()["paused"]
    assert obs.status()["elapsed"] == 5
    obs.pause("current", False)
    now = 18
    assert obs.status()["capture_id"] == "current"
    assert not obs.status()["paused"]
    assert obs.status()["elapsed"] == 8
    assert commands == ["PauseRecord", "ResumeRecord"]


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
    job = jobs.recordings.import_media(str(media))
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

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.extract_audio_16k_mono", fake_extract
    )
    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.transcribe_audio", fake_inference
    )
    jobs.inference.process(claimed)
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

    jobs.transcripts.name_speakers(job_id, {"SPEAKER_01": "Анна"}, {"2": "Олег"})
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

    jobs.transcripts.edit_transcript_line(
        job_id, 1, 4, 6, text="Исправленная фраза", speaker_id="SPEAKER_01"
    )
    jobs.transcripts.name_speakers(job_id, {"SPEAKER_01": "Мария"}, {"2": "Олег"})
    segments = jobs.transcripts.transcript(job_id)["segments"]
    assert [line["speaker"] for line in segments] == ["Мария", "Мария", "Олег"]
    assert [line["text"] for line in segments] == [
        "Первая фраза", "Исправленная фраза", "Третья фраза",
    ]
    assert segments[1]["speaker_id"] == "SPEAKER_00"
    assert "Исправленная фраза" in moved.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        jobs.transcripts.edit_transcript_line(job_id, 1, 8, 11, text="Wrong segment")
    assert "Wrong segment" not in moved.read_text(encoding="utf-8")


@pytest.mark.parametrize("silent", [True, False])
def test_no_speech_never_creates_a_finished_transcript(archive, tmp_path, monkeypatch, silent):
    store, jobs, emitted = archive
    source = tmp_path / "test.wav"
    source.write_bytes(b"fixture")
    job = jobs.recordings.import_media(str(source))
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

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.extract_audio_16k_mono", fake_extract
    )
    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.transcribe_audio", fake_inference
    )
    monkeypatch.setattr("local_whisper_studio.desktop.jobs.extract_audio_16k_mono", fake_extract)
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
        jobs.inference.process(store.claim())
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
        studio.exports.export("recording", "drive")
    with pytest.raises(ValueError, match="Cleanup is available"):
        studio.exports.export("recording", "drive", remove_video=True, allow_cross_account=True)
    assert source.read_bytes() == b"legacy recording"


@pytest.mark.parametrize("kind", ["video", "transcript", "summary"])
def test_drive_original_is_removed_only_after_rechecking_the_copy(tmp_path, monkeypatch, kind):
    studio = Studio(tmp_path / "data", lambda *_: None)
    job_id = "8" * 32
    output = studio.paths.outputs_dir / job_id
    output.mkdir(parents=True)
    speech = output / "speech.json"
    speech.write_text('{"segments": [], "duration": 60}', encoding="utf-8")
    paths = {"video": tmp_path / "meeting.wav", "transcript": output / "meeting.md",
             "summary": output / "meeting-summary.md"}
    for name, path in paths.items():
        path.write_bytes(name.encode())
    studio.store.add_job(
        id=job_id, title="Meeting", source=str(paths["video"]), result=str(paths["transcript"]),
        started="2026-12-09T10:00:00Z", ended="2026-12-09T10:30:00Z", origin="file", state="ready",
    )
    studio.store.put("meeting_summaries", {
        "id": job_id, "status": "ready", "path": str(paths["summary"]),
    })
    studio.store.put("destinations", {
        "id": "drive", "type": "drive", "kind": kind, "account": "work", "folder": "recordings",
    })
    original = paths[kind]
    with pytest.raises(ValueError, match="wait for verification"):
        studio.exports.remove_drive_original(job_id, "drive")
    assert original.is_file()

    url = "https://drive.google.com/open?id=published"
    key = uuid5(NAMESPACE_URL, f"{job_id}/drive").hex
    digest, size = md5_file(original), original.stat().st_size
    studio.store.put("uploads", {
        "id": key, "job": job_id, "kind": kind, "destination": "drive", "complete": True,
        "url": url, "file_id": "published", "account": "work", "digest": digest, "size": size,
        "verified_digest": digest, "verified_size": size,
    })
    metadata = {
        "id": "published", "parents": ["recordings"], "md5Checksum": digest, "size": str(size),
    }

    def access(account):
        assert account == "work"
        return "test-token"

    monkeypatch.setattr(studio.google, "access", access)

    def drive_metadata(request_url, **fields):
        assert "/files/published?" in request_url and fields["token"] == "test-token"
        return 200, {}, metadata

    monkeypatch.setattr(google, "request", drive_metadata)
    metadata["trashed"] = True
    with pytest.raises(RuntimeError, match="could not be verified"):
        studio.exports.remove_drive_original(job_id, "drive")
    assert original.is_file()
    metadata["trashed"] = False
    original.write_bytes(kind.upper().encode())  # Same size, different contents.
    with pytest.raises(ValueError, match="could not be verified against the local original"):
        studio.exports.remove_drive_original(job_id, "drive")
    assert original.read_bytes() == kind.upper().encode()
    original.write_bytes(kind.encode())
    studio.exports.remove_drive_original(job_id, "drive")
    opened = studio.library.transcript(job_id)
    assert opened["job"][f"{kind}_url"] == url
    assert opened["job"][f"{kind}_path"] is None
    assert opened["exports"][0]["verified"] is True
    assert speech.is_file()
    assert not original.exists()
    assert all(path.is_file() for name, path in paths.items() if name != kind)


def test_calendar_drive_resumes_after_restart_and_updates_the_same_file(tmp_path, monkeypatch):
    signal = Event()
    def emit(event, _):
        if event in {"exported", "failure"}:
            signal.set()

    studio = Studio(tmp_path, emit)
    local = tmp_path / "daily.md"
    local.write_text("Initial transcript", encoding="utf8")
    when, end = "2026-12-05T08:00:00Z", "2026-12-05T09:00:00Z"
    studio.store.sync_calendars("work", [{"id": "primary", "account": "work"}])
    studio.store.sync_events("work", "primary", when, end, [{
        "id": "daily", "account": "work", "calendar": "primary", "start": when, "end": end,
    }])
    studio.store.add_job(id="recording", title="Daily", source=str(local), started=when, ended=end,
                         event_key="daily", state="ready", origin="native", result=str(local))
    for account in ("work", "personal"):
        studio.store.put("destinations", {
            "id": account, "account": account, "type": "drive", "kind": "transcript",
            "label": f"Test {account}", "folder": f"folder-{account}",
        })
    secrets = {}
    monkeypatch.setattr(google, "secret", lambda key: secrets.get(key, ""))
    monkeypatch.setattr(google, "save_secret", secrets.__setitem__)
    monkeypatch.setattr(google, "remove_secret", lambda key: secrets.pop(key, None))
    remote = {}
    sessions = {}
    generated = []
    uploads = []
    disconnected = True

    def fake_request(url, *, token, method="GET", headers=None, body=None):
        nonlocal disconnected
        resource = urlsplit(url).path.rsplit("/", 1)[-1]
        if resource == "generateIds":
            generated.append(token)
            return 200, {}, {"ids": [f"file-{token}"]}
        if method == "GET":
            if (token, resource) not in remote:
                raise google.GoogleError(404, "missing")
            return 200, {}, remote[token, resource]
        if method in {"POST", "PATCH"}:
            fields = json.loads(body)
            file_id = fields["id"] if method == "POST" else resource
            parents = fields["parents"] if method == "POST" else remote[token, file_id]["parents"]
            session = f"https://www.googleapis.com/session/{file_id}"
            sessions[session] = file_id, parents
            uploads.append((method, token, file_id))
            return 200, {"Location": session}, {}
        file_id, parents = sessions[url]
        if headers["Content-Range"].startswith("bytes */"):
            return 308, {"Range": "bytes=0-3"}, {}
        if token == "work" and disconnected:
            disconnected = False
            raise URLError("Fixture disconnected after receiving four bytes")
        if token == "work" and len(uploads) == 1:
            assert headers["Content-Range"].startswith("bytes 4-")
            body = b"Init" + body
        assert body == local.read_bytes()
        remote[token, file_id] = {
            "id": file_id, "parents": parents, "size": str(len(body)),
            "md5Checksum": md5_file(local), "webViewLink": f"https://drive.google.com/open?id={file_id}",
        }
        return 200, {}, {}

    monkeypatch.setattr(google, "request", fake_request)
    monkeypatch.setattr(google.Google, "access", lambda _, account: account)
    monkeypatch.setattr(
        studio.jobs.transcripts, "transcript", lambda id: {"job": studio.store.job(id)}
    )

    def upload_finished():
        assert signal.wait(5)
        signal.clear()

    studio.exports.calendar_drive("work/primary", "work", ["transcript"])
    studio.exports.export_calendar("recording", "work")
    upload_finished()
    assert studio.store.records("uploads")[0]["pending"]
    studio = Studio(tmp_path, studio.emit)
    monkeypatch.setattr(
        studio.jobs.transcripts, "transcript", lambda id: {"job": studio.store.job(id)}
    )
    studio.exports.resume_exports()
    upload_finished()
    assert remote["work", "file-work"]["parents"] == ["folder-work"]

    studio.exports.calendar_drive("work/primary", "personal", ["transcript"])
    with pytest.raises(ValueError, match="Confirm the destination account"):
        studio.exports.export_calendar("recording", "personal")
    assert ("personal", "file-personal") not in remote
    studio.exports.export_calendar("recording", "personal", allow_cross_account=True)
    upload_finished()
    assert remote["personal", "file-personal"]["parents"] == ["folder-personal"]

    local.write_text("Corrected transcript", encoding="utf8")
    assert all(row["stale"] for row in studio.library.transcript("recording")["exports"])
    studio.exports.export("recording", "work")
    upload_finished()
    assert uploads == [("POST", "work", "file-work"), ("POST", "personal", "file-personal"),
                       ("PATCH", "work", "file-work")]
    assert generated == ["work", "personal"]
    assert local.read_text(encoding="utf8") == "Corrected transcript"


def test_detector_confirms_join_and_tracks_each_call_through_reconnection():
    changes = []
    detection = Detection(dict, lambda *row: changes.append(row))
    waiting = ("Google Meet", "https://meet.google.com/abc-defg-hij", False)
    joined = (*waiting[:2], True)
    detection.sample({"meet": waiting}, 1)
    detection.sample({"meet": waiting}, 10)
    assert detection.snapshot()[0]["state"] == "waiting"
    assert not changes
    detection.sample({"meet": joined}, 11)
    assert detection.snapshot()[0]["state"] == "joining"
    detection.sample({"meet": joined}, 15)
    call = detection.snapshot()[0]["id"]
    detection.sample({"zoom": ("Zoom", "123456789", True)}, 16)
    detection.sample({"meet": joined, "zoom": ("Zoom", "123456789", True)}, 21)
    assert {row["state"] for row in detection.snapshot()} == {"active"}
    detection.sample({"meet": waiting, "zoom": ("Zoom", "123456789", True)}, 24)
    detection.sample({"meet": waiting, "zoom": ("Zoom", "123456789", True)}, 36)
    assert [item["state"] for _, item in changes if item["id"] == call] == [
        "active", "reconnecting", "active", "reconnecting", "ended",
    ]
    assert not call_controls(["Join Huddle", "Mute microphone"], "Slack")
    assert call_controls(["Leave Huddle", "Mute microphone"], "Slack")
    assert call_controls(["Leave", "Unmute mic"], "Microsoft Teams")
    assert call_controls(["Выйти из видеовстречи", "Выключить микрофон"], "Yandex Telemost")
    assert not call_controls(["Leave waiting room", "Mute microphone"], "Zoom")


def test_browser_bridge_accepts_supported_calls_and_strips_queries():
    detection = Detection(dict, lambda *_: None)
    detection.key = "local-fixture"
    detection._serve(0)
    server = detection.bridge
    assert server is not None
    url = f"http://127.0.0.1:{server.server_port}/meet"

    def send(page, tab="browser:1", token="local-fixture", active=True):
        payload = json.dumps({"url": page, "tab": tab, "active": active}).encode()
        with urlopen(Request(url, data=payload, headers={"Authorization": f"Bearer {token}"}),
                     timeout=3) as response:
            return response.status

    try:
        zoom = "https://app.zoom.us/wc/123456789/join?pwd=example"
        assert send(zoom) == 204
        assert send("https://telemost.yandex.ru/j/123456789", "browser:2") == 204
        assert send("https://app.slack.com/huddle/T123/C456", "browser:3") == 204
        assert [row[1:] for row in detection.tabs.values()] == [
            ("Zoom", "123456789", True), ("Yandex Telemost", "123456789", True),
            ("Slack", "t123/c456", True),
        ]
        assert send(zoom, active=False) == 204
        assert not detection.tabs["browser:1"][-1]
        with pytest.raises(HTTPError) as unpaired:
            send(zoom, token="other")
        assert unpaired.value.code == 403
        with pytest.raises(HTTPError) as unrelated:
            send("https://telemost.yandex.ru.example.test/j/123456789")
        assert unrelated.value.code == 400
    finally:
        server.shutdown()
        server.server_close()


def test_paired_chrome_can_open_only_a_joined_call_and_reports_active_capture():
    events = []
    detection = Detection(dict, lambda *event: events.append(event), offer=lambda _: True)
    detection.key = "local-fixture"
    detection._serve(0)
    server = detection.bridge
    assert server is not None
    base = f"http://127.0.0.1:{server.server_port}/meet"
    tab = "browser:1"

    def post(route, payload=None, key="local-fixture"):
        with urlopen(Request(base + route, data=json.dumps(payload or {}).encode(),
                             headers={"Authorization": f"Bearer {key}"}), timeout=3) as response:
            return json.loads(data) if (data := response.read()) else response.status

    try:
        assert not detection.chrome_connected()
        with pytest.raises(HTTPError) as forbidden:
            post("/status", key="different")
        assert forbidden.value.code == 403 and not detection.chrome_connected()
        assert post("/status") == 204 and detection.chrome_connected()
        assert post("/state", {"tab": tab}) == {"state": "waiting"}
        with pytest.raises(HTTPError) as not_joined:
            post("/open", {"tab": tab})
        assert not_joined.value.code == 409 and not events
        entered = {"tab": tab, "url": "https://meet.google.com/abc-defg-hij", "active": True}
        assert post("", entered) == 204
        signals = {"browser:Google Meet:/abc-defg-hij": ("Google Meet", "/abc-defg-hij", True)}
        detection.sample(signals, time.monotonic(), source="browser:")
        call = detection.snapshot()[0]["id"]
        assert post("/open", {"tab": tab}) == {"state": "ready"}
        assert events[-1] == ("browserCallRequested", {"id": call, "recording": False})
        detection.browser_capture(id=call, active=True)
        assert post("/open", {"tab": tab}) == {"state": "recording"}
        assert events[-1] == ("browserCallRequested", {"id": call, "recording": True})
        detection.browser_capture(active=True)
        assert post("/state", {"tab": tab}) == {"state": "busy"}
    finally:
        server.shutdown()
        server.server_close()


def test_native_and_browser_scans_leave_each_others_calls_active():
    detection = Detection(dict, lambda *_: None)
    browser = {"browser:meet": ("Google Meet", "abc-defg-hij", True)}
    native = {"native:zoom": ("Zoom", "123456789", True)}
    detection.sample(native, 1, source="native:")
    detection.sample(browser, 2, source="browser:")
    detection.sample(native, 6, source="native:")
    detection.sample(browser, 7, source="browser:")
    assert {call["client"]: call["state"] for call in detection.snapshot()} == {
        "Zoom": "active", "Google Meet": "active",
    }


def test_native_call_survives_switching_to_a_separate_sharing_toolbar():
    events = []
    detection = Detection(dict, lambda _, data: events.append(data))
    key = "native:Yandex Telemost:123:456"
    toolbar = {"native:Yandex Telemost:123:sharing": ("Yandex Telemost", "", None)}
    joined = {key: ("Yandex Telemost", "", True)}

    def scan(values, now):
        detection.sample(values, now, source="native:")

    scan(toolbar, 0)
    assert not detection.snapshot()
    scan(joined, 1)
    scan(joined, 3)
    call = detection.snapshot()[0]["id"]
    scan({}, 4)
    scan({}, 30)
    scan(toolbar, 35)
    scan(toolbar, 3_600)
    assert detection.snapshot()[0]["state"] == "active"
    scan({}, 3_601)
    scan(joined, 3_630)
    assert [row["state"] for row in events] == [
        "active", "reconnecting", "active", "reconnecting", "active",
    ]
    assert {row["id"] for row in events} == {call}

    scan({}, 3_631)
    other_process = {"native:Yandex Telemost:789:sharing": ("Yandex Telemost", "", None)}
    scan(other_process, 3_705)
    assert detection.snapshot()[0]["state"] == "reconnecting"
    scan(other_process, 3_706)
    assert events[-1] == {"id": call, "state": "ended"}


def test_call_calendar_match_respects_identity_time_and_manual_choice(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    start, end = "2026-12-05T08:00:00Z", "2026-12-05T09:00:00Z"
    match = {
        "id": "daily", "account": "work", "calendar": "primary", "title": "Daily",
        "start": start, "end": end, "meeting_url": "https://meet.google.com/abc-defg-hij?x=1",
    }
    other = {**match, "id": "other", "meeting_url": "https://meet.google.com/xyz-abcd-efg"}
    yesterday = {**match, "id": "yesterday", "start": "2026-12-04T08:00:00Z",
                 "end": "2026-12-04T09:00:00Z"}
    call = {"id": "tab", "client": "Google Meet", "state": "active",
            "started": "2026-12-05T08:20:00Z", "reference": "https://meet.google.com/abc-defg-hij"}
    assert call_candidates(call, [match, other, yesterday]) == [match]
    studio.meetings.detection.calls["tab"] = call
    studio.meetings.preferences({"detectors": {"Google Meet": "auto"}})
    studio.store.sync_events("work", "primary", start, end, [match, other])
    assert studio.meetings.detected_recording("tab", "daily", True) == {
        "event_key": "daily", "title": "Daily", "diarize": True,
    }
    studio.store.sync_events("work", "primary", start, end, [match, {**match, "id": "alias"}])
    with pytest.raises(ValueError, match="matching calendar event"):
        studio.meetings.detected_recording("tab", "daily", True)
    assert studio.meetings.detected_recording("tab", "daily")["event_key"] == "daily"


def test_zoom_web_id_matches_invite_and_time_only_offer_requires_confirmation(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    start, end = "2026-12-05T08:00:00Z", "2026-12-05T09:00:00Z"
    client, ref = conference_reference("https://app.zoom.us/wc/123456789/join")
    call = {"id": "tab", "client": client, "state": "active", "reference": ref,
            "started": "2026-12-05T08:20:00Z"}
    studio.meetings.detection.calls["tab"] = call
    studio.meetings.preferences({"detectors": {"Zoom": "auto"}})
    event = {"id": "daily", "account": "a", "calendar": "calendar", "start": start, "end": end,
             "title": "Daily", "meeting_url": "https://team.zoom.us/j/123456789?pwd=unused"}
    studio.store.sync_events("a", "calendar", start, end, [event])
    assert studio.meetings.detected_recording("tab", "daily", True)["event_key"] == "daily"
    studio.store.sync_events("a", "calendar", start, end, [{**event, "meeting_url": ""}])
    assert studio.meetings.detected_calls(studio.store.settings())[0]["time_match"]
    with pytest.raises(ValueError, match="matching calendar event"):
        studio.meetings.detected_recording("tab", "daily", True)
    assert studio.meetings.detected_recording("tab", "daily")["event_key"] == "daily"
    assert studio.meetings.detected_recording("tab", "") == {"title": "Zoom", "diarize": True}
    assert studio.meetings.detected_recording("tab", "", True) == {"title": "Zoom", "diarize": True}


def test_new_meet_link_arrives_after_capture_and_vacation_is_never_suggested(tmp_path, monkeypatch):
    studio = Studio(tmp_path, lambda *_: None)
    begin, end = "2026-12-08T20:15:00Z", "2026-12-08T20:45:00Z"
    scope = {"account": "work", "calendar": "primary"}
    event = {**scope, "id": "meet", "start": begin, "end": end, "title": "Test meeting",
             "meeting_url": "https://meet.google.com/abc-defg-hij", "occurrence": "google/test"}
    holiday = {**scope, "id": "vacation", "title": "Vacation", "start": "2026-11-22T21:00:00Z",
               "end": "2026-12-09T21:00:00Z", "all_day": False}
    studio.meetings.detection.calls["tab"] = {
        "id": "tab",
        "state": "active",
        "client": "Google Meet",
        "reference": "/abc-defg-hij",
        "started": begin,
    }
    studio.meetings.preferences({"detectors": {"Google Meet": "auto"}})
    studio.store.sync_events("work", "primary", begin, end, [holiday])
    refresh = []
    monkeypatch.setattr(studio.calendars, "refresh_for_call", refresh.append)
    studio.meetings._detector_event("detected", {"id": "tab", "state": "active"})
    assert refresh == [begin]
    offer, = studio.meetings.detected_calls(studio.store.settings())
    assert offer["meetings"] == [] and offer["auto_event"] == ""
    assert studio.meetings.detected_recording("tab", "", True)["title"] == "Google Meet"
    studio.store.sync_events("work", "primary", begin, end, [holiday, event])
    studio.store.sync_events("shared", "primary", begin, end, [
        {**event, "account": "shared", "id": "copy"},
    ])
    offer, = studio.meetings.detected_calls(studio.store.settings())
    assert len(offer["meetings"]) == 1 and offer["auto_event"]
    assert studio.meetings.detected_recording("tab", "", True)["event_key"] == offer["auto_event"]


def test_meeting_marks_survive_restart_and_agenda_template_applies_to_series(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    begin, end = "2026-12-05T08:00:00Z", "2026-12-05T09:00:00Z"
    series = {"account": "work", "calendar": "primary", "start": begin, "end": end,
              "series": "daily-series"}
    studio.store.sync_events("work", "primary", begin, end, [
        {**series, "id": "daily"}, {**series, "id": "future"},
    ])
    id = "a" * 32
    agenda = [{"title": "Updates", "minutes": 5}, {"title": "Blockers", "minutes": 3}]
    studio.meetings.meeting_annotation(id, "daily", 14, "agenda", agenda=agenda, save_series=True)
    studio.meetings.meeting_annotation(id, "daily", 16.9, "mark")
    studio.meetings.meeting_annotation(id, "daily", 50, "note", text="Check equipment")
    studio.meetings.meeting_annotation(id, "daily", 60, "next")

    restarted = Studio(tmp_path, lambda *_: None)
    saved = restarted.meetings.meeting_panel(id, "daily")
    assert [(row["offset"], row["text"]) for row in saved["entries"]] == [
        (16.9, ""), (50, "Check equipment"),
    ]
    assert (saved["agenda_index"], saved["agenda_started"]) == (1, 60)
    future = restarted.meetings.meeting_panel("b" * 32, "future")
    assert future["agenda"] == agenda
    assert future["entries"] == []


def test_saved_meeting_agenda_outlives_calendar_changes_and_keeps_markers(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    begin, end = "2026-12-05T08:00:00Z", "2026-12-05T09:00:00Z"
    event = {"id": "daily", "account": "work", "calendar": "primary", "start": begin, "end": end,
             "description": "Review", "description_html": '<p><a href="https://example.test">Review</a></p>'}
    studio.store.sync_events("work", "primary", begin, end, [event])
    capture_id = "c" * 32
    source = studio.meetings.meeting_agenda_source(capture_id, "daily")
    assert source["description_html"] == event["description_html"]
    document = "## Review\n\n| Item | Owner |\n| --- | --- |\n| Check | Alex |\n\n- [x] Done"
    studio.meetings.meeting_annotation(capture_id, "daily", 10, "document", markdown=document)
    studio.meetings.meeting_annotation(capture_id, "daily", 11, "mark")
    revised = {**event, "description_html": "<p>Changed</p>"}
    studio.store.sync_events("work", "primary", begin, end, [revised])
    restarted = Studio(tmp_path, lambda *_: None)
    saved = restarted.meetings.meeting_agenda_source(capture_id, "daily")
    assert saved["markdown"] == document
    assert saved["entries"][0]["offset"] == 11
    assert "description_html" not in saved
    with pytest.raises(ValueError, match="64,000"):
        restarted.meetings.meeting_annotation(
            capture_id, "daily", 15, "document", markdown="x" * 64001
        )
    assert restarted.meetings.meeting_panel(capture_id)["markdown"] == document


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
    job = jobs.recordings.native_finished(id)
    assert job["origin"] == "native" and Path(job["source"]).name == "Microphone recording.webm"
    assert Path(job["source"]).read_bytes() == b"captured audio"
    assert not audio.exists()
    assert job["state"] == "queued"
    assert jobs.recordings.native_finished(id) == job
    assert len(emitted) == 1 and emitted[0][0] == "recorded"


def calendar_sync_fixture(store, emit, monkeypatch):
    auth = google.Google(store, emit)
    calendar = CalendarSync(store, emit, auth)
    manifest = CalendarPluginManifest(
        api=1, id=GOOGLE_PLUGIN, name="Google", version="1.1.0",
        origin="https://www.googleapis.com", auth="google", write=True,
    )
    monkeypatch.setattr(
        calendar.plugins, "get", lambda plugin: manifest if plugin == GOOGLE_PLUGIN else None,
    )
    monkeypatch.setattr(auth, "access", lambda account: account)
    return calendar, auth


def test_calendar_permission_error_before_first_successful_sync(archive, monkeypatch):
    store, _, _ = archive
    store.put("accounts", {"id": "team", "name": "Team", "email": "team@example.test"})
    client, _ = calendar_sync_fixture(store, lambda *_: None, monkeypatch)
    interval = ("2026-12-01T00:00:00+00:00", "2026-12-06T00:00:00+00:00")

    def not_authorized(*_args, **_kwargs):
        raise google.GoogleError(403, "Permission denied", "ACCESS_TOKEN_SCOPE_INSUFFICIENT")

    monkeypatch.setattr(client.plugins, "call", not_authorized)
    with pytest.raises(google.GoogleError):
        client._sync_account("team", *interval)
    assert store.records("calendars") == []
    assert store.record("accounts", "team")["sync_error"] == "permission"
    monkeypatch.setattr(client.plugins, "call", lambda *_, **_kwargs: {"items": []})
    client._sync_account("team", *interval)
    assert "sync_error" not in store.record("accounts", "team")


def test_calendar_sync_completion_is_visible_when_the_app_refreshes(archive):
    store, _, _ = archive
    notified = Event()
    states = []

    def emit(event, _):
        if event == "sync":
            states.append(sync.synchronizing)
            notified.set()

    sync = CalendarSync(store, emit, google.Google(store, emit))
    sync.sync()
    assert notified.wait(3)
    assert states == [False]


def test_calendar_refresh_keeps_updating_other_calendars_after_a_permission_failure(
    archive, monkeypatch,
):
    store, _, emitted = archive
    store.put("accounts", {"id": "work", "email": "work@example.test"})
    client, _ = calendar_sync_fixture(store, lambda *args: emitted.append(args), monkeypatch)

    def plugin_call(_, action, fields, _credential, *, expected):
        assert expected.id == GOOGLE_PLUGIN
        if action == "calendars":
            return {"items": [
                {"id": "restricted", "summary": "Private"}, {"id": "open", "summary": "Team"},
            ]}
        assert action == "events"
        if fields["calendar"] == "restricted":
            raise google.GoogleError(403, "Insufficient authentication scopes")
        return {"items": [{
            "id": "updated", "start": {"dateTime": "2026-12-05T08:00:00Z"},
            "end": {"dateTime": "2026-12-05T09:00:00Z"},
        }]}

    monkeypatch.setattr(client.plugins, "call", plugin_call)
    for _ in range(2):
        client._sync_account("work", "2026-12-05T00:00:00Z", "2026-12-06T00:00:00Z")
    assert [row["calendar"] for row in store.records("events")] == ["open"]
    assert {row["id"]: row.get("sync_error") for row in store.records("calendars")} == {
        "restricted": "permission", "open": None,
    }
    assert emitted == [("calendarSyncFailed", {"errorType": "GoogleError", "stage": "permission"})]


def test_calendar_poll_rotates_calendars_and_preserves_imported_zone(archive, monkeypatch):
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
    store.put("accounts", {"id": "account-a"})
    store.put("accounts", {"id": "account-b"})
    client, auth = calendar_sync_fixture(store, lambda *args: events.append(args), monkeypatch)
    client.visible_range = ("2026-01-01T00:00:00+00:00", "2026-02-01T00:00:00+00:00")
    refreshed = []

    def plugin_call(_, action, fields, credential, *, expected):
        assert expected.id == GOOGLE_PLUGIN
        assert action == "events"
        calendar = fields["calendar"]
        refreshed.append((calendar, credential, fields["start"], fields["end"]))
        return {"items": [
            {
                "id": calendar,
                "summary": f"Meeting {len(refreshed)}",
                "start": {"dateTime": "2026-01-14T10:00:00"},
                "end": {"dateTime": "2026-01-14T11:00:00"},
            }
        ]}
    monkeypatch.setattr(client.plugins, "call", plugin_call)
    for _ in range(3):
        client.poll()
    assert refreshed == [
        ("daily", "Bearer account-a", *client.visible_range),
        ("team", "Bearer account-b", *client.visible_range),
        ("daily", "Bearer account-a", *client.visible_range),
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

    monkeypatch.setattr(auth, "access", offline)
    client.poll()
    team = next(row for row in store.records("calendars") if row["id"] == "team")
    daily = next(row for row in store.records("calendars") if row["id"] == "daily")
    assert daily["last_synced_at"] == synced["daily"]
    assert team["last_synced_at"] == synced["team"]
    assert team["sync_error"] == "network"
    store.save_settings({"calendar_poll": False})
    client.poll()
    assert len(refreshed) == 3


@pytest.mark.parametrize(
    ("existing_full_drive", "upgrade"), [
        (True, {}), (False, {"full_drive": True}),
        (True, {"calendar_plugin": GOOGLE_PLUGIN, "calendar_write": True}),
    ],
)
def test_google_reconnect_uses_original_client_and_clears_expiration(
    archive, monkeypatch, existing_full_drive, upgrade,
):
    store, _, _ = archive
    email = "person@example.test"
    store.put("accounts", {"id": "target", "email": email, "full_drive": existing_full_drive})
    keys = {"google:target": json.dumps({"client_id": "original", "refresh_token": "old"})}
    completed = Event()
    syncs = []
    client = google.Google(store, lambda event, _: completed.set() if event == "account" else None)
    monkeypatch.setattr(google, "secret", lambda key: keys.get(key, ""))
    monkeypatch.setattr(google, "save_secret", keys.__setitem__)
    client.on_authorized = lambda: syncs.append(True)
    calendar_read = "https://www.googleapis.com/auth/calendar.readonly"
    calendar_write = "https://www.googleapis.com/auth/calendar.events"
    if upgrade.get("calendar_plugin"):
        store.set_calendar_connected("target", "", False)
        plugin = CalendarPluginManifest(
            api=1, id=GOOGLE_PLUGIN, name="Google", version="1.1.0",
            origin="https://www.googleapis.com", auth="google", write=True,
            read_scopes=(calendar_read,), write_scopes=(calendar_read, calendar_write),
        )
        monkeypatch.setattr(
            client.plugins, "get", lambda id: plugin if id == GOOGLE_PLUGIN else None,
        )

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

    query = parse_qs(urlsplit(client.authorize(account="target", **upgrade)).query)
    assert query["client_id"] == ["original"]
    assert query["login_hint"] == [email]
    assert "https://www.googleapis.com/auth/drive" in query["scope"][0].split()
    if upgrade.get("calendar_plugin"):
        assert {calendar_read, calendar_write} <= set(query["scope"][0].split())
    parameters = urlencode({"state": query["state"][0], "code": "test"})
    with urlopen(query["redirect_uri"][0] + "?" + parameters, timeout=3) as response:
        assert response.status == 200
    assert completed.wait(3)
    assert "needs_sign_in" not in store.record("accounts", "target")
    assert store.record("accounts", "target")["full_drive"]
    assert client.access("target") == "new"
    assert syncs == [True]
    if upgrade.get("calendar_plugin"):
        assert ("target", "") not in store.disconnected_calendars()
        assert store.record("accounts", "target")["calendar_plugin"] == GOOGLE_PLUGIN
        assert store.record("accounts", "target")["calendar_write"]


def test_drive_browser_lists_nested_folders_across_pages(archive, monkeypatch):
    store, _, _ = archive
    client = google.Google(store, lambda *_: None)
    monkeypatch.setattr(client, "access", lambda _: "fixture")

    def request(path, **_):
        query = parse_qs(urlsplit(path).query)
        assert query["includeItemsFromAllDrives"] == ["true"]
        assert query["q"] == ["mimeType = 'application/vnd.google-apps.folder' and trashed = false"]
        if query.get("pageToken") == ["next"]:
            return 200, {}, {"files": [{
                "id": "nested", "name": "Weekly calls", "parents": ["parent"],
                "capabilities": {"canAddChildren": True},
            }]}
        return 200, {}, {"nextPageToken": "next", "files": [{"id": "parent", "name": "Parent"}]}

    monkeypatch.setattr(google, "request", request)
    assert client.folders("fixture", browse=True) == [
        {"id": "parent", "name": "Parent", "parent": None, "writable": False},
        {"id": "nested", "name": "Weekly calls", "parent": "parent", "writable": True},
    ]
    assert client.folders("fixture") == [{"id": "nested", "name": "Weekly calls"}]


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
    studio.meetings.preferences({"meeting_files_dir": str(folder)})
    results = studio.dispatch("suggestMeetingFiles", {"id": "meeting"})
    assert {item["name"]: item["kind"] for item in results} == {
        "clip.wav": "media", "notes.md": "transcript",
    }
    studio.dispatch("attachMeetingFile", {"id": "meeting", "path": str(transcript)})
    assert studio.meetings.meeting_file_path("meeting") == str(transcript)
    with pytest.raises(ValueError, match="HTTPS"):
        studio.meetings.attach_meeting_file("meeting", url="file:///somewhere.txt")
    assert studio.meetings.meeting_file("meeting")["name"] == "notes.md"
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
    tags = studio.meetings.update_event_tags("event", [" Design ", "design", "Week 1"])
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
    job = jobs.recordings.import_media(str(source))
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
    found, created = jobs.recordings.import_media_once(str(candidate))
    assert not created and found["id"] == legacy_id
    assert store.job(legacy_id)["fingerprint"] == found["fingerprint"]
    assert len(store.jobs()) == 1


def test_same_media_is_recognized_after_rename_and_source_can_be_relocated(archive, tmp_path):
    store, jobs, _ = archive
    source = tmp_path / "original.wav"
    write_test_wav(source)
    job = jobs.recordings.import_media(str(source))
    renamed = tmp_path / "renamed.wav"
    source.rename(renamed)
    again, created = jobs.recordings.import_media_once(str(renamed))
    assert not created and again["id"] == job["id"]
    moved = tmp_path / "folder" / "elsewhere.wav"
    moved.parent.mkdir()
    renamed.rename(moved)
    assert jobs.recordings.import_media(str(moved))["id"] == job["id"]
    other = tmp_path / "other.wav"
    write_test_wav(other, 2)
    store.patch(job["id"], state="failed", error="missing")
    with pytest.raises(ValueError, match="same recording"):
        jobs.recordings.locate_source(job["id"], str(other))
    other.unlink()
    moved.rename(other)
    located = jobs.recordings.locate_source(job["id"], str(other))
    assert located["source"] == str(other) and located["error"] is None


def test_diarization_failure_keeps_transcript_and_retry(
    archive, tmp_path, monkeypatch
):
    store, jobs, _ = archive
    source = tmp_path / "speech.wav"
    write_test_wav(source)
    job = jobs.recordings.import_media(str(source))
    jobs.queue(job["id"], {"diarize": True, "title": "Diarization"})
    claimed = store.claim()

    def fake_extract(source, target, *, track):
        target.parent.mkdir(parents=True, exist_ok=True)
        write_test_wav(target)

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.extract_audio_16k_mono", fake_extract
    )
    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.transcribe_audio",
        lambda audio, **_: Transcript(
            str(audio), "ru", 1, "test", [Segment(0, 1, "text", "SPEAKER_00")]
        ),
    )
    jobs.inference.process(claimed)
    ready = store.job(job["id"])
    assert ready["state"] == "ready" and ready["diarization_state"] == "queued"
    assert Path(ready["result"]).is_file()

    def broken_diarization(*_, **__):
        raise RuntimeError("diarization broke")

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.run_diarization_process", broken_diarization
    )
    jobs.inference.diarize(store.claim_diarization())
    failed = store.job(job["id"])
    assert failed["state"] == "ready"
    assert failed["diarization_state"] == "failed"
    assert "diarization broke" in failed["diarization_error"]
    assert Path(failed["result"]).is_file()
    jobs.inference.rediarize(job["id"])
    assert store.job(job["id"])["diarization_state"] == "queued"


def test_diarization_worker_writes_atomic_transcript_and_progress(tmp_path, monkeypatch, capsys):
    from local_whisper_studio.desktop import diarization_runner
    from local_whisper_studio.storage import transcript_from_dict, transcript_to_dict

    audio = tmp_path / "audio.wav"
    speech = tmp_path / "speech.json"
    output = tmp_path / "diarized.json"
    transcript = Transcript(str(audio), "ru", 1, "test", [Segment(0, 1, "text", "SPEAKER_00")])
    speech.write_text(json.dumps(transcript_to_dict(transcript)), encoding="utf-8")

    def fake_diarization(segments, audio_path, *, num_speakers, progress, on_turns):
        assert audio_path == audio and num_speakers == 2
        progress(0.4, "half")
        progress(0.4, "half again")
        progress(1, "done")
        for segment in segments:
            segment.speaker = "SPEAKER_01"
        on_turns([(0.0, 1.0, "SPEAKER_01")])

    monkeypatch.setattr(diarization_runner, "apply_diarization", fake_diarization)
    diarization_runner.run_diarization_worker(audio, speech, output, 2)
    result = transcript_from_dict(json.loads(output.read_text(encoding="utf-8")))
    assert result.segments[0].speaker == "SPEAKER_01"
    assert result.metadata["speaker_turns"] == [[0.0, 1.0, "SPEAKER_01"]]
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


def test_dismissed_task_keeps_recording_until_explicitly_deleted(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    source = tmp_path / "external.wav"
    write_test_wav(source)
    job_id = "d" * 32
    studio.store.add_job(
        id=job_id, source=str(source), title="Broken", started="2025-01-01T10:00:00+00:00",
        ended="2025-01-01T10:00:01+00:00", origin="file",
    )
    studio.store.patch(job_id, state="failed", error="broken", event_key="linked-event")
    managed = [studio.jobs.paths.outputs_dir / job_id, studio.jobs.paths.recordings_dir / job_id]
    for folder in managed:
        folder.mkdir(parents=True)
        (folder / "artifact").write_text("artifact", encoding="utf-8")
    result = studio.delete_task(job_id + ":transcription")
    assert result["cleared"] == "transcription"
    assert studio.store.job(job_id)["state"] == "inbox"
    assert studio.store.job(job_id)["event_key"] == "linked-event"
    assert all((folder / "artifact").is_file() for folder in managed)
    assert studio.tasks() == []
    staged = studio.library.remove_recording(job_id)
    assert len(staged) == 2 and all((Path(path) / "artifact").is_file() for path in staged)
    assert not any(folder.exists() for folder in managed)
    with pytest.raises(ValueError):
        studio.store.job(job_id)
    assert source.is_file()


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
    assert summary.read_text(encoding="utf-8") == "# Summary\n"
    assert studio.summaries.get(job_id)["status"] == "ready"
    assert studio.tasks() == []


def test_cancel_summary_prevents_late_result_from_replacing_saved_markdown(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    id = "e" * 32
    when = "2025-01-01T10:00:00+00:00"
    folder = studio.paths.outputs_dir / id
    folder.mkdir(parents=True)
    transcript = folder / "transcript.md"
    transcript.write_text("Transcript", encoding="utf-8")
    studio.store.add_job(id=id, source="test.wav", title="Review", started=when, ended=when,
                         origin="file", state="ready", result=str(transcript))
    first = studio.library.prepare_summary(id=id, agent_id="cli:codex", prompt="List decisions")
    original = studio.library.finish_summary(id, first["token"], markdown="Saved")
    rerun = studio.library.prepare_summary(id=id, agent_id="cli:codex", prompt="List decisions")
    studio.cancel_task(id + ":summary")
    assert studio.tasks()[0]["state"] == "cancelled"
    assert (
        studio.library.finish_summary(id, rerun["token"], markdown="Late")["status"] == "cancelled"
    )
    studio.delete_task(id + ":summary")
    assert studio.tasks() == []
    assert Path(original["path"]).read_text(encoding="utf-8") == "Saved\n"


def test_merging_recordings_preserves_fragments_and_aligns_edited_transcript(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    ids = ["a" * 32, "b" * 32]
    when = "2025-01-01T10:00:00+00:00"
    for id, title, duration in zip(ids, ("First", "Second"), (2, 3), strict=True):
        source = studio.paths.recordings_dir / id / "audio_16k_mono.wav"
        source.parent.mkdir(parents=True)
        write_test_wav(source, duration)
        transcript = studio.paths.outputs_dir / id / "original.md"
        studio.jobs.transcripts.write_speech(id, {
            "duration": duration,
            "metadata": {"line_edits": {"0": {"text": "Edited " + title}}},
            "segments": [{"start": 0.25, "end": 1.0, "speaker": "SPEAKER_00",
                          "text": "Raw " + title, "timecode": "00:00 → 00:01"}],
        })
        transcript.write_text(title, encoding="utf-8")
        studio.store.add_job(id=id, title=title, source=str(source), started=when, ended=when,
                             origin="file", event_key="same-event", state="ready",
                             result=str(transcript))
    merged = studio.jobs.merge(ids, "Both")
    result = studio.library.transcript(merged)
    assert result["job"]["event_key"] == "same-event"
    assert result["duration"] == 5 and result["audio"]
    assert [(line["start"], line["end"], line["text"]) for line in result["segments"]] == [
        (0.25, 1, "Edited First"), (2.25, 3, "Edited Second"),
    ]
    assert result["segments"][0]["speaker_id"] != result["segments"][1]["speaker_id"]
    assert [(part["id"], part["start"]) for part in result["merged_parts"]] == [
        (ids[0], 0), (ids[1], 2),
    ]
    assert all(Path(studio.store.job(id)["source"]).is_file() for id in ids)



def test_model_catalog_and_task_rows_include_diarization(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    roles = {row["id"]: row["role"] for row in studio.jobs.models.catalog()}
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



@pytest.mark.parametrize("move_original", [False, True])
def test_local_export_only_moves_originals_when_requested(tmp_path, move_original):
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
        destinations[kind] = studio.exports.local_folder(str(folder), kind)["id"]
        if move_original:
            studio.exports.export(job_id, destinations[kind], move_original=True)
        else:
            studio.exports.export(job_id, destinations[kind])
    for _ in range(100):
        if not studio.library.export_progress and not studio.exports.uploading:
            break
        import time
        time.sleep(0.02)
    video_copy = tmp_path / "video" / "Meeting.mp4"
    transcript_copy = tmp_path / "transcript" / "Meeting.md"
    summary_copy = tmp_path / "summary" / "Meeting — Summary.md"
    originals_and_copies = (
        (video, video_copy), (transcript, transcript_copy), (summary, summary_copy),
    )
    for original, exported in originals_and_copies:
        assert exported.is_file()
        assert original.exists() != move_original
        if not move_original:
            assert exported.read_bytes() == original.read_bytes()
    assert Path(studio.store.job(job_id)["source"]) == (video_copy if move_original else video)
    assert Path(studio.store.job(job_id)["result"]) == (
        transcript_copy if move_original else transcript
    )
    assert Path(studio.store.record("meeting_summaries", job_id)["path"]) == (
        summary_copy if move_original else summary
    )
    materials = studio.library.materials(job_id)
    assert materials["video_path"] == str((video_copy if move_original else video).resolve())
    published_transcript = transcript_copy if move_original else transcript
    assert materials["transcript_path"] == str(published_transcript.resolve())
    assert materials["summary_path"] == str((summary_copy if move_original else summary).resolve())
    opened = studio.library.transcript(job_id)["job"]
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
        studio.library.link_meeting(id, {"title": "Review: QA"})
    assert studio.store.job(id)["title"] == "Old"
    assert recording.exists() and transcript.exists() and summary.exists()
    assert collision.read_text(encoding="utf-8") == "Existing"

    collision.unlink()
    renamed = studio.library.link_meeting(id, {"title": "Review: QA"})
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
    first = jobs.recordings.native_finished(complete)
    second = jobs.recordings.native_finished(complete)
    partial = jobs.recordings.native_interrupted(incomplete)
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
    updated = studio.library.link_meeting(job_id, {"title": "Renamed recording"})
    assert updated["title"] == "Renamed recording"
    assert updated["state"] == "failed"
    assert updated["error"] == "ffmpeg failed"
    assert updated["event_key"] is None
    stored = studio.store.job(job_id)
    assert stored["title"] == "Renamed recording"
    assert stored["state"] == "failed"


def test_link_queue_metadata_while_processing_and_name_files_afterward(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    id = "a" * 32
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    source = studio.paths.recordings_dir / id / "source.webm"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"recording")
    studio.store.add_job(id=id, title="Screen recording", source=str(source),
                         started=start, ended=end, origin="native", state="running")
    contacts = [{"email": "alex@example.test", "name": "Alex"}]
    studio.store.sync_events("work", "team", start, end, [{
        "id": "review", "account": "work", "calendar": "team", "start": start, "end": end,
        "title": "Architecture review", "attendees": ["Alex"], "attendee_contacts": contacts,
    }])
    linked = studio.library.link_meeting(id, {"event_key": "review"})
    assert (linked["state"], linked["title"], linked["event_key"]) == (
        "running", "Architecture review", "review",
    )
    assert linked["attendees"] == ["Alex"] and linked["attendee_contacts"] == contacts
    assert source.is_file()
    assert studio.tasks()[0]["title"] == "Architecture review"

    studio.store.patch(id, state="ready")
    studio.jobs.emit("transcribed", {"id": id})
    renamed = Path(studio.store.job(id)["source"])
    assert renamed.name == "Architecture review.webm"
    assert renamed.read_bytes() == b"recording"
    assert not source.exists()


def test_summary_task_survives_a_finished_transcription(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    id = "b" * 32
    start = "2026-01-14T10:00:00+00:00"
    path = studio.paths.outputs_dir / id / "transcript.md"
    path.parent.mkdir(parents=True)
    path.write_text("# Example transcript", encoding="utf-8")
    studio.store.add_job(id=id, title="Review", source="test.wav", started=start, ended=start,
                         origin="file", state="ready", result=str(path))
    task = studio.summaries.prepare(id, agent_id="cli:devin", prompt="List decisions")
    assert [(item["kind"], item["state"]) for item in studio.tasks()] == [("summary", "running")]
    studio.library.finish_summary(id, task["token"], error="Agent failed")
    assert studio.tasks()[0]["action"] == "retry_summary"
    retry = studio.summaries.prepare(id, agent_id="cli:devin", prompt="List decisions")
    studio.library.finish_summary(id, retry["token"], markdown="# Decisions")
    assert studio.tasks() == []
    saved = studio.summaries.get(id)
    assert saved["status"] == "ready" and saved["available"]
    assert Path(saved["path"]).read_text(encoding="utf-8") == "# Decisions\n"


def test_recording_tags_copy_from_meeting_edit_and_rename_globally(tmp_path):
    studio = Studio(tmp_path / "data", lambda *_: None)
    start, end = "2026-01-14T10:00:00+00:00", "2026-01-14T11:00:00+00:00"
    studio.store.sync_events("account", "calendar", start, end, [{
        "id": "event", "account": "account", "calendar": "calendar", "calendar_name": "Calendar",
        "color": "", "title": "Planning", "description": "", "attendees": [],
        "start": start, "end": end, "all_day": False, "start_date": None,
        "end_date": None, "url": "", "meeting_url": "",
    }])
    studio.meetings.update_event_tags("event", ["Release"])
    first, second = "a" * 32, "b" * 32
    for job_id, title in ((first, "First"), (second, "Second")):
        source = tmp_path / f"{title}.wav"
        source.write_bytes(b"capture")
        studio.store.add_job(
            id=job_id, title=title, source=str(source), started=start, ended=end,
            origin="file", state="inbox",
        )
    studio.library.link_meeting(first, {"event_key": "event"})
    assert studio.store.recording_tags()[first] == ["Release"]
    assert studio.meetings.update_recording_tags(first, ["release", "Offline", "Offline"]) == [
        "Release", "Offline"
    ]
    studio.meetings.update_recording_tags(second, ["Release"])
    studio.meetings.set_tag_color("Release", "lilac")
    assert studio.snapshot()["tag_colors"] == {"Release": "lilac"}
    result = studio.meetings.rename_recording_tag("release", "Launch")
    assert result == {"tag": "Launch", "count": 2}
    tags = studio.store.recording_tags()
    assert tags[first] == ["Launch", "Offline"]
    assert tags[second] == ["Launch"]
    assert studio.store.event_tags()["event"] == ["Launch"]
    reopened = Studio(studio.paths.data_dir, lambda *_: None)
    assert reopened.snapshot()["tag_colors"] == {"Launch": "lilac"}
    assert studio.meetings.update_recording_tags(first, []) == []
    reopened = Studio(studio.paths.data_dir, lambda *_: None)
    assert reopened.store.recording_tags()[first] == []
    assert reopened.snapshot()["tag_catalog"] == ["Launch", "Offline"]
    assert reopened.meetings.rename_recording_tag("Offline", "Archive") == {
        "tag": "Archive",
        "count": 0,
    }
    with pytest.raises(ValueError, match="already exists"):
        reopened.meetings.rename_recording_tag("Archive", "launch")
    assert reopened.snapshot()["tag_catalog"] == ["Archive", "Launch"]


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


def test_asr_and_vad_share_bounded_cpu_options(monkeypatch):
    from unittest.mock import Mock

    from local_whisper_studio.transcriber import load_asr_model

    asr = Mock()
    runtime = Mock()
    monkeypatch.setitem(sys.modules, "onnx_asr", asr)
    monkeypatch.setitem(sys.modules, "onnxruntime", runtime)
    load_asr_model()
    for loader in (asr.load_model, asr.load_vad):
        options = loader.call_args.kwargs
        assert options["providers"] == ["CPUExecutionProvider"]
        assert 1 <= options["sess_options"].intra_op_num_threads <= 4
        assert options["sess_options"].inter_op_num_threads == 1


def test_meeting_options_are_independent_booleans(tmp_path):
    studio = Studio(tmp_path, lambda *_: None)
    for key in ("meeting_panel_auto", "meeting_live"):
        studio.meetings.preferences({key: False})
        with pytest.raises(ValueError, match="meeting option"):
            studio.meetings.preferences({key: "false"})
    studio.meetings.preferences({"meeting_live": True})
    assert studio.store.settings()["meeting_panel_auto"] is False
    assert studio.store.settings()["meeting_live"] is True


def test_queue_continues_after_a_database_error(archive, monkeypatch):
    import sqlite3

    store, jobs, emitted = archive
    interrupted, waiting = "a" * 32, "b" * 32
    for job_id in (interrupted, waiting):
        store.add_job(
            id=job_id, title="Recording", source="meeting.wav", ended=None,
            started="2026-01-14T10:00:00+00:00", origin="file", state="queued",
        )
    finished = Event()
    processed = set()

    def process(job):
        store.patch(job["id"], state="ready")
        processed.add(job["id"])
        if processed == {interrupted, waiting}:
            finished.set()

    monkeypatch.setattr(jobs.inference, "process", process)
    claim = store.claim
    failures = iter([True])

    def unreliable_claim():
        job = claim()
        if next(failures, False):
            raise sqlite3.OperationalError("disk I/O error")
        return job

    monkeypatch.setattr(store, "claim", unreliable_claim)
    jobs.start()
    assert finished.wait(30)
    assert [store.job(job_id)["state"] for job_id in (interrupted, waiting)] == ["ready", "ready"]
    assert ("queueInterrupted", {
        "message": "OperationalError: disk I/O error", "errorType": "OperationalError",
    }) in emitted


@pytest.mark.skipif(sys.platform != "win32", reason="Windows reuses process IDs")
def test_reused_pid_of_another_program_does_not_block_the_queue(tmp_path):
    import subprocess

    from local_whisper_studio.desktop.store import Store

    store = Store(tmp_path / "studio.sqlite3")
    job_id = "a" * 32
    store.add_job(
        id=job_id, title="Recording", source="meeting.wav", ended=None,
        started="2026-01-14T10:00:00+00:00", origin="file", state="running",
    )
    with subprocess.Popen(["ping", "-n", "30", "127.0.0.1"], stdout=subprocess.DEVNULL) as other:
        try:
            store.patch(job_id, worker_pid=other.pid)
            assert store.has_foreign_work() is False
            store.recover()
            assert store.claim()["id"] == job_id
        finally:
            other.kill()


def test_detached_engine_releases_the_chrome_port_and_stops_listening(tmp_path, monkeypatch):
    import socket

    from local_whisper_studio.desktop import detection

    monkeypatch.setattr(detection, "secret", lambda _: "key")
    monkeypatch.setattr(detection, "save_secret", lambda *_: None)
    studio = Studio(tmp_path / "data", lambda *_: None)
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    serve = studio.meetings.detection._serve
    monkeypatch.setattr(studio.meetings.detection, "_serve", lambda: serve(port))
    studio.meetings.detection.pair()
    studio.detach()

    with socket.socket() as successor:
        successor.bind(("127.0.0.1", port))
    studio.meetings.detection.pair()
    assert studio.meetings.detection.bridge is None
    studio.meetings.detection._poll()
    assert studio.obs.closed.is_set() and studio.calendars.closed.is_set()


def test_queue_requests_summaries_finished_by_an_engine_without_its_app(archive, monkeypatch):
    store, jobs, emitted = archive
    states = {
        "a" * 32: {"state": "review", "diarization_state": "ready", "summary_requested": 1},
        "b" * 32: {"state": "ready", "diarization_state": "cancelled", "summary_requested": 1},
        "c" * 32: {"state": "ready", "diarization_state": "off"},
    }
    for job_id, fields in states.items():
        store.add_job(
            id=job_id, title="Recording", source="meeting.wav", ended=None,
            started="2026-01-14T10:00:00+00:00", origin="file", **fields,
        )

    second_pass = Event()

    first_pass = iter([True])

    def idle():
        if next(first_pass, False):
            jobs.wake.set()
        else:
            second_pass.set()

    monkeypatch.setattr(store, "claim", idle)
    jobs.start()
    assert second_pass.wait(30)
    assert emitted == [("summaryDue", {"id": "a" * 32, "summarize": True})]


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
