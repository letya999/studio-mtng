import json
from pathlib import Path

import numpy as np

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
