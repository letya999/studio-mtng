from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Segment

_SENTENCE_END_RE = re.compile(r"[.!?…]\s+$")


@dataclass(slots=True)
class Chunk:
    start: float
    end: float
    text: str
    speakers: list[str]
    segment_count: int


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def split_into_semantic_chunks(
    segments: list[Segment],
    *,
    max_chars: int = 1200,
    max_gap_seconds: float = 4.0,
    prefer_sentence_boundary: bool = True,
) -> list[Chunk]:
    """Build readable chunks from timestamped segments.

    The algorithm is deliberately deterministic and testable:
    - keep chronological order;
    - start a new chunk on large pauses;
    - start a new chunk when the next segment would exceed max_chars;
    - prefer sentence-like boundaries when available.
    """
    chunks: list[Chunk] = []
    current: list[Segment] = []

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = normalize_text(" ".join(s.text for s in current))
        speakers = sorted({s.speaker for s in current})
        chunks.append(
            Chunk(
                start=current[0].start,
                end=current[-1].end,
                text=text,
                speakers=speakers,
                segment_count=len(current),
            )
        )
        current = []

    for segment in segments:
        segment.text = normalize_text(segment.text)
        if not segment.text:
            continue

        if not current:
            current.append(segment)
            continue

        prev = current[-1]
        current_text = normalize_text(" ".join(s.text for s in current))
        next_len = len(current_text) + 1 + len(segment.text)
        gap = max(0.0, segment.start - prev.end)
        has_sentence_boundary = bool(_SENTENCE_END_RE.search(prev.text))

        should_flush = gap >= max_gap_seconds or next_len > max_chars
        if prefer_sentence_boundary and next_len > max_chars * 0.75 and has_sentence_boundary:
            should_flush = True

        if should_flush:
            flush()
        current.append(segment)

    flush()
    return chunks
