from __future__ import annotations

import csv
import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from .chunking import Chunk, split_into_semantic_chunks
from .models import Segment, Transcript, Word
from .settings import OUTPUTS_DIR, RECORDINGS_DIR, SUPPORTED_EXTENSIONS
from .timecode import format_range

_RU_TRANSLIT = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "i",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "c",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "iu",
        "я": "ia",
    }
)


def safe_stem(filename: str) -> str:
    stem = (Path(filename).stem or "recording").lower().translate(_RU_TRANSLIT)
    stem = re.sub(r"[^a-z0-9]+", "-", stem).strip("-")
    return stem[:80].strip("-") or "recording"


def create_job_dir(original_filename: str, recordings_dir: Path = RECORDINGS_DIR) -> Path:
    now = datetime.now().strftime("%Y%m%d-%H%M%S")
    job_id = f"{now}-{safe_stem(original_filename)}-{uuid.uuid4().hex[:8]}"
    path = recordings_dir / job_id
    path.mkdir(parents=True, exist_ok=False)
    return path


def save_upload(file_obj, original_filename: str, job_dir: Path) -> Path:
    suffix = Path(original_filename).suffix.lower()
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file extension: {suffix}")
    destination = job_dir / f"source{suffix}"
    with destination.open("wb") as f:
        if hasattr(file_obj, "getbuffer"):
            f.write(file_obj.getbuffer())
        else:
            shutil.copyfileobj(file_obj, f)
    return destination


def transcript_to_dict(transcript: Transcript, chunks: list[Chunk] | None = None) -> dict:
    return {
        "source_path": transcript.source_path,
        "language": transcript.language,
        "duration": transcript.duration,
        "model_name": transcript.model_name,
        "metadata": transcript.metadata,
        "segments": [
            {
                "start": s.start,
                "end": s.end,
                "timecode": format_range(s.start, s.end),
                "speaker": s.speaker,
                "text": s.text,
                "words": [
                    {
                        "start": w.start,
                        "end": w.end,
                        "word": w.word,
                        "probability": w.probability,
                    }
                    for w in s.words
                ],
            }
            for s in transcript.segments
        ],
        "chunks": [
            {
                "start": c.start,
                "end": c.end,
                "timecode": format_range(c.start, c.end),
                "speakers": c.speakers,
                "segment_count": c.segment_count,
                "text": c.text,
            }
            for c in (chunks or [])
        ],
    }


def transcript_from_dict(data: dict) -> Transcript:
    metadata = dict(data.get("metadata", {}))
    legacy_timing = metadata.get("engine") == "onnx-asr" and "word_timestamps" not in metadata
    segments = []
    for raw in data.get("segments", []):
        start = float(raw["start"])
        words = [Word(**word) for word in raw.get("words", [])]
        if legacy_timing:
            for word in words:
                word.start += start
                word.end += start
        segments.append(
            Segment(
                start=start,
                end=float(raw["end"]),
                speaker=raw.get("speaker", "SPEAKER_00"),
                text=raw.get("text", ""),
                words=words,
            )
        )
    if legacy_timing:
        metadata["word_timestamps"] = "recording"
    return Transcript(
        source_path=data.get("source_path", ""),
        language=data.get("language", ""),
        duration=data.get("duration"),
        model_name=data.get("model_name", ""),
        segments=segments,
        metadata=metadata,
    )


def write_outputs(transcript: Transcript, output_dir: Path | None = None) -> dict[str, Path]:
    base_dir = output_dir or OUTPUTS_DIR / Path(transcript.source_path).parent.name
    base_dir.mkdir(parents=True, exist_ok=True)
    chunks = split_into_semantic_chunks(transcript.segments)
    payload = transcript_to_dict(transcript, chunks)

    json_path = base_dir / "transcript.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    txt_path = base_dir / "transcript.txt"
    txt_path.write_text(render_txt(transcript), encoding="utf-8")

    md_path = base_dir / "transcript.md"
    md_path.write_text(render_markdown(transcript, chunks), encoding="utf-8")

    csv_path = base_dir / "segments.csv"
    _write_csv(
        csv_path, [{k: v for k, v in row.items() if k != "words"} for row in payload["segments"]]
    )

    chunks_csv_path = base_dir / "chunks.csv"
    _write_csv(chunks_csv_path, payload["chunks"])

    return {
        "json": json_path,
        "txt": txt_path,
        "md": md_path,
        "segments_csv": csv_path,
        "chunks_csv": chunks_csv_path,
    }


def render_txt(transcript: Transcript) -> str:
    lines = []
    for segment in transcript.segments:
        lines.append(
            f"[{format_range(segment.start, segment.end)}] {segment.speaker}: {segment.text}"
        )
    return "\n".join(lines) + "\n"


def render_markdown(transcript: Transcript, chunks: list[Chunk] | None = None) -> str:
    chunks = chunks if chunks is not None else split_into_semantic_chunks(transcript.segments)
    lines = [
        "# Transcript",
        "",
        f"Source: `{transcript.source_path}`",
        f"Model: `{transcript.model_name}`",
        "",
    ]
    lines.append("## Semantic chunks")
    lines.append("")
    for index, chunk in enumerate(chunks, start=1):
        speakers = ", ".join(chunk.speakers)
        lines.append(f"### Chunk {index} · {format_range(chunk.start, chunk.end)} · {speakers}")
        lines.append("")
        lines.append(chunk.text)
        lines.append("")
    lines.append("## Segments")
    lines.append("")
    for segment in transcript.segments:
        lines.append(
            f"- **{format_range(segment.start, segment.end)} · {segment.speaker}**: {segment.text}"
        )
    lines.append("")
    return "\n".join(lines)


def _write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
