from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .models import Segment, Transcript, Word
from .settings import MODELS_DIR

ProgressCallback = Callable[[float, str], None]


def _noop_progress(_: float, __: str) -> None:
    return None


def load_whisper_model(model_name: str, device: str, compute_type: str):
    from faster_whisper import WhisperModel

    return WhisperModel(
        model_name,
        device=device,
        compute_type=compute_type,
        download_root=str(MODELS_DIR),
    )


def transcribe_with_faster_whisper(
    audio_path: Path,
    *,
    model_name: str = "medium",
    language: str = "ru",
    device: str = "auto",
    compute_type: str = "int8",
    beam_size: int = 5,
    vad_filter: bool = True,
    word_timestamps: bool = True,
    progress: ProgressCallback | None = None,
) -> Transcript:
    progress = progress or _noop_progress
    progress(0.03, "Loading Whisper model")
    model = load_whisper_model(model_name, device, compute_type)
    progress(0.10, "Starting transcription")

    segments_iter, info = model.transcribe(
        str(audio_path),
        language=language or None,
        beam_size=beam_size,
        vad_filter=vad_filter,
        word_timestamps=word_timestamps,
    )

    duration = getattr(info, "duration", None)
    detected_language = getattr(info, "language", language)
    segments: list[Segment] = []

    for raw in segments_iter:
        start = float(raw.start)
        end = float(raw.end)
        words = []
        for raw_word in raw.words or []:
            words.append(
                Word(
                    start=float(raw_word.start),
                    end=float(raw_word.end),
                    word=raw_word.word,
                    probability=getattr(raw_word, "probability", None),
                )
            )
        segments.append(Segment(start=start, end=end, text=raw.text.strip(), words=words))
        if duration:
            progress(min(0.95, max(0.10, end / duration)), f"Transcribed {end:.1f}/{duration:.1f}s")
        else:
            progress(0.50, "Transcribing")

    progress(0.98, "Finalizing")
    return Transcript(
        source_path=str(audio_path),
        language=detected_language or language,
        duration=duration,
        model_name=model_name,
        segments=segments,
        metadata={
            "device": device,
            "compute_type": compute_type,
            "beam_size": beam_size,
            "vad_filter": vad_filter,
            "word_timestamps": word_timestamps,
        },
    )
