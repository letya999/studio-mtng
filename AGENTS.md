# Studio Meeting repository guide

Studio Meeting is a desktop app and CLI for meeting recordings and transcripts.
The desktop worker and CLI use the same Russian-first, CPU-only engine.
For task-specific instructions, load the [Studio Meeting skill](.agents/skills/studio-meeting/SKILL.md).

## Boundaries

| Area | Owns |
| --- | --- |
| `apps/desktop/src/main`, `apps/desktop/src/preload` | Electron windows, tray, platform capture, validated IPC, and the worker connection |
| `apps/desktop/src/renderer` | Svelte app shell, feature slices, domain views, and shared UI |
| `src/local_whisper_studio/desktop` | Worker protocol, OBS, calendar/Drive, credentials, persistent queue, and MCP |
| `src/local_whisper_studio` | CLI, FFmpeg extraction, ONNX transcription, diarization, chunking, timecodes, and storage |
| `plugins` | Calendar adapters, harness manifests, and both README languages |

- Keep `uv` as the normal local workflow. Docker is a CPU-only alternative with
  Python 3.12, FFmpeg, `uv`, diarization support, and `./data:/app/data`.
- Keep ASR and diarization imports lazy. Use ONNX Runtime on the CPU. Do not
  introduce Torch, CUDA, NVIDIA packages, or GPU dependencies.
- Use `gigaam-v3-e2e-rnnt` by default. Recommend `gigaam-v3-e2e-ctc` where
  speed matters. The non-E2E GigaAM variants emit unpunctuated text.
  `nemo-parakeet-tdt-0.6b-v3` is the multilingual fallback.
- Keep the three base dependencies limited to onnx-asr, huggingface-hub, and
  Pydantic. Use the existing extras for desktop, diarization, dev, and bundling.
  Diarization uses sherpa-onnx and needs no Hugging Face token.

## Preserve local data and permissions

- Keep recordings, outputs, and models under their data directories or explicit
  overrides. Packaged desktop apps use platform application data directories.
  OBS owns its output path. Write export copies only to user-selected targets.
- Keep credentials in the supported system credential store. Keep account
  data, keys, logs, recordings, transcripts, and models out of Git and Docker's
  build context. Use synthetic fixtures and redact diagnostics before sharing.
- Keep IPC, path, archive, command, and network validation at their trust
  boundaries. Review changed plugin permissions and keep stable plugin IDs and
  connection semantics when upgrading.
- Expose recording/output locations, model choice, stage progress, optional
  speaker separation, transcript copying, and export destinations in the UI.
  Error messages should explain the next action when one exists.

## Desktop contributions

- Follow Component-Driven Development and Feature-Sliced Design. Compose
  features in the app shell. Domain behavior belongs in its feature slice.
  Shared domain views belong in `entities`. Domain-agnostic primitives belong
  in `shared/ui`. Slices import their own modules and lower layers.
- Mount each component with explicit props and a fake desktop bridge. Register
  new components and their isolated browser tests in
  `apps/desktop/tests/components.spec.ts`. Add scenarios for behavior spanning
  components or the desktop bridge. Assert a user-visible result.
- Use the message catalog and existing theme tokens. Write source comments and
  project documentation in English. Keep every readme paired with
  `README.ru.md`. Preserve Russian UI translations, transcript fixtures, and
  language data that are part of the feature.

## Checks

From the repository root, run `uv sync --extra dev`, `uv run ruff check .`,
and `uv run pytest`. Also run `just check` for desktop work. It covers Svelte,
both catalogs, Bun and browser tests, Electron, and Storybook. Use focused tests
for iterations, then run the full checks before delivery.

Tests cover timestamp formatting, chunking, exports, JSON round trips, safe
paths, and affected integration boundaries. Use temporary paths and controlled
fixtures. Tests must not download inference runtimes at execution time or
download Hugging Face models. Mark real inference fixtures slow/integration
and leave them skipped by default.

## Public repository and releases

Use `dev` for contributions and protected `main` for releases. Follow
[the release procedure](docs/releasing.md) and review the exact Git diff before
pushing. Check tracked history for secrets before the first public upload.
Use [private vulnerability reporting](SECURITY.md) for findings.

## Local Markdown review on Windows

Open Markdown prepared for the user in pane-md with the full path. The
program is at `%LOCALAPPDATA%\Programs\pane-md\pane-md.exe`. For a requested
review handoff, launch `--source --wait` in a separate process and wait for it
to exit. Reread the saved Markdown, preserve user edits, and handle comments
listed by `pane-md --list-comments`. For a preview, launch without waiting.
