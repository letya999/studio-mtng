# studio-mtng architecture

Electron owns the system tray, windows, native file dialogs, and the lifecycle of one Python worker. Svelte renders the workspace. The isolated preload exposes an allowlist of commands. Electron and the worker exchange newline-delimited JSON requests, responses, and events over standard streams.

The Python worker controls OBS, downloads and runs CPU models, processes the job queue, and integrates with Google Calendar and Drive. SQLite holds the queue, calendar cache, and archive metadata. The transcription CLI and desktop worker reuse audio processing, transcription, and output helpers.

## Desktop UI architecture and testing

Use Component-Driven Development (CDD) for every desktop UI change. Build or
update components in isolation and use explicit props and callbacks for their
interfaces. Cover the component's behavior in Playwright before wiring it into
the full workspace. Use Storybook for reusable visual states.

Use Feature-Sliced Design (FSD) for the renderer. The app shell owns navigation
and composition. A feature slice owns its domain UI and workflows, including
calendar, recordings, library, prompts, agents, and settings. Put reusable
domain views such as recording metadata in `renderer/entities`. Feature
slices import only their own modules and lower layers. The app shell
composes the public components of multiple features. Shared primitives and
formatting helpers depend only on shared contracts or platform APIs. The
preload bridge owns access to Electron.

Every renderer component requires a browser test that mounts it in isolation.
Changes spanning components or crossing the desktop bridge also require a
scenario test that exercises a real user interaction and checks the result.
The browser harness checks that each Svelte component has an explicit test.
Run `just check` for the full local gate or `bun run test:ui` from
`apps/desktop` to run the Playwright suites separately.

## Prompts and meeting summaries

The **Prompts** workspace stores UTF-8 Markdown under `data/prompts` during
development and under the app's `prompts` data subdirectory after installation.
Open that folder from the workspace to edit or add `.md` files directly.
The app reads changes when it loads the list or uses a prompt. It saves each
observed distinct version as Markdown under `prompts/.versions/<id>` and in
SQLite with the name, content, and date.
Restore an earlier version to create a new revision. The SQLite copy also
recovers a missing managed file. Use **Download Markdown** to save a copy
to a destination you select.

The meeting summary stays in the recording's managed output folder. The
recording detail uses the same sanitized Markdown renderer as the prompt
preview. It renders Markdown tables and opens web links only on interaction.
Agent profiles display model names and named reasoning levels. Each adapter
receives the values its CLI or API expects. Devin CLI uses its own reasoning
settings.

## Recording and transcription

- The tray controls built-in capture and OBS and displays a red indicator during recording. Built-in capture streams WebM chunks to a managed recording folder. Electron finalizes the file before publishing it to the worker, which registers one inbox item. On Windows, screen capture includes the primary display, microphone, and system audio. Microphone-only capture writes an audio WebM.
- OBS control uses WebSocket at a host name or IP address. The connection test opens an authenticated session and requests the OBS version. OBS supplies the recording path, which can map to a locally accessible folder for a remote host. A repeated stop event with the same path, size, and modification time creates one inbox item.
- The recording card shows the recording time and source. It suggests calendar events using recording time and available meeting links. Review the title, description, participants, and selected calendar event before queuing.
- The worker resumes interrupted jobs from the queue on restart. On Windows, the installed worker also finishes the queue after the app closes. FFmpeg extracts the selected audio track, GigaAM or Parakeet transcribes it, and optional sherpa-onnx diarization groups segments by speaker. The speaker count can guide clustering.
- The app stores diarization IDs and applies confirmed participant names and per-segment corrections when rendering. The normalized audio file supports playback from transcript timestamps.
- The date and title appear in new recording and Markdown filenames. The Library filters by title, date range, and calendar. MCP opens SQLite read-only and returns paths to existing Markdown files.
- Imported recordings without a calendar match appear under Local recordings. When audio duration is available, the app estimates the recording start from the file modification time and the duration. The local calendar stays on this computer.
- The player requests byte ranges from the normalized WAV and shows position, duration, and remaining time. The queue separately shows overall job progress and processed audio time.

## Diagnostics

Settings includes a local diagnostics view and a JSON copy action. The journal keeps at most 2,000 events in two rotating JSON Lines files under the desktop data directory. Entries include timestamps, UI actions, system actions, job stages, and errors. Control identifiers are recorded without field values. Meeting titles, transcript text, credentials, and authorization URLs are excluded from the journal.

## Accounts, folders, and cleanup

The desktop app uses the system browser and a loopback callback for OAuth. Use a Desktop app client JSON for the first connection. Reuse the saved client where Workspace policy permits it, or select a separate client JSON for each organization. Each Google account has its own credentials in the OS keyring. A recurring event uses an identifier derived from its account, calendar, and original instance time, so a moved occurrence can keep its transcript.

The calendar cache refreshes one calendar every 30 seconds in rotation for the visible interval. The merged grid has a display time zone. Meeting details use the Google calendar time zone or an explicitly configured override. The renderer loads its English or Russian catalog from the language preference.

The app shows separate recording and transcript destinations. Matching-account folders appear first when the transcript is linked to a meeting. Choosing a different Drive account requires confirmation. Drive uploads use resumable sessions and a preallocated file ID. When cleanup is selected, the worker verifies the destination folder, byte size, and checksum before deleting the local video. Normalized audio and the local transcript remain available. The app preserves media linked by a legacy archive import.

## Platform integration

Windows desktop detection uses accessibility controls exposed by Slack, Zoom, and Yandex Telemost. The Chromium extension sends Google Meet call state over an authenticated loopback connection. Detectors can be off, observe-only, or set to auto-record per client. Automatic capture uses a local OBS session and does not join the meeting. Native desktop detection currently targets Windows. Manual OBS control and media import use shared code across platforms.
