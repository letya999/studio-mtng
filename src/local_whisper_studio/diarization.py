from __future__ import annotations

import tarfile
import tempfile
import urllib.request
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from .models import Segment
from .settings import MODELS_DIR

SEGMENTATION_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
EMBEDDING_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"
)


def _download(url: str, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with tempfile.TemporaryDirectory(dir=target.parent) as directory:
            partial = Path(directory) / target.name
            urllib.request.urlretrieve(url, partial)
            partial.replace(target)
    return target


def _ensure_models() -> tuple[Path, Path]:
    seg_dir = MODELS_DIR / "sherpa-onnx-pyannote-segmentation-3-0"
    seg_model = seg_dir / "model.onnx"
    if not seg_model.exists():
        archive = _download(SEGMENTATION_URL, MODELS_DIR / "sherpa-seg3.tar.bz2")
        with tarfile.open(archive) as tf:
            tf.extractall(MODELS_DIR, filter="data")
        archive.unlink()
    emb_model = _download(EMBEDDING_URL, MODELS_DIR / EMBEDDING_URL.rsplit("/", 1)[-1])
    return seg_model, emb_model


def preload_diarization_models() -> None:
    _ensure_models()


def _read_wav_mono_f32(audio_path: Path) -> np.ndarray:
    with wave.open(str(audio_path), "rb") as wf:
        return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(
            np.float32
        ) / 32768.0


def apply_diarization(
    segments: list[Segment],
    audio_path: Path,
    *,
    num_speakers: int = -1,
    progress: Callable[[float, str], None] | None = None,
) -> list[Segment]:
    """Assign speaker labels to ASR segments using sherpa-onnx.

    Pipeline: pyannote-segmentation-3.0 (ONNX) + WeSpeaker ResNet34 embeddings +
    spectral clustering. All local, no HF token, CPU only.
    """
    try:
        import sherpa_onnx
    except ImportError as exc:
        raise RuntimeError(
            "sherpa-onnx is not installed. Run `uv sync --extra diarization`."
        ) from exc

    seg_model, emb_model = _ensure_models()
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(seg_model), window_shift_ratio=0.1
            ),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(emb_model)),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=num_speakers, threshold=0.5
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("sherpa-onnx diarization config invalid: model files missing?")

    sd = sherpa_onnx.OfflineSpeakerDiarization(config)
    audio = _read_wav_mono_f32(audio_path)

    def _cb(done: int, total: int) -> int:
        if progress and total:
            progress(min(0.99, done / total), f"Diarization {done}/{total}")
        return 0

    result = sd.process(audio, callback=_cb if progress else None).sort_by_start_time()
    turns = [(float(r.start), float(r.end), f"SPEAKER_{int(r.speaker):02d}") for r in result]

    return assign_speaker_turns(segments, turns)


def assign_speaker_turns(
    segments: list[Segment], turns: list[tuple[float, float, str]]
) -> list[Segment]:
    for segment in segments:
        overlaps: dict[str, float] = {}
        for start, end, speaker in turns:
            if start >= segment.end:
                break
            overlap = max(0.0, min(segment.end, end) - max(segment.start, start))
            if overlap:
                overlaps[speaker] = overlaps.get(speaker, 0.0) + overlap
        if overlaps:
            segment.speaker = max(overlaps, key=overlaps.__getitem__)
    return segments


def rename_speakers(segments: list[Segment], names: list[str]) -> list[Segment]:
    """Map auto labels (SPEAKER_00...) to names, most airtime first.

    If fewer names than detected speakers, the rest keep their auto labels.
    """
    if not names:
        return segments
    airtime: dict[str, float] = {}
    for s in segments:
        airtime[s.speaker] = airtime.get(s.speaker, 0.0) + (s.end - s.start)
    ordered = sorted(airtime, key=lambda sp: airtime[sp], reverse=True)
    mapping = {auto: name for auto, name in zip(ordered, names, strict=False)}
    for s in segments:
        s.speaker = mapping.get(s.speaker, s.speaker)
    return segments
