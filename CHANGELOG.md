# Changelog

This project uses [Semantic Versioning](https://semver.org/) for public releases.

## v0.8.3 - 2026-12-27

### Added

- Reuse desktop plugin review, calendar accounts, Google Drive, API agent,
  device and diagnostics settings in the browser. Server connections have
  their own encrypted credentials and never import desktop sign-ins.
- Connect calendars and export recordings, summaries and transcripts to
  selected Drive folders. Test a microphone phrase with server dictation.

## v0.8.2 - 2026-12-27

### Added

- Optionally sync the title, date, transcript and summary of new local jobs
  while keeping audio, video and speech recognition on the computer.

### Fixed

- Use the desktop settings navigation and pages, calendar details, library
  filters, task list and model catalog in the web client and server archive.
- Keep browser preferences separate from local recordings, credentials
  and the desktop option to publish new server jobs.

## v0.8.1 - 2026-12-27

### Fixed

- Update changed desktop copies in the server archive without duplicating
  unchanged versions or overwriting manual archive edits.
- Keep calendar event identifiers stable and reject invalid contact updates.
- Preserve drafts when signing back in and reuse completed uploads on retry.
- Prevent a failed queue worker from changing a newer revision.

### Changed

- Test the release image with PostgreSQL, desktop and browser requests in CI.

## v0.8.0 - 2026-12-27

### Added

- Share desktop navigation and calendar views with the web workspace. Manage
  server events, contacts, prompt versions, tags, notes and speaker groups.
- Pause browser capture, choose a microphone, enable live text, import several
  files and follow jobs in Tasks. Restore meetings and earlier edits.
- Open the server archive after signing in. Copy an existing desktop recording
  explicitly or opt into automatic publication of new server jobs.

## v0.7.0 - 2026-12-27

### Added

- Run the personal web archive independently with Docker Compose and PostgreSQL.
  Record in a browser or upload a file, check the queue, play audio at timestamps,
  review speaker names and save or download revised transcripts and summaries.
- Opt into publishing new server jobs and their local documents from the desktop.
  Open the same archive in either app. Browser edits take priority in the archive.
  Existing recordings, local-only mode and Drive exports stay independent.

## v0.6.0 - 2026-12-26

### Added

- Sign in to a processing server with a username and password. The desktop
  saves the password in the system credential store and renews expired sessions.

## v0.5.0 - 2026-12-26

### Added

- Turn off automatic Meeting Panel opening and live transcription independently.
- Optionally process new jobs on a private, single-user server. Choose FLAC audio
  or audio with the original video. Resume uploads after a disconnect and move
  waiting jobs back to the computer from their task menu.
- Use optional server live transcription and a server-side Chat Completions
  provider. Recording, the library, speaker names and edits remain on the desktop.

### Changed

- Use up to four CPU threads for recognition and speaker separation. Log worker
  exception types and unexpected exits without retaining raw stderr.
- Local processing remains the default. The desktop adds queue and server columns to the
  jobs table. Previously queued recordings remain local. Automatic video cleanup
  is off by default and applies only to verified, built-in recordings.

## v0.4.1 - 2026-12-25

### Fixed

- The recording queue continues after a temporary database error. Previously
  every recording stayed queued until the app restarted.
- Recordings no longer wait for an unrelated Windows program that received the
  process ID of a stopped engine.
- On Windows, the engine finishes queued recordings after the app closes.
  Summaries requested for them start when the app opens again.

## v0.4.0 - 2026-12-14

Studio Meeting's first planned public release brings the desktop app, local
transcription engine, and Studio plugins into one versioned source tree.

### Added

- CPU-only desktop packages for Windows x64, macOS Apple Silicon, and Linux x64.
- A plugin catalog for calendars and AI harnesses, with English and Russian
  instructions for each package.
- Release checksums, a source archive, and build metadata identifying the
  source commit and GitHub Actions run.

### Changed

- The Meeting Panel, recording queue, and transcript library support the current
  recording and review workflow. Saved transcript links and tag edits are
  accessible from recording actions.
- Studio uses network integrations for optional calendar operations, Drive
  exports, and configured AI summaries. The ASR engine remains local and
  supports GigaAM, Parakeet, and optional speaker diarization.
- The source distribution uses AGPLv3 with the Studio Meeting attribution
  notice. See [NOTICE.md](NOTICE.md).
- The recording tag picker keeps search input entered immediately after opening.

### Install

| Platform | Installer | FFmpeg prerequisite |
| --- | --- | --- |
| Windows x64 | `.exe` | Install FFmpeg and restart Studio with FFmpeg on PATH. |
| macOS Apple Silicon | `.dmg` | Install FFmpeg separately, for example with `brew install ffmpeg`. |
| Linux x64 | `.AppImage` | Install FFmpeg from your distribution. AppImage launch may also require FUSE. |

The initial packages are unsigned and macOS builds are not notarized.
Models download when you use them. Windows dictation and platform-specific
capture modes depend on the platform and permissions. See the repository's
[verification guide](docs/verification.md) for coverage.
