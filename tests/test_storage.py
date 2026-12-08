from pathlib import Path

from local_whisper_studio.models import Segment, Transcript, Word
from local_whisper_studio.storage import (
    render_markdown,
    render_txt,
    safe_stem,
    transcript_from_dict,
    transcript_to_dict,
)


def test_safe_stem_keeps_readable_slug():
    assert safe_stem("Моя запись 01.mp3") == "moia-zapis-01"


def test_transcript_roundtrip():
    transcript = Transcript(
        source_path="/tmp/audio.wav",
        language="ru",
        duration=2.0,
        model_name="small",
        segments=[Segment(0, 1, "Привет", "SPEAKER_01")],
    )
    payload = transcript_to_dict(transcript)
    restored = transcript_from_dict(payload)
    assert restored.segments[0].text == "Привет"
    assert restored.segments[0].speaker == "SPEAKER_01"


def test_legacy_onnx_word_timestamps_are_shifted_once():
    old = Transcript("/tmp/audio.wav", "ru", 38, "gigaam", [
        Segment(35, 38, "Привет", words=[Word(0.25, 0.8, "Привет")]),
    ], {"engine": "onnx-asr"})
    saved = transcript_to_dict(old)
    restored = transcript_from_dict(saved)
    assert restored.segments[0].words == [Word(35.25, 35.8, "Привет")]
    assert saved["segments"][0]["words"][0]["start"] == 0.25
    assert transcript_from_dict(transcript_to_dict(restored)) == restored


def test_render_outputs():
    transcript = Transcript(
        source_path=str(Path("x.wav")),
        language="ru",
        duration=1.0,
        model_name="small",
        segments=[Segment(0, 1, "Привет", "SPEAKER_00")],
    )
    assert "SPEAKER_00" in render_txt(transcript)
    assert "# Transcript" in render_markdown(transcript)
