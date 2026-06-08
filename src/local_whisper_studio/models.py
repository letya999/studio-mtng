from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class Word:
    start: float
    end: float
    word: str
    probability: float | None = None


@dataclass(slots=True)
class Segment:
    start: float
    end: float
    text: str
    speaker: str = "SPEAKER_00"
    words: list[Word] = field(default_factory=list)


@dataclass(slots=True)
class Transcript:
    source_path: str
    language: str
    duration: float | None
    model_name: str
    segments: list[Segment]
    metadata: dict[str, Any] = field(default_factory=dict)
