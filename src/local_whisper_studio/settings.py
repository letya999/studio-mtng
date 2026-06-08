from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT_DIR / "data"
RECORDINGS_DIR = Path(os.getenv("LWS_RECORDINGS_DIR", DATA_DIR / "recordings"))
OUTPUTS_DIR = Path(os.getenv("LWS_OUTPUTS_DIR", DATA_DIR / "outputs"))
MODELS_DIR = Path(os.getenv("LWS_MODELS_DIR", DATA_DIR / "models"))

SUPPORTED_EXTENSIONS = {
    ".mp3",
    ".mp4",
    ".m4a",
    ".wav",
    ".webm",
    ".ogg",
    ".flac",
    ".aac",
    ".mov",
    ".mkv",
}

DEFAULT_MODEL = os.getenv("LWS_DEFAULT_MODEL", "medium")
DEFAULT_LANGUAGE = os.getenv("LWS_DEFAULT_LANGUAGE", "ru")
DEFAULT_DEVICE = os.getenv("LWS_DEFAULT_DEVICE", "auto")
DEFAULT_COMPUTE_TYPE = os.getenv("LWS_DEFAULT_COMPUTE_TYPE", "int8")


@dataclass(frozen=True)
class AppPaths:
    root_dir: Path = ROOT_DIR
    data_dir: Path = DATA_DIR
    recordings_dir: Path = RECORDINGS_DIR
    outputs_dir: Path = OUTPUTS_DIR
    models_dir: Path = MODELS_DIR

    def ensure(self) -> None:
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)


PATHS = AppPaths()
