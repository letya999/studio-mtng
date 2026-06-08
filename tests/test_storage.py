from pathlib import Path

from local_whisper_studio.models import Segment, Transcript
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
