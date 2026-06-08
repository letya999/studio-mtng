from __future__ import annotations

from pathlib import Path

from .models import Segment


def apply_diarization(
    segments: list[Segment],
    audio_path: Path,
    *,
    hf_token: str,
    model_name: str = "pyannote/speaker-diarization-community-1",
) -> list[Segment]:
    """Assign speaker labels to ASR segments using pyannote.

    Diarization answers "who spoke when". This function maps each ASR segment to the
    diarization speaker with the largest temporal overlap.
    """
    if not hf_token:
        raise ValueError("Hugging Face token is required for pyannote diarization.")

    try:
        from pyannote.audio import Pipeline
    except ImportError as exc:
        raise RuntimeError(
            "pyannote.audio is not installed. Run `uv sync --extra diarization` "
            "or use Docker image with diarization dependencies."
        ) from exc

    pipeline = Pipeline.from_pretrained(model_name, token=hf_token)
    diarization = pipeline(str(audio_path))

    turns: list[tuple[float, float, str]] = []
    for turn, _, speaker in diarization.itertracks(yield_label=True):
        turns.append((float(turn.start), float(turn.end), str(speaker)))

    for segment in segments:
        best_speaker = segment.speaker
        best_overlap = 0.0
        for start, end, speaker in turns:
            overlap = max(0.0, min(segment.end, end) - max(segment.start, start))
            if overlap > best_overlap:
                best_overlap = overlap
                best_speaker = speaker
        segment.speaker = best_speaker
    return segments
