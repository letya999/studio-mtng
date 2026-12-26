from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from .audio import wav_duration
from .models import Segment, Transcript, Word
from .settings import DEFAULT_MODEL, INFERENCE_THREADS, MODELS_DIR

ProgressCallback = Callable[[float, str], None]


def _noop_progress(_: float, __: str) -> None:
    return None


def load_asr_model(model_name: str = DEFAULT_MODEL, quantization: str | None = None):
    """Load an onnx-asr model with Silero VAD longform and token timestamps."""
    import onnx_asr
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = INFERENCE_THREADS
    options.inter_op_num_threads = 1

    model_dir = MODELS_DIR / model_name.replace("/", "_")
    model = onnx_asr.load_model(
        model_name, model_dir, quantization=quantization, sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    vad = onnx_asr.load_vad(
        "silero", MODELS_DIR / "silero-vad", sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    return model.with_vad(vad).with_timestamps()


def transcribe_audio(
    audio_path: Path,
    *,
    model_name: str = DEFAULT_MODEL,
    quantization: str | None = None,
    progress: ProgressCallback | None = None,
    audio_progress: Callable[[float], None] | None = None,
) -> Transcript:
    progress = progress or _noop_progress
    progress(0.03, "Loading ASR model")
    model = load_asr_model(model_name, quantization)
    duration = wav_duration(audio_path)
    progress(0.10, "Starting transcription")

    segments: list[Segment] = []
    for raw in model.recognize(str(audio_path)):
        start = float(raw.start)
        words = [
            Word(start=start + float(ts), end=start + float(ts), word=token)
            for token, ts in zip(raw.tokens, raw.timestamps, strict=False)
        ]
        segments.append(
            Segment(start=start, end=float(raw.end), text=raw.text.strip(), words=words)
        )
        if audio_progress:
            audio_progress(float(raw.end))
        if duration:
            progress(
                min(0.95, max(0.10, raw.end / duration)),
                f"Transcribed {raw.end:.1f}/{duration:.1f}s",
            )
        else:
            progress(0.50, "Transcribing")

    if audio_progress and duration is not None:
        audio_progress(duration)
    progress(0.98, "Finalizing")
    return Transcript(
        source_path=str(audio_path),
        language="ru" if model_name.startswith("gigaam-") else "",
        duration=duration,
        model_name=model_name,
        segments=segments,
        metadata={
            "engine": "onnx-asr",
            "word_timestamps": "recording",
            "quantization": quantization,
        },
    )
