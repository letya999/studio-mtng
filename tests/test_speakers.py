import json
from pathlib import Path

import numpy as np
import pytest

from local_whisper_studio.desktop.jobs import Jobs
from local_whisper_studio.desktop.speakers import carry_names, suggest_name
from local_whisper_studio.desktop.store import Store
from local_whisper_studio.models import Segment, Transcript
from local_whisper_studio.settings import AppPaths
from local_whisper_studio.storage import transcript_to_dict


def test_people_and_recording_names_survive_a_two_speaker_rerun(tmp_path, monkeypatch):
    paths = AppPaths(tmp_path, tmp_path, tmp_path / "recordings",
                     tmp_path / "outputs", tmp_path / "models")
    paths.ensure()
    store = Store(tmp_path / "studio.sqlite3")
    jobs = Jobs(store, paths, lambda *_: None)
    job_id = "a" * 32
    folder = paths.recordings_dir / job_id
    folder.mkdir()
    audio = folder / "audio_16k_mono.wav"
    audio.touch()
    date = "2026-01-02T15:00:00+00:00"
    store.add_job(id=job_id, title="Review", source=str(audio), started=date, ended=date,
                  origin="file", state="ready", diarization_state="ready")
    raw = transcript_to_dict(Transcript(str(audio), "ru", 8, "test", [
        Segment(0, 2, "One", "SPEAKER_00"),
        Segment(3, 5, "Two", "SPEAKER_01"),
        Segment(6, 8, "Three", "SPEAKER_02"),
    ]))
    jobs._write_speech(job_id, raw)
    store.patch(job_id, result=jobs._publish(store.job(job_id), raw))
    jobs.add_person("Артём (я)")
    jobs.name_speakers(job_id, {
        "SPEAKER_00": " артём  (я) ", "SPEAKER_01": "Violetta", "SPEAKER_02": "Артём (я)",
    }, {})
    assert [line["speaker"] for line in jobs.transcript(job_id)["segments"]] == [
        "Артём (я)", "Violetta", "Артём (я)",
    ]
    assert len(store.voice_examples(exclude="", limit=10)) == 3
    counts = {p["name"]: len(p["recordings"]) for p in jobs.people()}
    assert counts == {"Артём (я)": 1, "Violetta": 1}

    def fake_diarization(data, audio, speech, output, count, progress, **kwargs):
        assert count == 2
        transcript = json.loads(speech.read_text(encoding="utf-8"))
        for segment, label in zip(transcript["segments"], [1, 0, 1], strict=True):
            segment["speaker"] = f"SPEAKER_{label:02d}"
        output.write_text(json.dumps(transcript), encoding="utf-8")

    monkeypatch.setattr(
        "local_whisper_studio.desktop.jobs.run_diarization_process", fake_diarization
    )
    jobs.rediarize(job_id, speaker_count=2)
    jobs._diarize(store.claim_diarization())
    reopened = Jobs(Store(tmp_path / "studio.sqlite3"), paths, lambda *_: None)
    transcript = reopened.transcript(job_id)
    assert transcript["job"]["diarization_state"] == "ready"
    assert transcript["job"]["names"] == {"SPEAKER_00": "Violetta", "SPEAKER_01": "Артём (я)"}
    speakers = [line["speaker"] for line in transcript["segments"]]
    assert speakers == ["Артём (я)", "Violetta", "Артём (я)"]
    assert "Артём (я)" in Path(transcript["job"]["result"]).read_text(encoding="utf-8")
    reopened.name_speakers(job_id, {"SPEAKER_01": "Other"}, {})
    assert {clip["name"] for clip in store.voice_examples(exclude="", limit=10)} == {"Other"}


def test_merged_cluster_preserves_distinct_names_as_segment_edits():
    names, edits = carry_names(
        [{"speaker": "A"}, {"speaker": "B"}, {"speaker": "A"}],
        [{"speaker": "N"}, {"speaker": "N"}, {"speaker": "N"}],
        {"A": "Alex", "B": "Vi"}, {"2": "Manual correction"},
    )
    assert not names
    assert edits == {"0": "Alex", "1": "Vi", "2": "Manual correction"}


def test_voice_suggests_only_a_clear_match():
    same = np.array([1.0, 0.0])
    other = np.array([0.0, 1.0])
    assert suggest_name(same, {"Alex": [same], "Vi": [other]}) == "Alex"
    assert suggest_name(same, {"Alex": [same], "Vi": [same]}) is None
    assert suggest_name(same, {"Vi": [other]}) is None


def test_calendar_email_reuses_identity_and_confirmed_examples(tmp_path, monkeypatch):
    paths = AppPaths(tmp_path, tmp_path, tmp_path / "recordings",
                     tmp_path / "outputs", tmp_path / "models")
    paths.ensure()
    store = Store(tmp_path / "studio.sqlite3")
    jobs = Jobs(store, paths, lambda *_: None)
    date = "2026-01-02T15:00:00+00:00"
    first_id, next_id = "a" * 32, "b" * 32
    for id, name, address in (
        (first_id, "Alex", "ALEX@example.test"),
        (next_id, "Alex work account", "alex@example.test"),
    ):
        folder = paths.recordings_dir / id
        folder.mkdir()
        audio = folder / "audio_16k_mono.wav"
        audio.touch()
        store.add_job(id=id, title="Review", source=str(audio), started=date, ended=date,
                      origin="file", state="ready", diarization_state="ready",
                      attendee_contacts=[{"name": name, "email": address}])
        raw = transcript_to_dict(Transcript(str(audio), "ru", 9, "test", [
            Segment(0, 2, "One", "SPEAKER_00"),
            Segment(3, 5, "Two", "SPEAKER_00"),
            Segment(6, 9, "Three", "SPEAKER_01"),
        ]))
        jobs._write_speech(id, raw)
        store.patch(id, result=jobs._publish(store.job(id), raw))

    alex = jobs.add_person("Alex")
    maria = jobs.add_person("Maria")
    jobs.link_participant(first_id, " alex@example.test ", person_id=alex["id"])
    with pytest.raises(ValueError, match="already linked"):
        jobs.link_participant(first_id, "ALEX@example.test", person_id=maria["id"])
    rows = [{"index": 0, "start": 0, "end": 2}, {"index": 1, "start": 3, "end": 5}]
    jobs.edit_transcript_lines(first_id, rows, person_id=alex["id"])
    jobs.edit_transcript_line(first_id, 1, 3, 5, text="Two, corrected", person_id=maria["id"])
    jobs.update_person(alex["id"], "Alexander", ["alex@example.test"])
    first = jobs.transcript(first_id)
    assert [(line["speaker"], line["text"]) for line in first["segments"]] == [
        ("Alexander", "One"), ("Maria", "Two, corrected"), ("SPEAKER_01", "Three"),
    ]
    markdown = Path(first["job"]["result"]).read_text(encoding="utf-8")
    assert "Alexander" in markdown and "Two, corrected" in markdown
    clips = store.voice_examples(exclude="", limit=9)
    assert {(clip["name"], clip["start"]) for clip in clips} == {
        ("Alexander", 0), ("Maria", 3),
    }

    def diarize(data, audio, speech, output, count, progress, **kwargs):
        output.write_bytes(speech.read_bytes())

    monkeypatch.setattr("local_whisper_studio.desktop.jobs.run_diarization_process", diarize)
    monkeypatch.setattr("local_whisper_studio.desktop.jobs.voice_suggestions", lambda *_: {
        "SPEAKER_00": "Alexander", "SPEAKER_01": "Maria",
    })
    jobs.rediarize(next_id)
    jobs._diarize(store.claim_diarization())
    reopened = Jobs(Store(tmp_path / "studio.sqlite3"), paths, lambda *_: None)
    result = reopened.transcript(next_id)
    assert [line["speaker"] for line in result["segments"]] == [
        "Alexander", "Alexander", "SPEAKER_01",
    ]
    assert not store.voice_examples(exclude=first_id, limit=9)
    people = {item["name"]: item for item in reopened.people()}
    assert people["Alexander"]["emails"] == ["alex@example.test"]
    recordings = people["Alexander"]["recordings"]
    assert {recording["id"] for recording in recordings} == {first_id, next_id}
