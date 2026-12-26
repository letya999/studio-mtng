from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    media_tools = parser.add_mutually_exclusive_group()
    media_tools.add_argument("--ffmpeg", type=Path)
    media_tools.add_argument(
        "--system-ffmpeg", action="store_true", help="Leave FFmpeg installation to the user."
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    package = root / "apps" / "desktop"
    runtime = package / "resources" / "runtime"
    tools = runtime / "tools"
    if args.system_ffmpeg:
        for name in ("ffmpeg", "ffmpeg.exe", "ffmpeg-license.txt"):
            (tools / name).unlink(missing_ok=True)
    else:
        ffmpeg = args.ffmpeg or shutil.which("ffmpeg")
        if not ffmpeg:
            raise SystemExit("Install FFmpeg or use --ffmpeg PATH before bundling the desktop app.")
        executable = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
        ffmpeg = Path(ffmpeg).resolve(strict=True)
        tools.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ffmpeg, tools / executable)
        license_info = subprocess.run([str(ffmpeg), "-L"], capture_output=True, check=True)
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
        "local_whisper_studio.desktop.protocol",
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
    notices = runtime / "licenses"
    notices.mkdir(exist_ok=True)
    for dist in distributions():
        for entry in dist.files or ():
            if ".dist-info/" in entry.as_posix() and (
                "licenses" in entry.parts or entry.name.upper().startswith(("LICENSE", "NOTICE"))
            ):
                target = notices / "python" / entry
                if target.resolve().is_relative_to(notices.resolve()):
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(entry.locate(), target)
    for name in ("LICENSE.txt", "LICENSE"):
        source = Path(sys.base_prefix) / name
        if source.is_file():
            shutil.copy2(source, notices / "CPython.txt")
            break
    dependencies = json.loads((package / "package.json").read_text(encoding="utf-8"))
    for name in dependencies["dependencies"]:
        for source in (package / "node_modules" / name).glob("*"):
            if source.is_file() and source.name.upper().startswith(("LICENSE", "NOTICE")):
                target = notices / "renderer" / name / source.name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)


if __name__ == "__main__":
    main()
