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

## Personal web workspace

The browser and installed desktop can each run on their own. Sign in to the
HTTPS site, upload a file or record a microphone or shared screen. Keep the
tab open while recording and uploading. Download a copy before leaving the
page. After the meeting enters the queue, the server can finish on its own.
The shared workspace opens on the calendar. Switch between day, week, month
and agenda. Create an event in Studio Meeting, attach a recording, add notes,
or import several files. Enable live text before starting to stream audio to
the server. Recording also supports pause and resume. Use Tasks to follow
processing and Library to filter by date or tag. Select a transcript to edit
lines, assign a person to one or more turns, review earlier versions, export
Markdown or edit a summary. Automatic excerpts are verbatim. Server contacts
and prompts are separate from local ones.

Both clients share settings components. In the browser, open **Settings → Plugins**
to install calendar plugins and API harnesses on the server. Use **Google Drive**
to load a Web application OAuth JSON and sign in, then open **Export**
to add a folder for each file type. The desktop keeps its own accounts, plugins and local folders.
Browser audio device preferences and the dictation dictionary stay in that browser.

In **Meeting recording**, test the microphone and playback device and set
transcription defaults. You can still choose a model for each recording.
In **Dictation**, select a language or set the preferred languages for automatic
selection. The test shortcut works only on that page. Only the explicit
transcription button sends the sample to the server. **Storage** shows
the server address, free space and a link to the trash.

**Diagnostics** combines up to 2,000 recent events from this tab and the server
worker. Reloading keeps the tab log. Signing out clears it. Restarting the
server clears the worker log. The optional 30-minute dictation trace keeps
new phrases in memory only, separate from the JSON export.

The recording menu opens tags, meeting links, exports and the summary dialog.
Change tag names and colors across calendar events and recordings. To combine
two completed recordings with audio, choose **Merge recordings** from the first
recording's menu. Both originals are kept.
In **People**, open a profile to listen to assigned passages with available audio.
**Prompts** imports Markdown and text files directly inside the chosen folder.
The server catalog shows installed and missing models. Its volume is read-only.

On the desktop, under **Settings → Server and sync**, choose
**Process locally and sync text** to recognize speech on the computer and send
only the title, date, transcript and summary of new jobs. Recordings stay local.
If the server is offline, the desktop retries after it reconnects.

For server-side processing, choose **Process on the server** and sign in to open **Server archive**. Enable archive sync
only if you want new server jobs published automatically. To copy an existing
meeting with local audio, open its **Export files** dialog and choose
**Copy to server archive**. Previously queued jobs stay separate. Editing in
the archive preserves the desktop's own documents. A manual archive edit
prevents background publishing from overwriting it. Local recording and
Drive exports remain available independently.

See [web deployment, backup and optional connectors](docs/architecture.md#web-deployment).

## Optional processing server

**Settings → Meeting recording** has independent controls for automatically opening
Meeting Panel and creating live text. Both start enabled. The processing mode
defaults to this computer. Disabling live text keeps the final transcription.

For a private single-user server, install FFmpeg and uv, use the same checkout,
and unlock the operating system credential store. Run this command on the server.

```sh
uv run --extra desktop --extra diarization python -m local_whisper_studio.desktop.processing_server --files ./data/server --set-login studio
```

Choose a unique password of 15–256 characters at the prompt. The server
stores a salted password verifier. Omit `--set-login studio` on subsequent
starts. Repeat the setup command to change the login or password. The service listens on `127.0.0.1:8077`.
For another machine, use a private HTTPS reverse proxy to that port, with
requests up to 4 MiB and timeouts long enough for model loading. Use a trusted
certificate. Back up the files directory. The first transcription can download
models into `data/models` or the directory set by `LWS_MODELS_DIR`.

In **Settings → Server and sync**, select **Process on the server**, enter the HTTPS origin, username and password, then sign in and save.
The desktop keeps the password in the system credential store for that origin
and username. Leave the password blank to reuse it for the same account. The choice
applies to new jobs. The client records locally and uploads FLAC audio. Including
the original video sends the entire file, including all audio tracks. After a
connection failure, the queue retries every 30 seconds. To switch a waiting job
to this computer, use its menu. Already uploaded data stays on the server.

- Local video retention is unlimited by default. A positive day count applies
  to new built-in recordings with video upload. While the desktop is open, it
  periodically checks eligibility and verifies both copies before moving the
  local original to the trash. Imported files and OBS originals are excluded.
  The local audio used for playback remains. Server filenames appear in the
  recording details. A `.video` file contains the original bytes.
- For optional server live text, install a streaming dictation model in the
  server model directory first. Enable live text and server audio streaming.
  A connection loss can leave gaps in the preview. The final transcript always
  uses the recording.
- To use the server for summaries, also pass `--summary-url https://provider.example`
  on setup and every start. Add `--set-key` during setup to provide a separate
  server key for the summary agent and the upstream provider key. Configure a
  Chat Completions agent on the desktop with the processing server origin,
  server key and provider model name. The server sends the prompt and transcript
  to that provider only when this agent is used.

## Plugins and development

- [Plugin catalog](plugins/README.md) for Google Calendar, Yandex Calendar, Bitrix24, and AI harnesses.
- [Contributing](CONTRIBUTING.md) and [architecture](docs/architecture.md) for the source layout and test commands.
- [Release history](CHANGELOG.md) and [verification](docs/verification.md) for platform coverage.
- [Security policy](SECURITY.md) for private vulnerability reporting.

Studio Meeting is licensed under [GNU AGPLv3](LICENSE.md), with a [notice preservation term](NOTICE.md) under section 7(b).
