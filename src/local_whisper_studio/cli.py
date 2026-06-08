from __future__ import annotations

import argparse
from pathlib import Path

from .audio import extract_audio_16k_mono
from .settings import MODELS_DIR, PATHS
from .storage import create_job_dir, write_outputs
from .transcriber import transcribe_with_faster_whisper


def preload_model_main() -> None:
    parser = argparse.ArgumentParser(description="Download/cache a faster-whisper model.")
    parser.add_argument("--model", default="medium")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--compute-type", default="int8")
    args = parser.parse_args()

    PATHS.ensure()
    from .transcriber import load_whisper_model

    load_whisper_model(args.model, args.device, args.compute_type)
    print(f"Model `{args.model}` is ready in {MODELS_DIR}")


def transcribe_file_main() -> None:
    parser = argparse.ArgumentParser(description="Transcribe a local audio/video file.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--model", default="medium")
    parser.add_argument("--language", default="ru")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--compute-type", default="int8")
    args = parser.parse_args()

    PATHS.ensure()
    job_dir = create_job_dir(args.file.name)
    source = job_dir / args.file.name
    source.write_bytes(args.file.read_bytes())
    wav = extract_audio_16k_mono(source, job_dir / "audio_16k_mono.wav")
    transcript = transcribe_with_faster_whisper(
        wav,
        model_name=args.model,
        language=args.language,
        device=args.device,
        compute_type=args.compute_type,
        progress=lambda p, m: print(f"{p:.0%} {m}"),
    )
    outputs = write_outputs(transcript)
    print("Outputs:")
    for key, path in outputs.items():
        print(f"- {key}: {path}")
