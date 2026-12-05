# studio-mtng interface

The workspace opens to a week calendar with seven equal day columns, a collapsible sidebar, and expandable calendar accounts. Day, week, month, and agenda views draw from the same calendars. Every workspace screen uses the same header actions. The header keeps Start recording visible and groups file import, dictation, and synchronization in its overflow menu. Timed views group overlapping events and show their individual times on selection. The tray keeps recording controls available while the workspace is closed.

| Level | Components |
| --- | --- |
| Atom | Button, icon, input, label, tag chip |
| Molecule | Action menu, date navigation, meeting material row, file location row, recording tabs |
| Cell | Workspace actions, overlap list, meeting description and participants, meeting materials, recording tags, transcript segment, file locations |
| Organism | Calendar grid, meeting details, recording confirmation, speaker review, transcript pane, library recording |
| Layout | Calendar workspace, meeting dialog and side panel, two-pane library, compact tray panel |

Vertical feature slices live in apps/desktop/src/renderer/features. Shared UI primitives live in apps/desktop/src/renderer/shared/ui. CSS tokens define surfaces, text, focus, borders, and recording states. The default follows the OS theme, with light and dark overrides in **Settings**.

Electron and Svelte share the English and Russian string catalog in `apps/desktop/src/shared/i18n.ts`. Calendar entries, participant names, and transcripts preserve their source text. Storybook includes button states, empty and busy calendars, and ready, empty, and processing meeting details.

### Meeting details

The dialog and side panel share one mounted details component. Switching presentation retains the selected meeting, expanded sections, and edits. Longer descriptions and participant lists expand in place. Missing description and participant sections are omitted.

Each material row presents the action available in its current state. Ready rows open the recording, transcript, or summary. Pending rows describe progress, and failed rows offer retry. File attachment and import are available when there is no transcript. Library navigation targets the linked recording. Calendar event links and conference links have independent provider labels.

### Library recording

The list and its filters remain visible beside the recording. The recording header keeps the name, date, duration, links, tags, and player above its four tabs. Meeting details opens first. A calendar material link selects the corresponding tab or focuses the player.

Meeting details reuses the calendar's description preview and participant list. Transcript opens in time order and supports search, speaker grouping, and direct Markdown download. Each segment plays its audio range and has its own text and speaker actions. Speaker review edits names across the recording. Summary renders Markdown and offers copy and download. Files shows original and exported local paths separately from Drive links.

Tag colors belong to the tag name and use the same palette in the recording header, list, calendar, and tag filter. Storybook exposes the four library tabs on a fixture. Browser tests exercise each new component and verify calendar links, persisted transcript edits, segment playback, and file actions through the app workspace.
