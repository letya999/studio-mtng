"""Compatibility entry point for authors building only calendar plugins."""

import runpy
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.argv[1:1] = ["--type", "calendar"]
    runpy.run_path(str(Path(__file__).resolve().parents[2] / "scripts/build-plugins.py"),
                   run_name="__main__")
