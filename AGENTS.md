# AGENTS.md

## Project intent

studio-mtng is the desktop app for meetings and transcripts. The desktop app
and the transcription CLI share the Russian-first transcription engine. The CLI
runs locally or in CPU Docker.

The app must remain:

- easy to run with `uv` without Docker
- easy to run with Docker CPU
- CPU-only: no GPU/CUDA requirements anywhere
- understandable for a human maintainer
- safe for local files
- testable without downloading ML models

## Non-negotiables

Do not make tests depend on downloading onnx-asr, sherpa-onnx, ONNX Runtime, or Hugging Face models.

Do not require Docker for the normal local workflow.

Keep app-managed recordings, outputs, and models in their corresponding data
subdirectories unless configured through environment variables. Packaged desktop
apps use their platform-specific app data directory. OBS owns its recording path.
Write external export copies only to a destination explicitly selected by the user.

Do not hardcode secrets or tokens.

Do not add torch, CUDA, or NVIDIA pip packages. Inference uses ONNX Runtime on CPU.

## Preferred architecture

Keep this separation:

```text
src/local_whisper_studio/cli.py
  local transcription and model download commands

src/local_whisper_studio/transcriber.py
  onnx-asr integration (GigaAM v3), lazy imports, Silero VAD longform,
  token timestamps, progress callback

src/local_whisper_studio/diarization.py
  optional sherpa-onnx integration, lazy imports, model download
  (pyannote-segmentation-3.0 + WeSpeaker), speaker overlap mapping

src/local_whisper_studio/audio.py
  ffmpeg extraction and validation

src/local_whisper_studio/chunking.py
  deterministic chunking logic, heavily tested

src/local_whisper_studio/storage.py
  file save/load/export/rendering

src/local_whisper_studio/timecode.py
  timestamp formatting

src/local_whisper_studio/desktop/
  local worker protocol, OBS, calendar sync, Drive, SQLite queue, and MCP

apps/desktop/
  Electron windows and tray, Svelte feature slices, theme, and English string catalog
```

## Testing rules

Desktop UI development must follow Component-Driven Development (CDD) and
Feature-Sliced Design (FSD). Keep workspace composition in the app shell,
put domain interactions in the owning renderer feature slice, put reusable
domain views in `renderer/entities`, and put
domain-agnostic UI primitives in `renderer/shared/ui`. Feature slices import
their own modules and lower layers. Compose flows across features in the app
shell. Shared code depends on shared code and platform APIs. Reuse existing
components before creating a new one.
Keep each component mountable with explicit props and a fake desktop bridge.

Every renderer component must have a browser component test that mounts it on
its own and verifies visible behavior, interactions, or emitted values. Add
scenario tests for new or changed flows spanning multiple UI components or
the desktop bridge. Scenario tests must assert the user-visible outcome and
use controlled fixtures for native and network services. Register new
components in the coverage check in `apps/desktop/tests/components.spec.ts`.

Before finishing a change, run:

```bash
uv sync --extra dev
uv run ruff check .
uv run pytest
```

Tests should cover:

- timestamp formatting
- semantic chunking
- export rendering
- JSON roundtrip
- path-safe names

Do not add tests that require real model inference unless they are explicitly marked as slow/integration and skipped by default.

For desktop changes, also run `just check` to validate Svelte, the message
catalog, the Playwright component and scenario suites, and the Electron and
Storybook builds. CI runs the same suites.

## Dependency rules

Base dependencies should stay small and CPU-only.

Allowed in base:

- onnx-asr[cpu,hub]
- huggingface-hub
- pydantic

Optional diarization dependency belongs in:

```toml
[project.optional-dependencies]
diarization = ["sherpa-onnx>=..."]
```

Dev-only tools belong in:

```toml
[project.optional-dependencies]
dev = ["pytest", "ruff"]
```

Keep desktop-only and packaging dependencies in their corresponding extras.

## Docker rules

Dockerfile should include:

- Python 3.12
- uv
- ffmpeg
- app dependencies (including `diarization` extra — it is pure ONNX and small)

Docker Compose must mount:

```text
./data:/app/data
```

This is required so recordings, outputs, and models survive container rebuilds.

There is no GPU compose file on purpose: the ONNX stack is CPU-only.

## UX rules

The UI should make these obvious:

- where recordings are stored
- where outputs are stored
- which model is used
- models are Russian-first (GigaAM), Parakeet is the multilingual fallback
- diarization is optional and works without a Hugging Face token. Source installs
  need the diarization extra. Desktop packages and Docker bundle it.
- progress is visible during extraction/transcription/diarization
- chunks are easy to copy
- full transcript is easy to copy
- exports are easy to download

## Russian-first assumptions

Default model should remain `gigaam-v3-e2e-rnnt` (e2e = punctuated, cased text).

For speed over accuracy, recommend `gigaam-v3-e2e-ctc`.

Non-e2e variants (`gigaam-v3-rnnt`, `gigaam-v3-ctc`) emit lowercase unpunctuated text for comparisons in the Python tools.

For non-Russian audio, `nemo-parakeet-tdt-0.6b-v3` is the only fallback; its Russian quality is noticeably worse than GigaAM.

## Error handling

Prefer actionable errors:

Bad:

```text
RuntimeError
```

Good:

```text
ffmpeg not found. Install ffmpeg or use Docker mode where ffmpeg is preinstalled.
```

## Local Markdown review

On Windows, open Markdown documents prepared for the user in pane-md using their
full paths. The executable is under `%LOCALAPPDATA%\Programs\pane-md\pane-md.exe`.
For a requested review handoff, use `--source --wait`, then reread the saved file
and handle its review comments while preserving the user's edits. Use
`pane-md --list-comments` to find those comments.
