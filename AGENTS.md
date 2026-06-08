# AGENTS.md

## Project intent

Local Whisper Studio is a local-first transcription app for Russian-heavy audio/video.

The app must remain:

- easy to run with `uv` without Docker
- easy to run with Docker CPU
- optionally runnable with Docker GPU
- understandable for a human maintainer
- safe for local files
- testable without downloading ML models

## Non-negotiables

Do not move core logic into Streamlit callbacks.

Do not make tests depend on downloading Whisper, pyannote, torch, CUDA, or Hugging Face models.

Do not require Docker for the normal local workflow.

Do not store user uploads outside `data/recordings` unless explicitly configured through env vars.

Do not store outputs outside `data/outputs` unless explicitly configured through env vars.

Do not store models outside `data/models` unless explicitly configured through env vars.

Do not hardcode secrets or Hugging Face tokens.

## Preferred architecture

Keep this separation:

```text
app.py / src/local_whisper_studio/app.py
  UI only, Streamlit widgets, progress, tabs, download buttons

src/local_whisper_studio/transcriber.py
  faster-whisper integration, lazy imports, progress callback

src/local_whisper_studio/diarization.py
  optional pyannote integration, lazy imports

src/local_whisper_studio/audio.py
  ffmpeg extraction and validation

src/local_whisper_studio/chunking.py
  deterministic chunking logic, heavily tested

src/local_whisper_studio/storage.py
  file save/load/export/rendering

src/local_whisper_studio/timecode.py
  timestamp formatting
```

## Testing rules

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

## Dependency rules

Base dependencies should stay small.

Allowed in base:

- streamlit
- faster-whisper
- huggingface-hub
- pydantic

Optional diarization dependency belongs in:

```toml
[project.optional-dependencies]
diarization = ["pyannote.audio>=..."]
```

Dev-only tools belong in:

```toml
[project.optional-dependencies]
dev = ["pytest", "ruff"]
```

## Docker rules

Dockerfile should include:

- Python 3.12
- uv
- ffmpeg
- app dependencies

Docker Compose must mount:

```text
./data:/app/data
```

This is required so recordings, outputs, and models survive container rebuilds.

GPU support belongs in `docker-compose.gpu.yml`, not the default compose file.

## UX rules

The UI should make these obvious:

- where recordings are stored
- where outputs are stored
- which model is used
- language defaults to `ru`
- diarization is optional and needs a token
- progress is visible during extraction/transcription/diarization
- chunks are easy to copy
- full transcript is easy to copy
- exports are easy to download

## Russian-first assumptions

Default language should remain `ru`.

Recommended default model should remain `medium` unless there is a strong reason to change.

For weak machines, recommend `small`.

For NVIDIA GPU, recommend `large-v3` or `large-v3-turbo` with `cuda` and `float16`.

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

## Future improvements backlog

Good next steps:

- add resume/retry for interrupted jobs
- add background worker instead of Streamlit-only execution
- add SQLite job index
- add speaker rename UI
- add manual segment editing
- add SRT/VTT export
- add batch upload
- add local summarization through Ollama or llama.cpp
- add optional WhisperX alignment mode
