from __future__ import annotations

import tarfile
import tempfile
import urllib.request
import wave
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable
from itertools import groupby
from pathlib import Path

import numpy as np

from .models import Segment, Word
from .settings import INFERENCE_THREADS, MODELS_DIR

SEGMENTATION_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
)
EMBEDDING_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx"
)
Turn = tuple[float, float, str]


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
    on_turns: Callable[[list[Turn]], None] | None = None,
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
            num_threads=INFERENCE_THREADS, provider="cpu",
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(seg_model), window_shift_ratio=0.1
            ),
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(emb_model), num_threads=INFERENCE_THREADS, provider="cpu",
        ),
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
    turns = speech_supported_turns(
        segments, [(float(r.start), float(r.end), str(r.speaker)) for r in result], num_speakers,
    )
    if on_turns:
        on_turns(turns)

    return assign_speaker_turns(segments, turns)


def speech_supported_turns(
    segments: list[Segment], turns: list[Turn], num_speakers: int,
) -> list[Turn]:
    windows = []
    for segment in segments:
        if not segment.text.strip() or segment.end <= segment.start:
            continue
        words = [
            (max(segment.start, word.start - 0.12),
             min(segment.end, max(word.start, word.end) + 0.30))
            for word in segment.words if segment.start <= word.start < segment.end
        ]
        windows.extend(words or [(segment.start, segment.end)])
    speech: list[tuple[float, float]] = []
    for start, end in sorted(windows):
        if speech and start <= speech[-1][1]:
            speech[-1] = (speech[-1][0], max(end, speech[-1][1]))
        else:
            speech.append((start, end))
    ends = [end for _, end in speech]
    total: Counter[str] = Counter()
    longest: Counter[str] = Counter()
    supported: list[Turn] = []
    for start, end, speaker in sorted(turns):
        if end - start < 0.35:
            continue
        duration = 0.0
        for index in range(bisect_right(ends, start), len(speech)):
            left, right = speech[index]
            if left >= end:
                break
            duration += min(end, right) - max(start, left)
        if duration > 0:
            supported.append((start, end, speaker))
            total[speaker] += duration
            longest[speaker] = max(longest[speaker], duration)
    ranked = [
        speaker for speaker, duration in total.most_common()
        if longest[speaker] >= 0.8 or (duration >= 2 and longest[speaker] >= 0.45)
    ]
    allowed = set(ranked[:num_speakers] if num_speakers > 0 else ranked)
    speech_labels = set(ranked)
    labels: dict[str, str] = {}
    return [
        (start, end, labels.setdefault(speaker, f"SPEAKER_{len(labels):02d}")
         if speaker in allowed else "UNKNOWN")
        for start, end, speaker in supported if speaker in speech_labels
    ]


class SpeakerTimeline:
    def __init__(self, turns: list[Turn]) -> None:
        self.regions: list[Turn] = []
        self.overlaps: list[Turn] = []
        events = sorted(
            boundary for start, end, speaker in turns if end > start
            for boundary in ((start, speaker, 1), (end, speaker, -1))
        )
        active: Counter[str] = Counter()
        previous = 0.0
        for when, group in groupby(events, key=lambda event: event[0]):
            if len(active) == 1 and "UNKNOWN" not in active and when > previous:
                label = next(iter(active))
                if self.regions and self.regions[-1][1:] == (previous, label):
                    self.regions[-1] = (self.regions[-1][0], when, label)
                else:
                    self.regions.append((previous, when, label))
            elif len(active) > 1 and when > previous:
                self.overlaps.append((previous, when, "UNKNOWN"))
            for _, speaker, delta in group:
                active[speaker] += delta
                if not active[speaker]:
                    del active[speaker]
            previous = when
        self.ends = [end for _, end, _ in self.regions]
        self.overlap_ends = [end for _, end, _ in self.overlaps]

    @staticmethod
    def _within(regions, ends, start, end):
        for index in range(bisect_right(ends, start), len(regions)):
            left, right, speaker = regions[index]
            if left >= end:
                break
            yield max(start, left), min(end, right), speaker

    def exclusive(self, start: float, end: float):
        return self._within(self.regions, self.ends, start, end)

    def overlap(self, start: float, end: float) -> float:
        return sum(b - a for a, b, _ in self._within(self.overlaps, self.overlap_ends, start, end))

    def speaker(self, start: float, end: float) -> str:
        overlaps: Counter[str] = Counter()
        for left, right, speaker in self.exclusive(start, end):
            overlaps[speaker] += right - left
        best = overlaps.most_common(2)
        if not best or best[0][1] < (end - start) * 0.45:
            return "UNKNOWN"
        speaker, duration = best[0]
        if len(best) == 2:
            other = best[1][1]
            if other >= duration * 0.7 or (other >= 0.7 and other * 4 > duration):
                return "UNKNOWN"
        return speaker


def assign_speaker_turns(segments: list[Segment], turns: list[Turn]) -> list[Segment]:
    timeline = SpeakerTimeline(turns)
    for segment in segments:
        segment.speaker = (
            timeline.speaker(segment.start, segment.end) if segment.text.strip() else "UNKNOWN"
        )
    return segments


def split_speaker_segment(segment: Segment, timeline: SpeakerTimeline) -> list[Segment]:
    groups: list[list[Word]] = []
    rendered = "".join(word.word.replace("▁", " ") for word in segment.words)
    if rendered.strip() != segment.text.strip():
        return [segment]
    for word in segment.words:
        text = word.word.replace("▁", " ")
        if not groups or (text[:1].isspace() and text.strip()):
            groups.append([])
        groups[-1].append(word)
    if len(groups) < 2:
        return [segment]
    starts = [max(segment.start, group[0].start) for group in groups] + [segment.end]
    if any(left >= right for left, right in zip(starts, starts[1:], strict=False)):
        return [segment]
    labels = [
        timeline.speaker(start, min(starts[index + 1], max(start + 0.15, group[-1].end + 0.15)))
        for index, (start, group) in enumerate(zip(starts, groups, strict=False))
    ]
    parts: list[Segment] = []
    first = 0
    for label, run in groupby(labels):
        size = sum(1 for _ in run)
        last = first + size
        tokens = [word for group in groups[first:last] for word in group]
        text = "".join(word.word.replace("▁", " ") for word in tokens).strip()
        start = segment.start if first == 0 else starts[first]
        if size == 1 and starts[last] - starts[first] < 0.6:
            label = "UNKNOWN"
        parts.append(Segment(start, starts[last], text, label, tokens))
        first = last
    if len({part.speaker for part in parts} - {"UNKNOWN"}) < 2:
        return [segment]
    return parts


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
