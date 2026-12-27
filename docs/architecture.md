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

## Optional single-user processing server

Local processing is the default. Each job snapshots its processing destination
when it enters the queue. The server credential is keyed by the validated
origin in the operating system store. The job row contains no key. New queue
claims use an owner ID and a two-minute lease. The worker renews active leases
every 20 seconds. A dead process can be recovered immediately. Existing jobs
without leases retain the process check. Server connectivity failures defer a
job for 30 seconds so other jobs can run.

The client records locally and extracts mono 16 kHz audio. The processing
service accepts lossless FLAC and, optionally, a separate original video.
Uploads resume at the stored byte offset. A SHA-256 match is required before
publishing the file. Server paths use content hashes and model identifiers.
The server runs one inference task at a time, caches results atomically and
returns them when the client polls again. A restart can repeat unfinished
inference. Partial uploads and completed results survive a restart. The
desktop owns the queue, speaker names, edits and final exports.

Live mode forwards bounded audio packets to a separate streaming model.
Network loss can interrupt draft text. Local capture remains independent.
The optional processing-only summary endpoint forwards the two chat messages
to the administrator-configured Chat Completions provider. The processing
service supports personal password login and an optional separate legacy key.
Deploy it behind an HTTPS reverse proxy.
See the [setup instructions](../README.md#optional-processing-server).

## Web deployment

The web workspace supports one account per installation. The browser and
Electron compile the same workspace shell, calendar, prompt editor, directory,
transcript pane, player, Markdown editor, capture and live transcription code.
The server exposes a fixed set of settings commands for the browser. Calendar
connections, plugin approval, Google sign-in, folder validation and API agent
storage reuse desktop code. The desktop owns local paths, global hotkeys,
call detection, OBS and CLI tools. The browser can test and transcribe a
short microphone sample with an installed streaming model. Only the explicit
transcribe button sends that sample to the server.

On a Linux host, run the following from the checkout. The setup uses Docker
Compose and a TLS proxy. Run provisioning once with a private data directory.
The example uses the default numeric container user. Point STUDIO_DATA,
STUDIO_MODELS and STUDIO_SECRETS in deploy/.env at absolute paths to override
the defaults. Keep secrets outside source control and the image.

```sh
cd apps/desktop
bun install --frozen-lockfile
bun run build:web
cd ../..
uv sync --locked --extra web --extra diarization
uv run --no-sync lws-preload-model --quantization int8
sudo install -d -m 700 -o 10001 -g 10001 data/web
install -d -m 700 data/secrets
umask 077
uv run --no-sync python -c 'from getpass import getpass; from local_whisper_studio.desktop.processing_auth import create_account; from pathlib import Path; Path("data/secrets/login").open("x").write(create_account("studio", getpass()))'
uv run --no-sync python -c 'from pathlib import Path; import secrets; Path("data/secrets/db_password").open("x").write(secrets.token_hex(32))'
sudo chown 10001:10001 data/secrets/login
chmod 444 data/secrets/db_password
docker compose -f deploy/compose.yaml up -d --build --wait
```

Keep the secrets directory accessible only to the administrator. The database
and web container both need to read the database secret. Mount a model cache
readable by the container, including the speaker models before using speaker
separation. The container runs with offline inference and a read-only model
mount. Terminate HTTPS at a dedicated origin and proxy to 127.0.0.1:8079.
Allow 4 MiB request bodies and time for inference. Allow 16778240 bytes on
/api/previewStudioPlugin for base64-encoded packages. The browser uses a
Secure, HttpOnly cookie. The desktop uses bearer sessions on the same origin.

To supply calendar packages in the installer, place reviewed .stplug files
in apps/desktop/release/plugins before building the web client. CI compiles
these from plugins/calendar. Users can also choose files in Settings. The
server uses the sandboxed calendar runner and accepts API harnesses only.
The API provider receives meeting text when the user requests a summary.

For Google and browser-based calendar sign-in set STUDIO_OAUTH_ORIGIN in
deploy/.env to an HTTPS origin with a valid public hostname and no trailing
slash. Route GET /api/oauth and /api/calendar/oauth to the web service. Keep
query strings out of proxy logs. Enable the relevant Google APIs and register
the exact redirect URI shown in Settings → Google Drive for a Web application
OAuth client. Choose its JSON there. Sign-in uses a one-use state and PKCE.
The server stores client credentials, tokens and API keys encrypted in the
profile database with a private .studio-key under STUDIO_DATA. Back up this
key separately and restrict access to the data directory.

An optional read-only Docker secret named integrations enables server
connectors. Start Compose with both -f deploy/compose.yaml and
-f deploy/integrations.yaml. Supply a JSON file named integrations in the
secrets directory, readable by the web user. All sections are optional.

- google accepts client_id, client_secret, refresh_token and a Drive folder
  ID in folder or a Google Calendar ID in calendar. Provision a separate OAuth
  grant with only the required access. Calendar reads happen on opening the
  calendar. A Drive export requires choosing the file and confirming the folder.
- summary accepts an HTTPS origin in url, a model and a Chat Completions key.
  The provider receives the transcript and prompt only on request. Without a
  provider, the background process selects excerpts locally.

One web process owns the database queue. Uploaded originals and normalized
audio are content-addressed. PostgreSQL stores the index, transcript,
summary, previous revisions, events, people, prompts and job state. Moving
a job to Trash retains the files for recovery. Cancelled tasks stop publishing
results. A shared CPU inference already in flight may complete in the cache. An interrupted job resumes on
restart. A desktop job is registered once upload finishes. Desktop publication
runs in the background while the app is open. An edit to the archive protects
that version against silent replacement by the desktop. The local copy stays
independent. No previously recorded material is uploaded automatically.

Run sh deploy/backup.sh from the project root with STUDIO_DATA and
STUDIO_BACKUP set to absolute paths. The script snapshots PostgreSQL and
copies new finalized media with checksum verification. The matching profile
archive contains a consistent SQLite snapshot and installed calendar packages.
Keep a copy on a separate volume. Restore a dump with pg_restore into an empty database and
copy the matching files directory before starting the web service. Restore
the profile archive and its separate .studio-key with the web service stopped.
Keep
the account verifier, optional connector credentials and model cache separately.
Monitor disk space and set a retention policy for the dated dumps.

## Diagnostics

Settings includes a local diagnostics view and a JSON copy action. The journal keeps at most 2,000 events in two rotating JSON Lines files under the desktop data directory. Entries include timestamps, UI actions, system actions, job stages, and errors. Control identifiers are recorded without field values. Meeting titles, transcript text, credentials, and authorization URLs are excluded from the journal.

## Accounts, folders, and cleanup

The desktop app uses the system browser and a loopback callback for OAuth. Use a Desktop app client JSON for the first connection. Reuse the saved client where Workspace policy permits it, or select a separate client JSON for each organization. Each Google account has its own credentials in the OS keyring. A recurring event uses an identifier derived from its account, calendar, and original instance time, so a moved occurrence can keep its transcript.

The calendar cache refreshes one calendar every 30 seconds in rotation for the visible interval. The merged grid has a display time zone. Meeting details use the Google calendar time zone or an explicitly configured override. The renderer loads its English or Russian catalog from the language preference.

The app shows separate recording and transcript destinations. Matching-account folders appear first when the transcript is linked to a meeting. Choosing a different Drive account requires confirmation. Drive uploads use resumable sessions and a preallocated file ID. When cleanup is selected, the worker verifies the destination folder, byte size, and checksum before deleting the local video. Normalized audio and the local transcript remain available. The app preserves media linked by a legacy archive import.

## Platform integration

Windows desktop detection uses accessibility controls exposed by Slack, Zoom, and Yandex Telemost. The Chromium extension sends Google Meet call state over an authenticated loopback connection. Detectors can be off, observe-only, or set to auto-record per client. Automatic capture uses a local OBS session and does not join the meeting. Native desktop detection currently targets Windows. Manual OBS control and media import use shared code across platforms.
