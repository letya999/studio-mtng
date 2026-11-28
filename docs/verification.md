# studio-mtng verification

## Repeatable checks

Run `just check` from the repository root. It runs Ruff, pytest, the English and Russian message catalog tests, Svelte diagnostics, the Electron build, and the Storybook build. GitHub Actions defines the same source checks for Windows, Ubuntu, and macOS.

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
