from __future__ import annotations

import argparse
import json
import re
import statistics
import time
import wave
from collections import defaultdict
from pathlib import Path

import numpy as np

from local_whisper_studio.desktop.dictation_models import catalog, model_path
from local_whisper_studio.desktop.dictation_stream import CpuModel, Utterances


def words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", text.casefold())


def distance(reference: list[str], predicted: list[str]) -> int:
    previous = list(range(len(predicted) + 1))
    for i, expected in enumerate(reference, 1):
        current = [i]
        for j, actual in enumerate(predicted, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (expected != actual)))
        previous = current
    return previous[-1]


def evaluate(model: CpuModel, path: Path, reference: list[str]) -> dict:
    with wave.open(str(path), "rb") as stream:
        if (stream.getnchannels(), stream.getsampwidth(), stream.getframerate()) != (1, 2, 16_000):
            raise ValueError(f"Expected a 16 kHz, mono, PCM16 WAV file: {path.name}")
        pcm = np.frombuffer(stream.readframes(stream.getnframes()), dtype="<i2")
    decoder = Utterances(model)
    first_draft, milliseconds = None, 0.0
    for offset in range(0, len(pcm), 2560):
        packet = pcm[offset:offset + 2560].astype(np.float32) / 32768
        started = time.perf_counter()
        text, _ = decoder.feed(packet)
        milliseconds += (time.perf_counter() - started) * 1000
        if first_draft is None and text:
            first_draft = (offset + len(packet)) / 16 + milliseconds
    started = time.perf_counter()
    predicted = words(decoder.finish())
    milliseconds += (time.perf_counter() - started) * 1000
    return {"words": len(reference), "errors": distance(reference, predicted),
            "first_draft_ms": first_draft, "cpu_ms": milliseconds, "audio_ms": len(pcm) / 16}


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare installed streaming models on the CPU.")
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--model", action="append", required=True)
    parser.add_argument("corpus", type=Path, help="JSONL with wav, text, language and group")
    args = parser.parse_args()
    lines = args.corpus.read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines if line.strip()]
    if not rows:
        parser.error("The corpus is empty.")
    available = catalog(args.models)
    for key in args.model:
        spec = available.get(key)
        if spec is None or spec.role != "dictation" or not spec.ready(model_path(args.models, key)):
            parser.error(f"Install the streaming model first: {key}")
        started = time.perf_counter()
        model = CpuModel(model_path(args.models, key), spec, from_bytes="--" in key)
        load_ms = round((time.perf_counter() - started) * 1000, 1)
        groups = defaultdict(list)
        for row in rows:
            reference = words(row["text"])
            if not reference:
                parser.error("Each sample needs a nonempty reference text.")
            group = row["language"], row.get("group", "general")
            groups[group].append(evaluate(model, args.corpus.parent / row["wav"], reference))
        for (language, group), results in sorted(groups.items()):
            drafts = [result["first_draft_ms"] for result in results if result["first_draft_ms"]]
            errors, count = (sum(result[key] for result in results) for key in ("errors", "words"))
            print(json.dumps({
                "model": key, "language": language, "group": group, "clips": len(results),
                "wer": round(100 * errors / count, 2),
                "first_draft_ms": round(statistics.median(drafts), 1) if drafts else None,
                "cpu_ms": round(sum(r["cpu_ms"] for r in results), 1),
                "audio_ms": round(sum(r["audio_ms"] for r in results), 1), "load_ms": load_ms,
            }))
        del model


if __name__ == "__main__":
    main()
