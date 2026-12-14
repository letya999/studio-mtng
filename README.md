<div align="center">
  <img src="docs/assets/studio-cover.jpg" alt="Studio Meeting calendar icon on a slate waveform grid" width="100%">
  <h1>Studio Meeting</h1>
  <p><strong>Record a meeting. Find the moment that mattered.</strong></p>
  <p>Local CPU transcription, meeting calendars, and a searchable recording library for your desktop.</p>
  <p><a href="https://github.com/letya999/studio-mtng/releases">Download</a> · <a href="#quick-start">Quick start</a> · <a href="#calendar-in-action">Demo</a> · <a href="plugins/README.md">Plugins</a> · <a href="README.ru.md">Russian</a></p>
  <a href="https://github.com/letya999/studio-mtng/actions/workflows/desktop.yml"><img alt="Desktop CI" src="https://github.com/letya999/studio-mtng/actions/workflows/desktop.yml/badge.svg?branch=dev"></a>
  <a href="LICENSE.md"><img alt="License AGPL-3.0-only" src="https://img.shields.io/badge/license-AGPL--3.0--only-295fba"></a>
</div>

## Quick start

1. Get the Windows x64, macOS Apple Silicon, or Linux x64 installer from [GitHub Releases](https://github.com/letya999/studio-mtng/releases). The release notes list prerequisites and checksums.
2. Open Studio Meeting, select **Add file**, and choose a short WAV, MP3, or MP4 with audible speech.
3. Pick **GigaAM** for Russian or **Parakeet** for English and other supported languages. Select **Transcribe**. The first run downloads the selected model.
4. Open the result in **Library**. Click a timestamp to play that part of the recording, or save the transcript as Markdown.

Start with [the Windows first-run guide](docs/first-check.md) to try recording from the tray, optional OBS capture, and calendar integration.

## Calendar in action

The screenshots and demo use fictional meetings and attendees.

![Studio Meeting shows a sample week across four color-coded calendars](docs/assets/calendar-week.png)

<details>
<summary>See meeting details in dark mode</summary>

![Dark calendar view with the Design review description and attendees in a side panel](docs/assets/calendar-meeting.png)

</details>

<details>
<summary>Play the calendar demo</summary>

![The demo opens Design review from the weekly calendar and moves its details into the side panel](docs/assets/calendar-demo.gif)

</details>

[Open the MP4 video](docs/assets/calendar-demo.mp4)

## From meeting to transcript

| Task | What Studio Meeting gives you |
| --- | --- |
| Capture | Record from the tray, import a file, or connect OBS Studio. |
| Review | Play timestamped segments, separate speakers, label participants, and find recordings by title or tag. |
| Export | Copy the transcript or save it to a folder you choose. Optional integrations include Google Drive and a local MCP server. |
| Plan | Connect calendars through plugins and link events to recordings. |
| Dictate and summarize | Dictate on Windows and generate summaries with a CLI harness or OpenAI-compatible endpoint you configure. |

Speech recognition uses ONNX Runtime on the CPU. Once the models are cached, transcription can run offline. Optional integrations can send data to services you configure. If you use an AI harness or API to generate a summary, Studio sends it the selected transcript and prompt.

## Run from source

Install **Python 3.12**, **uv**, **FFmpeg**, **Node.js 24**, **Bun**, and **just**. FFmpeg must be available on your PATH.

```sh
git clone https://github.com/letya999/studio-mtng.git
cd studio-mtng
just dev
```

### Transcribe from the terminal

```sh
uv sync
uv run lws-transcribe ./meeting.wav --model gigaam-v3-e2e-rnnt
```

For CPU-only Docker, put your file in `data/recordings` first.

```sh
docker compose run --rm --build local-whisper-studio /app/data/recordings/meeting.wav
```

The CLI writes transcripts to `data/outputs` and caches models in `data/models`. The desktop app uses the checkout’s `data/` directory in development and your platform’s application data directory when installed. OBS uses the recording folder from its own profile. See [storage and integrations](docs/architecture.md).

## Plugins and development

- [Plugin catalog](plugins/README.md) for Google Calendar, Yandex Calendar, Bitrix24, and AI harnesses.
- [Contributing](CONTRIBUTING.md) and [architecture](docs/architecture.md) for the source layout and test commands.
- [Release history](CHANGELOG.md) and [verification](docs/verification.md) for platform coverage.
- [Security policy](SECURITY.md) for private vulnerability reporting.

Studio Meeting is licensed under [GNU AGPLv3](LICENSE.md), with a [notice preservation term](NOTICE.md) under section 7(b).
