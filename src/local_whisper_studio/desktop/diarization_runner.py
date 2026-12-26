from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..audio import NO_WINDOW
from ..diarization import apply_diarization
from ..storage import transcript_from_dict, transcript_to_dict

Progress = Callable[[float], None]


def diarization_command(
    data: Path,
    audio: Path,
    speech: Path,
    output: Path,
    speaker_count: int,
    *,
    executable: str | None = None,
    frozen: bool | None = None,
) -> list[str]:
    executable = executable or sys.executable
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    arguments = [
        "--data", str(data),
        "--diarize-worker",
        "--audio", str(audio),
        "--speech", str(speech),
        "--output", str(output),
        "--speaker-count", str(speaker_count),
    ]
    if frozen:
        return [executable, *arguments]
    return [executable, "-m", "local_whisper_studio.desktop.worker", *arguments]


def run_diarization_worker(audio: Path, speech: Path, output: Path, speaker_count: int) -> None:
    raw = json.loads(speech.read_text(encoding="utf-8"))
    transcript = transcript_from_dict(raw)
    for segment in transcript.segments:
        segment.speaker = "UNKNOWN"
    last = -1

    def progress(value: float, _: str) -> None:
        nonlocal last
        percent = max(0, min(100, int(value * 100)))
        if percent != last:
            last = percent
            print(json.dumps({"progress": percent / 100}), flush=True)

    turns: list[tuple[float, float, str]] = []
    apply_diarization(
        transcript.segments,
        audio,
        num_speakers=speaker_count,
        progress=progress,
        on_turns=turns.extend,
    )
    transcript.metadata["speaker_turns"] = turns
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".part")
    temporary.write_text(
        json.dumps(transcript_to_dict(transcript), ensure_ascii=False), encoding="utf-8"
    )
    temporary.replace(output)
    if last < 100:
        print(json.dumps({"progress": 1}), flush=True)


def _error_tail(path: Path) -> str:
    try:
        return path.read_bytes()[-3000:].decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


def run_diarization_process(
    data: Path,
    audio: Path,
    speech: Path,
    output: Path,
    speaker_count: int,
    progress: Progress,
    *,
    popen: Callable[..., subprocess.Popen] = subprocess.Popen,
    on_start: Callable[[subprocess.Popen], None] | None = None,
) -> subprocess.Popen:
    output.unlink(missing_ok=True)
    errors = output.with_name(output.name + ".stderr")
    errors.write_bytes(b"")
    command = diarization_command(data, audio, speech, output, speaker_count)
    with errors.open("wb") as error_output:
        try:
            creationflags = NO_WINDOW | (
                getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0) if os.name == "nt" else 0
            )
            process: subprocess.Popen = popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=error_output,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
        except OSError as exc:
            raise RuntimeError("Could not start the speaker separation worker.") from exc
        if on_start:
            on_start(process)
        try:
            if process.stdout is not None:
                for line in process.stdout:
                    try:
                        row: Any = json.loads(line)
                    except ValueError:
                        continue
                    value = row.get("progress")
                    if isinstance(value, int | float):
                        progress(max(0.0, min(1.0, float(value))))
            code = process.wait()
        except BaseException:
            process.kill()
            process.wait()
            raise
    if code:
        detail = _error_tail(errors)
        errors.unlink(missing_ok=True)
        message = "Speaker separation failed."
        if detail:
            message += " " + detail[-500:]
        raise RuntimeError(message)
    if not output.is_file():
        errors.unlink(missing_ok=True)
        raise RuntimeError("Speaker separation finished without a transcript file.")
    errors.unlink(missing_ok=True)
    return process
