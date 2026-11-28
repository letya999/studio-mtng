# studio-mtng interface

The workspace opens to a week calendar with a mini-calendar and account filters. Day, week, month, and agenda views draw from the same calendars. Calendar colors identify meeting sources. Selecting an event opens a details panel and any linked transcripts. The tray keeps the record and stop actions available while the workspace is closed.

| Level | Components |
| --- | --- |
| Atom | Button, icon, input, label |
| Molecule | Date navigation, destination selector, participant picker |
| Cell | Calendar event, recording row, transcript segment |
| Organism | Calendar grid, recording confirmation, speaker review, export dialog |
| Layout | Workspace, list with details, compact tray panel |

Vertical feature slices live in apps/desktop/src/renderer/features. Shared UI primitives live in apps/desktop/src/renderer/shared/ui. CSS tokens define surfaces, text, focus, borders, and recording states. The default follows the OS theme, with light and dark overrides in **Settings**.

Built-in labels and messages are English. Electron and Svelte share the typed string catalog in apps/desktop/src/shared/i18n.ts. UI dates and times use English formatting and the local time zone. Calendar entries, participant names, and transcripts preserve their source text. Storybook shows button states, an empty calendar, and a busy four-account week in light and dark themes.
