# Capture and data

For a Meeting Panel issue, trace `MeetingWidget.svelte` through
`studio:meeting-widget` to `meetingWidgetCommand` in
`apps/desktop/src/main/index.ts`. The overlay's show, hide, close, and
content-protection behavior belongs to the window. Native capture belongs to
the workspace renderer's recorder, and OBS belongs to the worker. Changing
how the overlay appears in a screen share must preserve the live recording.

- Distinguish a visibility change, a media-track end or recorder failure
  logged by `recording.inputEnded`, and a confirmed automatic call end. Suggest/manual
  recordings do not inherit automatic stop ownership. Keep capture active
  if its track handling indicates it can continue.
- Extend `meeting panel can pause, close and reopen with the same recording`
  in `apps/desktop/tests/scenarios.spec.ts` for user-visible state. Use
  `apps/desktop/src/main/callRecording.test.ts` for ownership transitions. Use the same
  active recording ID across hide and reopen, and assert one explicit stop.
  A browser fixture cannot check whether a native sharing client shows or
  hides an Electron window. Record that as a separate platform smoke.
- On Windows dictation, delivery targets the focused window and terminal
  pane. Before changing focus or clipboard handling, read
  [verification](../../../../docs/verification.md) and use the existing
  delivery and trace tests. Timing events distinguish first draft from first
  insertion. Transcript tracing requires explicit opt-in.

For the desktop worker, preserve `STUDIO_MTNG_DATA`, per-directory overrides,
SQLite, and user-selected export destinations. Keep recovered media and its
queue state consistent. OBS owns its recording directory.
