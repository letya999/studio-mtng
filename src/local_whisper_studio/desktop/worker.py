from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="studio-mtng desktop engine")
    parser.add_argument("--data", required=True, type=Path)
    parser.add_argument("--mcp", action="store_true")
    parser.add_argument("--health", action="store_true")
    parser.add_argument("--diarize-worker", action="store_true")
    parser.add_argument("--dictation-worker", action="store_true")
    parser.add_argument("--shortcut-worker", action="store_true")
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--speech", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--speaker-count", type=int, default=-1)
    args = parser.parse_args()
    data = args.data.resolve()
    for name in ("recordings", "outputs", "models"):
        os.environ.setdefault(f"LWS_{name.upper()}_DIR", str(data / name))
    if args.diarize_worker:
        if not args.audio or not args.speech or not args.output:
            parser.error("--diarize-worker requires --audio, --speech and --output")
        from local_whisper_studio.desktop.diarization_runner import run_diarization_worker

        run_diarization_worker(args.audio, args.speech, args.output, args.speaker_count)
        return
    if args.health:
        import importlib.metadata
        import json
        import subprocess

        import onnx_asr
        import onnxruntime
        import sherpa_onnx

        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            subprocess.run([ffmpeg, "-version"], capture_output=True, check=True)

        print(
            json.dumps(
                {
                    "ffmpeg": bool(ffmpeg),
                    "protocol": 1,
                    "cpu": "CPUExecutionProvider" in onnxruntime.get_available_providers(),
                    "asr": callable(onnx_asr.load_model),
                    "diarization": hasattr(sherpa_onnx, "OfflineSpeakerDiarization"),
                    "packages": {
                        name: importlib.metadata.version(name)
                        for name in ("onnx-asr", "onnxruntime", "sherpa-onnx", "mcp")
                    },
                }
            )
        )
        return
    if args.mcp:
        from local_whisper_studio.desktop.mcp_tools import run

        run(data / "studio.sqlite3")
        return
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    if args.shortcut_worker:
        from local_whisper_studio.desktop.dictation_input import serve_shortcut

        serve_shortcut()
        return
    if args.dictation_worker:
        from local_whisper_studio.desktop.dictation_stream import serve as serve_dictation

        serve_dictation(Path(os.environ["LWS_MODELS_DIR"]))
        return
    from local_whisper_studio.desktop.protocol import serve

    serve(data)


if __name__ == "__main__":
    main()
