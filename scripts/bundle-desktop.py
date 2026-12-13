from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    package = root / "apps" / "desktop"
    runtime = package / "resources" / "runtime"
    ffmpeg = args.ffmpeg or shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("Install FFmpeg or use --ffmpeg PATH before bundling the desktop app.")
    executable = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    ffmpeg = Path(ffmpeg).resolve(strict=True)
    tools = runtime / "tools"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ffmpeg, tools / executable)
    license_info = subprocess.run(
        [str(ffmpeg), "-L"],
        capture_output=True,
        check=True,
    )
    (tools / "ffmpeg-license.txt").write_bytes(license_info.stdout + license_info.stderr)
    catalog = root / "src/local_whisper_studio/desktop/model-catalog.json"

    options = [
        "--noconfirm",
        "--onedir",
        "--name",
        "studio-mtng-engine",
        "--distpath",
        str(runtime),
        "--workpath",
        str(package / "dist" / "pyinstaller"),
        "--specpath",
        str(package / "dist"),
        "--paths",
        str(root / "src"),
        "--hidden-import",
        "local_whisper_studio.desktop.service",
        "--hidden-import",
        "local_whisper_studio.desktop.mcp_tools",
        "--collect-submodules",
        "keyring.backends",
        "--collect-all",
        "onnx_asr",
        "--collect-all",
        "onnxruntime",
        "--collect-all",
        "sherpa_onnx",
        "--collect-all",
        "extism_sys",
        "--collect-data",
        "tzdata",
        "--add-data",
        f"{catalog}:local_whisper_studio/desktop",
        "--exclude-module",
        "onnxruntime.quantization",
    ]
    for name in ("onnx-asr", "onnxruntime", "sherpa-onnx", "mcp", "keyring"):
        options.extend(("--copy-metadata", name))
    if sys.platform == "win32":
        options.extend(("--collect-all", "uiautomation"))
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            *options,
            str(root / "src" / "local_whisper_studio" / "desktop" / "worker.py"),
        ],
        check=True,
        cwd=root,
    )


if __name__ == "__main__":
    main()
