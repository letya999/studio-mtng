from __future__ import annotations

import contextlib
import math
import unicodedata
import wave
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from itertools import combinations
from pathlib import Path

import numpy as np

from ..diarization import EMBEDDING_URL, SpeakerTimeline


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


def _clean_intervals(start, end, speaker, turns):
    if not turns or speaker == "UNKNOWN":
        return [(start, end)] if not turns else []
    intervals = []
    for left, right, label in turns:
        if left >= end:
            break
        if label == speaker and right > start:
            intervals.append((max(start, left), min(end, right)))
    for left, right, label in turns:
        if left >= end:
            break
        if label != speaker and right > start:
            intervals = [
                side for a, b in intervals
                for side in ((a, min(b, left)), (max(a, right), b))
                if side[1] - side[0] >= 1.5
            ]
    return intervals


def _clip_signal(wav, start, end):
    wav.setpos(min(round(start * 16000), wav.getnframes()))
    pcm = np.frombuffer(wav.readframes(round((end - start) * 16000)), dtype="<i2")
    frame_count = len(pcm) // 480
    if frame_count < 50 or np.mean(np.abs(pcm.astype(np.int32)) >= 32700) > 0.015:
        return None
    samples = pcm.astype(np.float32) / 32768.0
    frames = samples[: frame_count * 480].reshape((-1, 480))
    rms = np.sqrt(np.mean((frames - frames.mean(axis=1, keepdims=True)) ** 2, axis=1))
    level = float(np.quantile(rms, 0.85))
    if level < 0.002:
        return None
    speech = rms >= max(0.0015, level * 0.12)
    if np.mean(speech) < 0.50:
        return None
    noise = float(np.quantile(rms, 0.15))
    contrast = min(1.0, max(0.0, (level - noise) / max(level, 0.001)))
    quality = 0.70 * float(np.mean(speech)) + 0.20 * contrast + 0.10 * min(1.0, len(pcm) / 80000)
    return samples, quality


def _open_voice_audio(stack, path):
    if path is None:
        return None
    with contextlib.suppress(OSError, EOFError, wave.Error):
        audio = stack.enter_context(wave.open(str(path), "rb"))  # noqa: SIM115
        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (16000, 1, 2):
            return audio
    return None


def voice_clips(segments, names, overrides, *, audio=None, turns=(), excluded=()):
    grouped = defaultdict(list)
    for index, segment in enumerate(segments):
        if not segment.get("text", "").strip():
            continue
        label = segment["speaker"]
        person = overrides.get(str(index)) or names.get(label)
        start, end = float(segment["start"]), float(segment["end"])
        if not person or not math.isfinite(start) or not math.isfinite(end) or start < 0:
            continue
        if end - start >= 1.5:
            grouped[person].append((start, end, label))
    blocked = defaultdict(list)
    for clip in excluded:
        blocked[clip["person_id"]].append((clip["start"], clip["end"]))
    # shortcut: bound CPU by sampling up to 36 consecutive source segments per voice.
    clips = []
    with contextlib.ExitStack() as stack:
        wav = _open_voice_audio(stack, audio)
        for person, intervals in grouped.items():
            step = max(1, math.ceil(len(intervals) / 36))
            reviewed = []
            for start, end, label in intervals[::step]:
                clean = _clean_intervals(start, end, label, turns)
                if sum(right - left for left, right in clean) < (end - start) * 0.6:
                    continue
                for left, right in clean:
                    if right - left < 1.5:
                        continue
                    windows = {round(left, 3), round(max(left, right - 6), 3)}
                    for begin in sorted(windows):
                        finish = min(right, begin + 6)
                        if any(
                            min(finish, b) - max(begin, a) >= (finish - begin) * 0.5
                            for a, b in blocked[person]
                        ):
                            continue
                        signal = _clip_signal(wav, begin, finish) if wav else None
                        if wav and signal is None:
                            continue
                        quality = signal[1] if signal else None
                        reviewed.append((person, begin, finish, quality))
            reviewed.sort(key=lambda clip: (
                -(clip[3] if clip[3] is not None else 0), clip[1], -(clip[2] - clip[1])
            ))
            selected = []
            for clip in reviewed:
                _, start, end, _ = clip
                if any(min(end, other[2]) > max(start, other[1]) for other in selected):
                    continue
                selected.append(clip)
                if len(selected) == 3:
                    break
            clips.extend(selected)
    return clips

def carry_names(old_segments, new_segments, names, overrides) -> tuple[dict, dict]:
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


def carry_line_edits(edits, origins, old_segments, new_segments, old_names):
    mapping: dict[str, Counter[str]] = defaultdict(Counter)
    for old, new in zip(old_segments, new_segments, strict=True):
        if old["speaker"] != "UNKNOWN" and new["speaker"] != "UNKNOWN":
            mapping[old["speaker"]][new["speaker"]] += max(0, new["end"] - new["start"])
    result = {}
    for index, origin in enumerate(origins):
        if str(origin) not in edits:
            continue
        edit = dict(edits[str(origin)])
        if label := edit.pop("speaker_id", None):
            votes = mapping.get(label)
            if label in old_names:
                edit["person"] = old_names[label]
            elif votes and (winner := votes.most_common(1)[0])[1] * 3 >= votes.total() * 2:
                edit["speaker_id"] = winner[0]
            else:
                edit["unnamed"] = True
        result[str(index)] = edit
    return result


def unit_vector(values) -> np.ndarray | None:
    vector = np.asarray(values, dtype=np.float32)
    if vector.ndim != 1 or not np.isfinite(vector).all():
        return None
    length = np.linalg.norm(vector)
    return vector / length if length > 0 else None


@dataclass(frozen=True)
class VoiceMatch:
    person_id: str
    score: float
    automatic: bool


def match_voice(vectors, examples, preferred=()) -> VoiceMatch | None:
    def evidence(references, vector):
        per_meeting = {}
        for meeting, reference in references:
            score = float(vector @ reference)
            per_meeting[meeting] = max(score, per_meeting.get(meeting, -1.0))
        scores = sorted(per_meeting.values(), reverse=True)
        if len(scores) == 1 and len(references) > 1:
            scores = sorted(
                (float(vector @ reference) for _, reference in references), reverse=True
            )
        return float(np.mean(scores[:2]))

    ranked = []
    for person, references in examples.items():
        if not vectors or not references:
            continue
        scores = [evidence(references, vector) for vector in vectors]
        median = float(np.median(scores))
        ranked.append((median, person, scores))
    ranked.sort(key=lambda row: row[0], reverse=True)
    if not ranked:
        return None
    score, person, scores = ranked[0]
    margin = score - ranked[1][0] if len(ranked) > 1 else 1.0
    if score < (0.75 if person in preferred else 0.78) or margin < 0.07:
        return None
    other_scores = [row[2] for row in ranked[1:]]
    # shortcut: conservative local thresholds until validated on a larger set of independent voices.
    cross_profile = max((
        float(reference @ other)
        for _, reference in examples[person]
        for _, other_person, _ in ranked[1:]
        for _, other in examples[other_person]
    ), default=1.0)
    automatic = (
        len({meeting for meeting, _ in examples[person]}) >= 2
        and len(scores) >= 2
        and bool(other_scores)
        and min(scores) >= max(0.87, cross_profile + 0.035)
        and all(
            value - max(row[index] for row in other_scores) >= 0.10
            for index, value in enumerate(scores)
        )
        and all(float(left @ right) >= 0.8 for left, right in combinations(vectors, 2))
    )
    return VoiceMatch(person, score, automatic)


def read_embedding(extractor, path: Path, start: float, end: float) -> np.ndarray | None:
    with contextlib.ExitStack() as stack:
        audio = _open_voice_audio(stack, path)
        return _window_embedding(extractor, audio, start, end) if audio else None


def _window_embedding(extractor, audio, start, end):
    signal = _clip_signal(audio, start, end)
    if signal is not None:
        stream = extractor.create_stream()
        stream.accept_waveform(16000, signal[0])
        stream.input_finished()
        if extractor.is_ready(stream):
            return unit_vector(extractor.compute(stream))
    return None


def _voice_projection(vector, center):
    return unit_vector(vector - float(vector @ center) * center)


class ProfileMatcher:
    def __init__(self, profiles):
        self.center = unit_vector(np.mean([
            np.mean([vector for _, vector in samples], axis=0) for samples in profiles.values()
        ], axis=0))
        self.profiles = {}
        if self.center is None:
            return
        for person, samples in profiles.items():
            projected = [(recording, raw, direction) for recording, raw in samples
                         if (direction := _voice_projection(raw, self.center)) is not None]
            # A clip that disagrees with every other session may contain a different voice.
            consistent = [clip for clip in projected if any(
                other[0] != clip[0] and float(clip[2] @ other[2]) >= 0.25 for other in projected
            )]
            self.profiles[person] = consistent or projected

    def identify(self, vector):
        if self.center is None or (direction := _voice_projection(vector, self.center)) is None:
            return None
        ranked = []
        for person, references in self.profiles.items():
            sessions = {}
            for recording, raw, reference in references:
                score = float(direction @ reference), float(vector @ raw)
                if score > sessions.get(recording, (-2, -2)):
                    sessions[recording] = score
            if sessions:
                support = sorted(sessions.values(), reverse=True)[:2]
                centered, raw = np.mean(support, axis=0)
                ranked.append((centered, raw, person, support))
        if len(ranked) < 2:
            return None
        ranked.sort(reverse=True)
        score, raw, person, support = ranked[0]
        # shortcut: thresholds tuned on local spot checks; calibrate on labeled Russian calls.
        if (len(support) == 2 and support[-1][0] >= 0.28 and raw >= 0.86
                and score >= 0.52 and score - ranked[1][0] >= 0.15):
            return person
        return None


def _classify_lines(segments, timeline, identify):
    recognized = {}
    overlapping = set()
    for index, line in enumerate(segments):
        start, end = line["start"], line["end"]
        duration = end - start
        if not line.get("text", "").strip() or duration <= 0:
            continue
        mixed = timeline.overlap(start, end)
        if mixed >= min(0.6, duration * 0.4):
            overlapping.add(index)
            continue
        if identify is None:
            continue
        speaker = timeline.speaker(start, end)
        windows = [(a, b) for a, b, label in timeline.exclusive(start, end) if label == speaker]
        if sum(b - a for a, b in windows) < 0.72 * duration:
            continue
        identity = set()
        for left, right in windows:
            length = right - left
            if length < 2.4:
                continue
            count = math.ceil(length / 5)
            size = length / count
            for step in range(count):
                identity.add(identify(left + size * step, left + size * (step + 1)))
        if len(identity) == 1 and None not in identity:
            recognized[index] = identity.pop()
    return recognized, overlapping


@dataclass(frozen=True)
class VoiceAnalysis:
    matches: dict[str, VoiceMatch] = field(default_factory=dict)
    clips: list = field(default_factory=list)
    recognized: dict[int, str] = field(default_factory=dict)
    overlapping: set[int] = field(default_factory=set)


def _voice_extractor(paths):
    model = paths.models_dir / EMBEDDING_URL.rsplit("/", 1)[-1]
    if not model.is_file():
        return None

    import sherpa_onnx

    return sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=1, provider="cpu")
    )


def _reference_embedding(store, paths, extractor, reference):
    if reference["embedding"] is not None:
        return unit_vector(reference["embedding"])
    source = paths.recordings_dir / reference["job_id"] / "audio_16k_mono.wav"
    embedding = read_embedding(extractor, source, reference["start"], reference["end"])
    if embedding is not None:
        store.cache_voice_example(reference, embedding.tolist())
    return embedding


def prepare_voice_profiles(store, paths, interrupted) -> bool:
    references = [ref for ref in store.voice_examples(exclude="", limit=8)
                  if ref["embedding"] is None]
    if not references or (extractor := _voice_extractor(paths)) is None:
        return True
    for reference in references:
        if interrupted():
            return False
        _reference_embedding(store, paths, extractor, reference)
    return True


def voice_suggestions(store, paths, job_id, segments, turns=(), preferred=()):
    audio = paths.recordings_dir / job_id / "audio_16k_mono.wav"
    labels = {row["speaker"]: row["speaker"] for row in segments if row["speaker"] != "UNKNOWN"}
    clips = voice_clips(segments, labels, {}, audio=audio, turns=turns)
    references = store.voice_examples(exclude=job_id, limit=8)
    timeline = SpeakerTimeline(turns)
    if not references or (extractor := _voice_extractor(paths)) is None:
        _, overlapping = _classify_lines(segments, timeline, None) if turns else ({}, set())
        return VoiceAnalysis(clips=clips, overlapping=overlapping)

    known = defaultdict(list)
    for reference in references:
        embedding = _reference_embedding(store, paths, extractor, reference)
        if embedding is not None and len(embedding) == extractor.dim:
            known[reference["person_id"]].append((reference["job_id"], embedding))
    candidates = defaultdict(list)
    for label, start, end, _ in clips:
        if (embedding := read_embedding(extractor, audio, start, end)) is not None:
            candidates[label].append(embedding)
    matches = {
        label: match for label, vectors in candidates.items()
        if (match := match_voice(vectors, known, preferred)) is not None
    }
    claims = Counter(match.person_id for match in matches.values())
    for label, match in matches.items():
        if match.automatic and claims[match.person_id] > 1:
            matches[label] = replace(match, automatic=False)
    if not turns:
        return VoiceAnalysis(matches, clips)
    with contextlib.ExitStack() as stack:
        wav = _open_voice_audio(stack, audio)
        matcher = ProfileMatcher(known) if known and wav is not None else None

        def identify(start, end):
            vector = _window_embedding(extractor, wav, start, end)
            return matcher.identify(vector) if vector is not None else None

        recognized, overlapping = _classify_lines(segments, timeline, identify if matcher else None)
    for index, person in recognized.items():
        label = segments[index]["speaker"]
        if label in matches and matches[label].person_id != person:
            del matches[label]
    return VoiceAnalysis(matches, clips, recognized, overlapping)
