# studio-mtng verification

## Repeatable checks

Run `just check` from the repository root for version checks, Ruff, pytest, the English and Russian catalogs, Svelte diagnostics, Bun and browser tests, and the Electron, web and Storybook builds. GitHub Actions runs these checks on Windows, Ubuntu and macOS.

Run `just check-web` with Docker Compose to reproduce the additional Ubuntu check. It builds the web image and starts a temporary project with PostgreSQL and a loopback port. The desktop client uploads synthetic audio. The browser API reads it and edits the summary. The test checks that a stale edit fails and the new revision reaches PostgreSQL. The project and its database volume are removed after the test.

The automated tests use temporary SQLite databases and small fixtures. They cover OBS stop deduplication, the OBS recording start acknowledgement, queue recovery, stable IDs for moved calendar events, speaker labels and per-line overrides, and Drive retry and verification. Tests also exercise the cross-account confirmation and the cleanup guard for legacy recordings. They run without model downloads.

## Windows smoke tests

Portable OBS Studio 33.0.3 accepted a WebSocket connection with authentication and captured a synthetic media source in an isolated profile. The worker received one stop event, extracted the recorded audio, ran CPU GigaAM and sherpa-onnx, and applied a participant name. Both the MKV and Markdown included the meeting date and title.

The Windows 0.1.1 installer payload was extracted and launched with a fresh data directory. Its bundled worker transcribed an imported clip, the English interface opened the export dialog automatically, timestamp playback loaded, and the dialog wrote a dated Markdown file to a local destination. The bundled MCP server returned the local Markdown path through its search tool. The installer is unsigned.

Windows 0.1.2 was checked with a silent OBS MP4 and a Russian speech sample. The silent file showed a preview warning and moved to Inbox with a failure status. Playback advanced after seeking in both the preview and the transcript player. The speech sample produced a dated Markdown export in the selected local folder.

Windows 0.1.3 was checked with a 30-minute WAV. Chromium received HTTP 206 responses and resumed playback after a slider seek and a jump to the 20-minute transcript timestamp. The calendar displayed the unlinked file, Diagnostics recorded a silent-transcription error, and a CPU run against an 88-second speech sample reported intermediate processed audio time.

Windows 0.1.4 was checked in an isolated profile using the packaged app. Both built-in capture modes saved WebM files, produced audible previews, and changed the tray recording state on start and stop. OBS 31.0.1 answered authenticated checks over loopback and the computer's LAN IP, and an invalid password returned a diagnostic. The Settings UI switched languages and restored an imported calendar time zone after an override. A Google API fixture verified rotation and event time conversion. The MCP check validated existing transcript paths, an empty search, and an invalid date range.

Ubuntu under WSL passed the 20 Python tests and loaded the CPU worker and diarization dependencies on Python 3.12. Packaged Linux and macOS desktop launches still require verification.

## First check with real work accounts

Follow [the Windows first-run checklist](first-check.md) to verify your OBS scene and audio tracks, OAuth and Drive for each Workspace, and client-specific detection in observation mode. Test Drive cleanup with a disposable recording. The account and meeting setup steps depend on the permissions and client versions in your environment.

## Dictation on Windows

Settings → Dictation selects the Windows defaults or individual input and output devices. The microphone test shows the actual track name and the measured signal level. The optional start sound plays when the first audio packet has arrived. The global shortcut toggles dictation by default. Hold-to-dictate on Windows uses a single function key from F6 through F24 so held modifiers cannot interfere with delivery.

During a cold start, capture and model loading overlap. Dictation keeps up to 45 seconds of queued audio in memory. If the queue fills, capture stops and the retained audio is decoded. A phrase has up to 400 ms of leading context and 500 ms of trailing silence. Stop disarms insertion immediately and the remaining recognized text appears in the draft. The diagnostics events `dictation.firstDraft` and `dictation.firstInsertion` record milliseconds since the first microphone packet. The events do not contain audio or transcript text.

In direct mode, Windows Terminal and the classic Windows console receive Unicode text in the focused pane. Studio checks the foreground window and the accessibility identity of the pane, including when the terminal briefly has no native focus handle. A screenshot in the clipboard does not prevent delivery. Dictation replaces line breaks and control characters with spaces and pauses if focus moves to another pane. Explicit paste modes use their configured key combinations.

Models can import a folder with `studio-model.json` and the graph, tokenizer, and configuration files declared in it. The built-in examples are in `src/local_whisper_studio/desktop/model-catalog.json`. An HTTPS manifest can reference a public Hugging Face repository at a full commit SHA. The package must match the configured artifact sizes and SHA-256 digests and pass a CPU smoke test. Imported versions are installed under `models/imported` alongside previous versions. Refresh catalog checks saved public manifest links for new versions, which can then be downloaded individually.

For automatic language selection, install Whisper Tiny in Models and choose Auto under Settings → Dictation. Select the preferred language codes in order. The detector compares two windows of the initial speech. For a short phrase, disagreement, or an unavailable detector, the first supported preferred language is used. The available streaming packages determine which languages can be selected. An imported GigaAM package uses the shared streaming adapter.

To compare installed packages, give `scripts/benchmark-dictation.py` a JSONL corpus. Each row specifies `wav`, `text`, `language`, and optionally `group`, such as `names`, `terms`, or `mixed`. Audio must be mono PCM16 WAV at 16 kHz. The script reports word error rate, CPU processing time and estimated time to the first draft for each language and group. Use the same clips for all models. The optional `quality` in a package lists a language, measured `wer` in percent, and a source for each result.
