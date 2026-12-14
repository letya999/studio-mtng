---
name: studio-meeting
description: >
  Maintain, run, and release the Studio Meeting desktop app and its local
  transcription engine. Use when asked to set up this checkout, fix the
  Meeting Panel or a recording, investigate transcription or dictation,
  add a calendar or AI harness plugin, or ship an installer for this
  repository. Recognize these requests even when Studio Meeting is
  unnamed and the workspace identifies this project. Do not use for
  generic meeting advice or unrelated transcription projects.
license: AGPL-3.0-only
compatibility: Agent Skills-compatible harness with access to the Studio Meeting checkout.
metadata:
  version: "1.0.0"
---

# Studio Meeting

Identify the user-visible workflow and the process that owns its state.
Read the root [repository rules](../../../AGENTS.md) and use the
[workspace and check guide](references/workspace.md) to verify available tools.

## Select the workflow

| Request | Open |
| --- | --- |
| Start the app, troubleshoot transcription, or choose a test | [Workspace and checks](references/workspace.md) |
| Prevent recording loss, investigate Meeting Panel visibility, or fix dictation | [Capture and data](references/capture.md) |
| Add a calendar method, change a harness, or test updates offline | [Plugin maintenance](references/plugins.md) |
| Package a release, document a change, or use the project visuals | [Release and documentation](references/release.md) |

Use synthetic fixtures, temporary profiles, and sanitized event names.
Before changing behavior, check local modifications and trace the owning
handler through to the renderer or worker. Confirm the result at the user's
entry point and report which platforms and checks you actually ran.
