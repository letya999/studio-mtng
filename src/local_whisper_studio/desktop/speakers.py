from __future__ import annotations

import contextlib
import math
import unicodedata
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np

from ..diarization import EMBEDDING_URL


def person_key(name: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def clean_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError("Enter a speaker name.")
    return " ".join(name.split())[:160]


def clean_email(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Enter a valid email address.")
    email = value.strip().casefold()
    parts = email.split("@")
    if (
        len(email) > 254 or len(parts) != 2 or not all(parts)
        or any(c.isspace() or ord(c) < 32 for c in email)
    ):
        raise ValueError("Enter a valid email address.")
    return email


def voice_clips(segments, names, overrides) -> list[tuple[str, float, float]]:
    grouped = defaultdict(list)
    for index, segment in enumerate(segments):
        speaker = segment["speaker"]
        correction = overrides.get(str(index))
        name = correction or names.get(speaker)
        if not name or (speaker == "UNKNOWN" and not correction):
            continue
        start, end = float(segment["start"]), float(segment["end"])
        if math.isfinite(start) and math.isfinite(end) and start >= 0 and end - start >= 1.5:
            grouped[name].append((start, end, bool(correction)))
    clips = []
    for name, intervals in grouped.items():
        preferred = sorted(intervals, key=lambda clip: (not clip[2], clip[0] - clip[1]))[:3]
        for start, end, _ in preferred:
            clips.append((name, start, min(end, start + 8)))
    return clips


def carry_names(old_segments, new_segments, names, overrides) -> tuple[dict, dict]:
    # The diarization worker keeps the ASR segment indices and changes only the cluster labels.
    seen = defaultdict(set)
    unassigned = set()
    for old, new in zip(old_segments, new_segments, strict=True):
        if name := names.get(old["speaker"]):
            seen[new["speaker"]].add(name)
        else:
            unassigned.add(new["speaker"])
    carried = {
        label: next(iter(people)) for label, people in seen.items()
        if label != "UNKNOWN" and label not in unassigned and len(people) == 1
    }
    per_segment = dict(overrides)
    for index, (old, new) in enumerate(zip(old_segments, new_segments, strict=True)):
        if (name := names.get(old["speaker"])) and carried.get(new["speaker"]) != name:
            per_segment.setdefault(str(index), name)
    return carried, per_segment


def unit_vector(values) -> np.ndarray | None:
    vector = np.asarray(values, dtype=np.float32)
    if vector.ndim != 1 or not np.isfinite(vector).all():
        return None
    length = np.linalg.norm(vector)
    return vector / length if length > 0 else None


def suggest_name(embedding: np.ndarray, examples: dict[str, list[np.ndarray]]) -> str | None:
    scores = sorted(
        ((max(float(embedding @ example) for example in vectors), name)
         for name, vectors in examples.items() if vectors),
        reverse=True,
    )
    # shortcut: conservative cosine and margin thresholds until calibrated on labeled meetings.
    if not scores or scores[0][0] < 0.75:
        return None
    if len(scores) > 1 and scores[0][0] - scores[1][0] < 0.10:
        return None
    return scores[0][1]


def read_embedding(extractor, path: Path, start: float, end: float) -> np.ndarray | None:
    with contextlib.suppress(OSError, EOFError, wave.Error):
        with wave.open(str(path), "rb") as audio:
            if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (16000, 1, 2):
                return None
            audio.setpos(min(round(start * 16000), audio.getnframes()))
            samples = np.frombuffer(audio.readframes(round((end - start) * 16000)), dtype="<i2")
        if len(samples) < 24000:
            return None
        stream = extractor.create_stream()
        stream.accept_waveform(16000, samples.astype(np.float32) / 32768)
        stream.input_finished()
        if extractor.is_ready(stream):
            return unit_vector(extractor.compute(stream))
    return None


def voice_suggestions(store, paths, job_id: str, segments) -> dict[str, str]:
    references = store.voice_examples(exclude=job_id, limit=60)
    model = paths.models_dir / EMBEDDING_URL.rsplit("/", 1)[-1]
    if not references or not model.is_file():
        return {}

    import sherpa_onnx

    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=1, provider="cpu")
    )
    known = defaultdict(list)
    for reference in references:
        name = reference["name"]
        vector = reference["embedding"]
        if vector is not None:
            embedding = unit_vector(vector)
        else:
            audio = paths.recordings_dir / reference["job_id"] / "audio_16k_mono.wav"
            embedding = read_embedding(extractor, audio, reference["start"], reference["end"])
            if embedding is not None:
                store.cache_voice_example(reference, embedding.tolist())
        if embedding is not None and len(embedding) == extractor.dim:
            known[name].append(embedding)
    if not known:
        return {}

    candidates = defaultdict(list)
    labels = {row["speaker"]: row["speaker"] for row in segments if row["speaker"] != "UNKNOWN"}
    audio = paths.recordings_dir / job_id / "audio_16k_mono.wav"
    for label, start, end in voice_clips(segments, labels, {}):
        if (embedding := read_embedding(extractor, audio, start, end)) is not None:
            candidates[label].append(embedding)
    suggestions = {}
    for label, vectors in candidates.items():
        candidate = unit_vector(np.mean(vectors, axis=0))
        if candidate is not None and (name := suggest_name(candidate, known)):
            suggestions[label] = name
    return suggestions
