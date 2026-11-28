# studio-mtng

studio-mtng is a desktop workspace for meeting recordings. It combines calendars from multiple Google accounts, records from the tray using built-in capture or OBS Studio, and transcribes audio locally on the CPU. The same repository includes a transcription CLI that runs locally or through Docker.

## Start on Windows

Open the Windows x64 installer in the local build directory and launch **studio-mtng**. The installer bundles the Python worker and FFmpeg. Follow the first-run checklist to test a local file, built-in recording, optional OBS capture, and a Google account. [First-run checklist](docs/first-check.md)

The installer is generated in apps/desktop/release by the commands below. OBS Studio and model files are installed separately. The app downloads a model the first time you use it, or when you select **Download** in **Models**.

| Model | Use |
| --- | --- |
| gigaam-v3-e2e-rnnt | Default for Russian speech with punctuation and capitalization |
| gigaam-v3-e2e-ctc | Faster Russian transcription |
| nemo-parakeet-tdt-0.6b-v3 | English and other supported languages |

Silero detects speech in longer recordings. The packaged app can also separate speakers using sherpa-onnx. Transcribed speech and imported meeting details keep their original language. The built-in interface is in English.

## Run from source or build a package

Install Node.js 24, Bun, uv, just, and FFmpeg. The source environment uses Python 3.12. In the repository root, run:

    just dev
    just check
    just desktop-package

These commands start the desktop app, run the quality checks, and build the package, respectively. Build a runtime on its target OS and architecture. Windows uses NSIS, macOS uses DMG, and Linux uses AppImage. See [verification status](docs/verification.md) for tested platforms and workflows.

## Storage

The desktop app uses data in the repository when run from source. The Windows installer defaults to %LOCALAPPDATA%\studio-mtng\data. On macOS and Linux, the packaged app uses the Electron application data directory. Set STUDIO_MTNG_DATA before launching to change the desktop data directory. LWS_RECORDINGS_DIR, LWS_OUTPUTS_DIR, and LWS_MODELS_DIR override individual folders for the desktop worker and the Python tools.

| Location | Contents |
| --- | --- |
| studio.sqlite3 | Desktop queue, archive index, calendar cache, and destinations |
| recordings/<id> | Imported media copies and normalized playback audio |
| outputs/<id> | Desktop transcript with the date and title, text, JSON, and CSV |
| models | Downloaded speech, speech detection, and speaker models |

OBS puts recordings in the output folder configured in its profile. studio-mtng processes and attempts to rename them there. Choosing a destination copies a file to that folder or Drive. Google and OBS credentials are stored in the operating system credential store.

To reuse an existing checkout, keep its data folder. On the packaged app you can point LWS_MODELS_DIR to its models folder. In **Settings → Storage → Import previous transcripts**, select the old outputs folder to index legacy job folders with a transcript.json file. The import leaves those folders in place.

## Transcription CLI

Install FFmpeg on your PATH for local use.

    uv sync
    uv run lws-transcribe ./my-recording.mp3 --model gigaam-v3-e2e-rnnt

For CPU-only Docker, put the input file in `data/recordings` and run:

    docker compose run --rm --build local-whisper-studio /app/data/recordings/my-recording.mp3

The Docker image includes FFmpeg and the optional diarization dependencies. Compose mounts `./data` at `/app/data`. The CLI writes transcripts to `data/outputs` and caches models in `data/models` by default.

## Project docs

- [Architecture and integration boundaries](docs/architecture.md)
- [Components, theme, and interface behavior](docs/design.md)
- [Quality checks and platform coverage](docs/verification.md)
