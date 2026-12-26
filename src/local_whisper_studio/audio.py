from __future__ import annotations

import json
import shutil
import subprocess
import sys
import wave
from array import array
from pathlib import Path

# The desktop engine has no console, so Windows would open one for each console tool.
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ensure_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None:
        raise RuntimeError(
            "ffmpeg not found. Install ffmpeg or use Docker mode where ffmpeg is preinstalled."
        )



def preview_filename(track: int | None = None) -> str:
    return "preview.wav" if track is None else f"preview-track-{track}.wav"

def extract_audio_16k_mono(
    source_path: Path, target_path: Path, *, track: int | None = None, seconds: int | None = None
) -> Path:
    ensure_ffmpeg()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(source_path),
        *(["-map", f"0:a:{track}"] if track is not None else []),
        *(["-t", str(seconds)] if seconds is not None else []),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-f",
        "wav",
        str(target_path),
    ]
    proc = subprocess.run(
        cmd, capture_output=True, encoding="utf-8", errors="replace", check=False,
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {proc.stderr[-2000:]}")
    return target_path


def has_audible_audio(path: Path) -> bool:
    """Check 16-bit PCM for a peak above the noise floor."""
    with wave.open(str(path), "rb") as audio:
        while frames := audio.readframes(16_000):
            samples = array("h", frames)
            if sys.byteorder != "little":
                samples.byteswap()
            if max(samples) >= 8 or min(samples) <= -8:
                return True
    return False


def wav_duration(path: Path) -> float | None:
    try:
        with wave.open(str(path), "rb") as audio:
            return audio.getnframes() / audio.getframerate()
    except (OSError, EOFError, wave.Error):
        return None


def media_duration(path: Path) -> float | None:
    if path.suffix.lower() == ".wav":
        return wav_duration(path)
    if shutil.which("ffprobe") is None:
        return None
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-print_format", "json",
            "-show_entries", "format=duration", str(path),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=15,
        creationflags=NO_WINDOW,
    )
    if proc.returncode != 0:
        return None
    try:
        duration = float(json.loads(proc.stdout)["format"]["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None
    return duration if duration > 0 else None
