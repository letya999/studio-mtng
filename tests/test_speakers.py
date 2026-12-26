import json
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from local_whisper_studio.desktop.jobs import Jobs
from local_whisper_studio.desktop.speakers import (
    ProfileMatcher,
    VoiceAnalysis,
    VoiceMatch,
    _classify_lines,
    carry_names,
    match_voice,
    prepare_voice_profiles,
    voice_clips,
    voice_suggestions,
)
from local_whisper_studio.desktop.store import Store
from local_whisper_studio.diarization import SpeakerTimeline
from local_whisper_studio.models import Segment, Transcript, Word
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
    jobs.transcripts.write_speech(job_id, raw)
    store.patch(job_id, result=jobs.transcripts.publish(store.job(job_id), raw))
    jobs.transcripts.add_person("Артём (я)")
    jobs.transcripts.name_speakers(job_id, {
        "SPEAKER_00": " артём  (я) ", "SPEAKER_01": "Violetta", "SPEAKER_02": "Артём (я)",
    }, {})
    assert [line["speaker"] for line in jobs.transcripts.transcript(job_id)["segments"]] == [
        "Артём (я)", "Violetta", "Артём (я)",
    ]
    assert len(store.voice_examples(exclude="", limit=10)) == 3
    counts = {p["name"]: len(p["recordings"]) for p in jobs.transcripts.people()}
    assert counts == {"Артём (я)": 1, "Violetta": 1}

    def fake_diarization(data, audio, speech, output, count, progress, **kwargs):
        assert count == 2
        transcript = json.loads(speech.read_text(encoding="utf-8"))
        for segment, label in zip(transcript["segments"], [1, 0, 1], strict=True):
            segment["speaker"] = f"SPEAKER_{label:02d}"
        output.write_text(json.dumps(transcript), encoding="utf-8")

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.run_diarization_process", fake_diarization
    )
    jobs.inference.rediarize(job_id, speaker_count=2)
    jobs.inference.diarize(store.claim_diarization())
    reopened = Jobs(Store(tmp_path / "studio.sqlite3"), paths, lambda *_: None)
    transcript = reopened.transcripts.transcript(job_id)
    assert transcript["job"]["diarization_state"] == "ready"
    assert transcript["job"]["names"] == {"SPEAKER_00": "Violetta", "SPEAKER_01": "Артём (я)"}
    speakers = [line["speaker"] for line in transcript["segments"]]
    assert speakers == ["Артём (я)", "Violetta", "Артём (я)"]
    assert "Артём (я)" in Path(transcript["job"]["result"]).read_text(encoding="utf-8")
    reopened.transcripts.name_speakers(job_id, {"SPEAKER_01": "Other"}, {})
    assert {clip["name"] for clip in store.voice_examples(exclude="", limit=10)} == {"Other"}


def test_merged_cluster_preserves_distinct_names_as_segment_edits():
    names, edits = carry_names(
        [{"speaker": "A"}, {"speaker": "B"}, {"speaker": "A"}],
        [{"speaker": "N"}, {"speaker": "N"}, {"speaker": "N"}],
        {"A": "Alex", "B": "Vi"}, {"2": "Manual correction"},
    )
    assert not names
    assert edits == {"0": "Alex", "1": "Vi", "2": "Manual correction"}


def test_voice_identification_requires_consistent_independent_evidence():
    same = np.array([1.0, 0.0])
    other = np.array([0.0, 1.0])
    known = {"alex": [("one", same), ("two", same)], "vi": [("three", other)]}
    assert match_voice([same, same], known) == VoiceMatch("alex", 1.0, True)
    assert match_voice([same], known) == VoiceMatch("alex", 1.0, False)
    assert match_voice([same, same], {"alex": [("one", same), ("one", same)]}) == (
        VoiceMatch("alex", 1.0, False)
    )
    assert match_voice([same, other], known) is None
    assert match_voice([same, same, other], known) == VoiceMatch("alex", 1.0, False)
    assert match_voice([same, same], {"alex": [("one", same), ("two", other)]}) is None
    assert match_voice([same, same], {**known, "vi": [("three", same)]}, {"alex"}) is None
    close = np.array([0.83, np.sqrt(1 - 0.83**2)])
    lookalike = np.array([0.78, np.sqrt(1 - 0.78**2)])
    confusable = {"alex": [("one", same), ("two", close)], "vi": [("three", lookalike)]}
    match = match_voice([same, same], confusable)
    assert match is not None and match.person_id == "alex" and not match.automatic


def test_two_separate_voices_cannot_both_be_named_as_one_person(tmp_path, monkeypatch):
    same = np.array([1.0, 0.0])
    other = np.array([0.0, 1.0])
    store = SimpleNamespace(voice_examples=lambda **_: [
        {"person_id": "alex", "job_id": "one", "embedding": same},
        {"person_id": "alex", "job_id": "two", "embedding": same},
        {"person_id": "vi", "job_id": "three", "embedding": other},
    ])
    paths = SimpleNamespace(recordings_dir=tmp_path)
    monkeypatch.setattr(
        "local_whisper_studio.desktop.speakers._voice_extractor", lambda _: SimpleNamespace(dim=2)
    )
    monkeypatch.setattr(
        "local_whisper_studio.desktop.speakers.voice_clips", lambda *_a, **_kw: [
            ("A", 0, 2, 1), ("A", 3, 5, 1), ("B", 6, 8, 1), ("B", 9, 11, 1),
        ]
    )
    monkeypatch.setattr(
        "local_whisper_studio.desktop.speakers.read_embedding", lambda *_: same
    )
    result = voice_suggestions(store, paths, "recording", [{"speaker": "A"}, {"speaker": "B"}])
    assert result.matches == {
        "A": VoiceMatch("alex", 1.0, False), "B": VoiceMatch("alex", 1.0, False),
    }


def test_mixed_speaker_group_is_classified_per_clean_line():
    alex = np.array([0.8, 0.6, 0])
    maria = np.array([0.8, 0, 0.6])
    unrelated = np.array([1.0, 0, 0])
    matcher = ProfileMatcher({"alex": [("a1", alex), ("a2", alex)],
                              "maria": [("m1", maria), ("m2", maria)]})
    vectors = {0: alex, 4: maria, 12: unrelated}
    segments = [{"start": start, "end": start + 3, "text": "Speech", "speaker": "A"}
                for start in (0, 4, 8, 12)]
    timeline = SpeakerTimeline([(0, 15, "A"), (8, 11, "B")])
    recognized, overlap = _classify_lines(
        segments, timeline, lambda start, _: matcher.identify(vectors[start]),
    )
    assert recognized == {0: "alex", 1: "maria"}
    assert overlap == {2}


def test_split_before_a_manually_edited_line_keeps_its_text_and_person(tmp_path, monkeypatch):
    paths = AppPaths(tmp_path, tmp_path, tmp_path / "recordings",
                     tmp_path / "outputs", tmp_path / "models")
    paths.ensure()
    store = Store(tmp_path / "studio.sqlite3")
    jobs = Jobs(store, paths, lambda *_: None)
    id = "c" * 32
    audio = paths.recordings_dir / id / "audio_16k_mono.wav"
    audio.parent.mkdir()
    audio.touch()
    date = "2026-01-02T15:00:00+00:00"
    store.add_job(id=id, title="Review", source=str(audio), started=date, ended=date,
                  origin="file", state="ready", diarization_state="ready")
    spoken = Segment(0, 4, "First sentence. Second answer.", words=[
        Word(0.1, 0.1, "First"), Word(0.5, 0.5, " sentence."),
        Word(2.1, 2.1, " Second"), Word(2.5, 2.5, " answer."),
    ])
    raw = transcript_to_dict(Transcript(str(audio), "", 7, "test", [
        spoken, Segment(5, 7, "Original text."),
    ]))
    jobs.transcripts.write_speech(id, raw)
    store.patch(id, result=jobs.transcripts.publish(store.job(id), raw))
    person = jobs.transcripts.add_person("Alex")
    jobs.transcripts.edit_transcript_line(
        id, 1, 5, 7, text="Corrected text.", person_id=person["id"]
    )

    def diarize(data, audio, speech, output, count, progress, **kwargs):
        transcript = json.loads(speech.read_text(encoding="utf-8"))
        transcript["segments"][0]["speaker"] = "UNKNOWN"
        transcript["metadata"]["speaker_turns"] = [
            [0, 2, "SPEAKER_00"], [2, 4, "SPEAKER_01"], [5, 7, "SPEAKER_00"],
        ]
        output.write_text(json.dumps(transcript), encoding="utf-8")

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.run_diarization_process", diarize
    )
    jobs.inference.rediarize(id, speaker_count=2)
    jobs.inference.diarize(store.claim_diarization())
    lines = jobs.transcripts.transcript(id)["segments"]
    assert [(line["text"], line["speaker"]) for line in lines] == [
        ("First sentence.", "SPEAKER_00"), ("Second answer.", "SPEAKER_01"),
        ("Corrected text.", "Alex"),
    ]
    assert lines[2]["start"] == 5 and lines[2]["person_id"] == person["id"]


def test_idle_voice_profile_update_resumes_and_uses_only_confirmed_samples(tmp_path, monkeypatch):
    paths = AppPaths(tmp_path, tmp_path, tmp_path / "recordings",
                     tmp_path / "outputs", tmp_path / "models")
    store = Store(tmp_path / "studio.sqlite3")
    recording = "a" * 32
    date = "2026-01-02T15:00:00+00:00"
    store.add_job(id=recording, title="Review", source="", started=date, ended=date,
                  origin="file", state="ready", result="transcript.md")
    person = store.remember_person("Alex")["id"]
    store.save_transcript_people(recording, {person}, [(person, 2, 4, 0.9), (person, 6, 8, 0.8)])
    store.exclude_voice_example(recording, person, 6, 8)
    calls = []

    def embed(extractor, source, start, end):
        calls.append((source, start, end))
        return np.array([1.0, 0.0])

    monkeypatch.setattr(
        "local_whisper_studio.desktop.speakers._voice_extractor", lambda _: object()
    )
    monkeypatch.setattr("local_whisper_studio.desktop.speakers.read_embedding", embed)
    assert not prepare_voice_profiles(store, paths, lambda: True)
    assert not calls
    assert prepare_voice_profiles(store, paths, lambda: False)
    assert calls == [(paths.recordings_dir / recording / "audio_16k_mono.wav", 2, 4)]
    reopened = Store(tmp_path / "studio.sqlite3")
    assert reopened.voice_examples(exclude="", limit=8)[0]["embedding"] == [1.0, 0.0]
    assert prepare_voice_profiles(reopened, paths, lambda: False)
    assert len(calls) == 1


def test_voice_sample_prefers_clean_solo_speech_and_honors_exclusion(tmp_path):
    path = tmp_path / "clips.wav"
    clean = (np.sin(np.arange(48000) * 0.056) * 4000).astype("<i2")
    pcm = np.concatenate([np.zeros(48000, "<i2"), clean, clean, np.full(48000, 32767, "<i2")])
    with wave.open(str(path), "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(pcm.tobytes())
    segments = [
        {"start": start, "end": start + 3, "speaker": "A", "text": "Test speech"}
        for start in (0, 3, 6, 9)
    ]
    turns = [(0, 12, "A"), (3, 6, "B")]
    clips = voice_clips(segments, {"A": "alex"}, {}, audio=path, turns=turns)
    assert [(row[1], row[2]) for row in clips] == [(6, 9)]
    mixed = [{"start": 3, "end": 9, "speaker": "A", "text": "Two voices in one row"}]
    assert not voice_clips(mixed, {"A": "alex"}, {}, audio=path, turns=turns)
    blocked = [{"person_id": "alex", "start": 6, "end": 9}]
    assert not voice_clips(segments, {"A": "alex"}, {}, audio=path, turns=turns, excluded=blocked)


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
        jobs.transcripts.write_speech(id, raw)
        store.patch(id, result=jobs.transcripts.publish(store.job(id), raw))

    alex = jobs.transcripts.add_person("Alex")
    maria = jobs.transcripts.add_person("Maria")
    jobs.transcripts.link_participant(first_id, " alex@example.test ", person_id=alex["id"])
    with pytest.raises(ValueError, match="already linked"):
        jobs.transcripts.link_participant(first_id, "ALEX@example.test", person_id=maria["id"])
    rows = [{"index": 0, "start": 0, "end": 2}, {"index": 1, "start": 3, "end": 5}]
    jobs.transcripts.edit_transcript_lines(first_id, rows, person_id=alex["id"])
    jobs.transcripts.edit_transcript_line(
        first_id, 1, 3, 5, text="Two, corrected", person_id=maria["id"]
    )
    jobs.transcripts.update_person(
        alex["id"], "Alexander",
        ["alex@example.test", "work@example.test", "personal@example.test"],
        is_self=True,
    )
    first = jobs.transcripts.transcript(first_id)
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

    monkeypatch.setattr(
        "local_whisper_studio.desktop.job_inference.run_diarization_process", diarize
    )

    def recognize(*args):
        assert alex["id"] in args[-1]
        return VoiceAnalysis({
            "SPEAKER_00": VoiceMatch(alex["id"], 0.91, True),
            "SPEAKER_01": VoiceMatch(maria["id"], 0.76, False),
        }, [("SPEAKER_00", 0, 2, 0.8)], recognized={0: alex["id"], 1: maria["id"]},
            overlapping={2})

    monkeypatch.setattr("local_whisper_studio.desktop.job_inference.voice_suggestions", recognize)
    jobs.inference.rediarize(next_id)
    jobs.inference.diarize(store.claim_diarization())
    reopened = Jobs(Store(tmp_path / "studio.sqlite3"), paths, lambda *_: None)
    result = reopened.transcripts.transcript(next_id)
    assert [line["speaker"] for line in result["segments"]] == [
        "Alexander", "Maria", "UNKNOWN",
    ]
    assert result["segments"][2]["assigned_speaker_id"] == "UNKNOWN"
    markdown = Path(result["job"]["result"]).read_text(encoding="utf-8")
    assert "Alexander" in markdown and "Maria" in markdown
    assert not store.voice_examples(exclude=first_id, limit=9)
    people = {item["name"]: item for item in reopened.transcripts.people()}
    assert people["Alexander"]["emails"] == [
        "alex@example.test", "personal@example.test", "work@example.test",
    ]
    assert people["Alexander"]["is_self"]
    recordings = people["Alexander"]["recordings"]
    assert {recording["id"] for recording in recordings} == {first_id, next_id}
    assert first["segments"][0]["person_id"] == alex["id"]
    jobs.transcripts.link_participant(
        first_id, "alex@example.test", person_id=maria["id"], previous=alex["id"]
    )
    assert jobs.transcripts.transcript(first_id)["segments"][0]["person_id"] == alex["id"]
    reassigned = next(row for row in jobs.transcripts.people() if row["id"] == maria["id"])
    assert "alex@example.test" in reassigned["emails"]
    store.exclude_voice_example(first_id, alex["id"], 0, 2)
    remaining = store.voice_examples(exclude="", limit=8)
    assert all(clip["person_id"] != alex["id"] for clip in remaining)
    model = paths.models_dir / "wespeaker_en_voxceleb_resnet34_LM.onnx"
    model.touch()
    jobs.inference.recognize_speakers(next_id)
    assert jobs.transcripts.transcript(next_id)["recognizing"]
    jobs.inference.recognize_saved(next_id)
    result = jobs.transcripts.transcript(next_id)
    assert not result["recognizing"] and result["segments"][0]["person_id"] == alex["id"]
    assert result["speaker_examples"]["SPEAKER_00"] == {"start": 0, "end": 2}
    jobs.transcripts.edit_transcript_line(next_id, 0, 0, 2, unnamed=True)
    jobs.inference.rediarize(next_id)
    jobs.inference.diarize(store.claim_diarization())
    after = reopened.transcripts.transcript(next_id)["segments"]
    assert after[0]["speaker_unnamed"] is True and "person_id" not in after[0]
    assert after[1]["person_id"] == maria["id"]
    reopened.transcripts.edit_transcript_line(next_id, 2, 6, 9, person_id=alex["id"])
    assert reopened.transcripts.transcript(next_id)["segments"][2]["speaker"] == "Alexander"
