# Studio plugin API

Start with the [plugin catalog](../plugins/README.md) for installation and examples.

A `.stplug` file is a ZIP archive with a root
`manifest.json`. Set `format` to `1` and `type` to `calendar` or `harness`.
Calendar packages also contain `connector.wasm`. Harness packages contain only
the manifest. Studio still imports legacy `.studioplugin` and `.studioharness`
files and loads existing installations.

### Calendar plugins

Review the server and permissions before installing a calendar plugin. Each
plugin can connect multiple accounts. Google uses the desktop OAuth JSON configured in
Studio. Install the Google Calendar plugin 1.1.0 or later to sync Google
calendars. Enable editing separately for each Google account. In
Yandex, use **Sign in in your browser**, grant calendar access on Yandex, and
paste the OAuth token shown there. Studio reads calendars and meetings from
the official Yandex 360 MCP endpoint with that token. Existing CalDAV
app-password connections retain their permissions after a plugin upgrade.

Open an event and choose **… → Copy to another calendar** to select a
destination with editing access. In **Settings → My calendars**, expand an
account to pause or resume sync for the account or for individual calendars.
Pausing hides the calendars in Studio and retains the sign-in and recording
links. To refresh credentials, choose **Sign in again** in the account actions.
To remove an account, expand it and choose **Remove calendar account**. To
remove one calendar, use the trash button on its row. Removed calendars
stay out of the list during sync, while recordings retain their meeting
links. Add the same account again to import its removed calendars.

Use one of the examples in `plugins/calendar` to start a new connector. Give
it a unique ID. Updating the same ID keeps its connected
accounts and requires the same server and authentication method.

The file is a ZIP containing `manifest.json` and `connector.wasm`. Calendar API
v1 expects a `dispatch` export and exchanges UTF-8 JSON through Extism. The
[TypeScript helper](../plugins/calendar/protocol.ts) implements the handshake and
the HTTP bridge. Studio takes care of account settings, sync, and the calendar
interface.

### Sign-in methods

A plugin can add a `connections` array to its manifest. Each entry has a stable
`id`, a `kind`, and a `label`. Use `help` for setup instructions and
`label_ru` and `help_ru` for Russian. Studio uses the first entry by default
and lets the user select another method.

| Kind | What the user enters | What the plugin receives |
| --- | --- | --- |
| `basic` | HTTPS portal address, login, app password | `origin` from the portal address |
| `browser` | Grants access in the system browser | `mcp_url` from the manifest |
| `token` | MCP connection token | `mcp_url` from the manifest |
| `webhook` | Incoming webhook URL | The existing Bitrix24 webhook transport |
| `ical` | A private calendar subscription URL | The calendar's iCalendar feed |

An MCP entry declares an HTTPS `endpoint` and an exact list of `read_tools`.
Declare any OAuth `scopes` on the browser entry.
Studio authorizes browser methods using same-origin OAuth discovery, dynamic
client registration, PKCE S256, and a local callback. It keeps access and
refresh tokens in the system credential store. For Basic and MCP methods,
Studio attaches credentials to approved requests before sending them. The
WASM adapter receives the method ID in `connection` and its kind in
`connection_kind`. The adapter discovers calendars and translates provider
events into the format below. MCP adapters also return `account` and a stable
`account_id` that identifies both the portal and signed-in user. Studio
publishes a connection only after calendar discovery succeeds.

Google and Yandex packages using the original manifest fields continue to use
their existing sign-in flow. A package update can add new methods. Existing
method IDs, endpoints, and tool permissions stay pinned to their stored
connections. The Bitrix24 package demonstrates browser OAuth, token, CalDAV,
and webhook methods. The portal administrator must allow external MCP
connections for the browser and token methods. The portal also needs to
offer the calendar tools that the plugin uses.

| Command | Input fields | Result |
| --- | --- | --- |
| `describe` | None | `{ "api": 1 }` |
| `calendars` | None | `{ "items": […] }` with stable `id`, `summary`, and `accessRole` per calendar |
| `events` | `calendar`, UTC `start` and `end` | `{ "items": […] }` with stable `id`, `summary`, and `start` and `end` as `{dateTime}` or `{date}` |
| `create`, `update` | `calendar`, `id`, `event`, optional `version` | `{ "event": … }` with the saved event |
| `delete` | `calendar`, `id`, optional `version` | `{ "deleted": true }` |

Use the requested ID to deduplicate retries on create. Return an `etag` for
conditional updates and deletions when supported. Use a stable `iCalUID` to
identify copies across calendars on the same provider. Studio also lets the
user link copies across providers. A copy is independent, so later edits affect
the selected calendar. Copies omit invitations and contain one occurrence.

With the original manifest fields, third-party plugins support no authentication, Basic authentication with an
app password, or a Bearer token. Studio keeps the credential in the system
credential store and adds it only to requests for the manifest's public HTTPS
origin. The Google browser sign-in is specific to Google Calendar in API v1.

## Harness plugins and prompts

Studio discovers and invokes CLI harnesses through installed plugins. Each
Studio-supplied package is built from a separate directory with `manifest.json` in
[`plugins/harness`](../plugins/harness). Build the distributable files with
`python scripts/build-plugins.py --type harness`. The desktop build also
bundles these ready packages for installation from **Settings → Plugins**.
Packages can be removed and reinstalled independently of saved connections.
Existing profiles receive the previously built-in adapters once during upgrade.

To distribute a harness, package its UTF-8 manifest as a `.stplug` file with
`"format": 1` and `"type": "harness"`. Studio stores the installed manifest in
the profile's `harness-plugins` directory. The executable
comes from the installed CLI or the path selected in its Studio connection.
Detection looks for the executable on PATH and in the manifest's home-relative
directories. Studio launches it from a temporary folder with an argument
array and a bounded timeout.

Give a manifest an `api` value of `1`, a unique lowercase `id`, a `name`,
a `version`, and a `kind` of `cli` or `api`. Optional `models` maps model IDs
to labels. Optional `reasoningLevels` suggests values in the connection editor.
For CLI manifests,
`detect` can supply an executable stem and an array of home-relative
`directories`. Set `stdin` to send the task through standard input, or use
`{prompt_file}` in `args` to pass its temporary file. The `args` array can
expand `{model_args}`, `{reasoning_args}`, and `{extra}` using `modelArgs`,
`reasoningArgs`, and the connection settings. Choose `text`, `file-or-text`,
or `json-lines` output. The file mode looks for `{summary}` before using
stdout. An API manifest uses Studio's OpenAI-compatible transport and saved
endpoint and credentials.

Keep the plugin ID and connection type when releasing an update. An installed
manifest can replace a bundled version of the same harness. Removing the
installed manifest restores the bundled version when available. Your
connection settings and previous summaries stay in the profile.

In **Prompts**, **Import from folder** copies regular `.md`, `.markdown`, and
`.txt` files from the selected folder. It skips repeated imports of the same
file name and content, leaves the originals in place, and retains the local
versions of imported prompts. Prompts use the same rich Markdown editor as
Meeting Panel.
