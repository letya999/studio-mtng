import type { Desktop, DiagnosticEntry, Job, LiveMeetingText, Meeting, MeetingPanel, MeetingWidgetCommand, MeetingWidgetState, Snapshot, StudioEvent, StudioPluginPreview, SummaryAgent, SummarySettings, Transcript, PromptVersion, TagColor } from '../src/shared/contracts'
import { demo } from '../src/renderer/shared/fixture'

const now = new Date()
const utcDayStart = new Date(now).setUTCHours(0, 0, 0, 0)
const meetingStart = new Date(Math.max(utcDayStart, now.getTime() - 10 * 60_000))
const meetingEnd = new Date(Math.min(utcDayStart + 86_400_000 - 1, now.getTime() + 35 * 60_000))

export const meeting: Meeting = {
  ...demo.events[0], title: 'Launch planning', description: 'Discuss the launch', attendees: ['Alex'],
  attendee_contacts: [{ name: 'Alex', email: 'alex@example.test' }],
  start: meetingStart.toISOString(), end: meetingEnd.toISOString(),
  url: 'https://calendar.example.test/launch', meeting_url: 'https://meeting.example.test/launch',
}
export const job: Job = {
  id: 'a'.repeat(32), title: 'Launch recording', description: '', attendees: [], event_key: meeting.id,
  source: '/test/launch.wav', started: meeting.start, ended: meeting.end, origin: 'file', state: 'ready',
  stage: null, progress: 1, audio_duration: 3725, audio_processed: 3725, error: null,
  meeting_url: null, model: null, diarize: 0, speaker_count: null, track: null,
  result: '/test/launch.md', names: {}, overrides: {},
  video_path: '/test/launch.wav', transcript_path: '/test/launch.md', summary_path: '/test/meeting-summary.md',
}
export const pendingJob: Job = { ...job, id: 'b'.repeat(32), title: 'Pending recording', event_key: null,
  started: new Date(meetingStart.getTime() - 120 * 60_000).toISOString(),
  ended: new Date(meetingStart.getTime() - 60 * 60_000).toISOString(), state: 'inbox', result: null }
export const transcript: Transcript = {
  job, audio: false, source_available: true, removable_video: false, duration: 3725, exports: [],
  segments: [{ text: 'Ship on Tuesday.', start: 0, end: 30, speaker: 'SPEAKER_00', timecode: '00:00 – 00:30' }],
}
export const snapshot: Snapshot = {
  ...demo, jobs: [job, pendingJob], events: [meeting], recording_tags: {},
  settings: { ...demo.settings, locale: 'en', calendar_zone: 'UTC', calendar_labels: { '1/north': 'Release calendar' } },
  models: [{ id: demo.default_model, role: 'primary', ready: true, downloading: false, bytes: 1, path: '', quantization: null }],
  paths: { outputs: '/test', recordings: '/test', models: '/test' },
}
export const pluginPath = 'C:/fixture/fixture-calendar.stplug'
export const pluginUpdatePath = 'C:/fixture/fixture-calendar-next.stplug'
export const rejectedPluginPath = 'C:/fixture/fixture-policy.stplug'
export const harnessPluginPath = 'C:/fixture/fixture-harness.stplug'
const fixtureHarness = { id: 'fixture-cli', name: 'Fixture CLI', kind: 'cli' as const,
  version: '1.0.0', executable: 'fixture', reasoning: false }
const fixtureCodex = { id: 'codex', name: 'Codex', kind: 'cli' as const, version: '1.0.0',
  reasoning: true, reasoningLevels: ['low', 'medium', 'high', 'xhigh'], models: { 'gpt-5.4': 'GPT-5.4' } }
export const calendarPlugin = {
  id: 'test.calendar', version: '1.0.0', name: 'Fixture Calendar',
  origin: 'https://caldav.example.test', api: 1, auth: 'token', write: true,
  oauth_url: 'https://signin.example.test/authorize',
} satisfies NonNullable<Snapshot['calendar_plugins']>[number]
const updateManifest = { ...calendarPlugin, version: '2.0.0', write: true }
export const calendarPreview: Extract<StudioPluginPreview, { type: 'calendar' }> = {
  type: 'calendar', manifest: calendarPlugin, digest: 'fixture-calendar',
  source: JSON.stringify({ format: 1, type: 'calendar', ...calendarPlugin }, null, 2),
  update: { previous: '', additions: [], reconnect: false },
  module: { imports: ['extism:host/user · calendar_http'] },
  access: { network: [{ url: calendarPlugin.origin, kind: 'calendar' },
    { url: calendarPlugin.oauth_url, kind: 'signIn' }], dynamic: false, write: true },
}
export const pluginCalendar = {
  ...snapshot.calendars[0], id: 'default', account: 'calendar-fixture',
  name: 'Personal DAV Import', plugin: calendarPlugin.id, writable: true,
}
export const detectedCall = {
  id: 'call-one', client: 'Google Meet', started: meeting.start, state: 'active', offer: true,
  meetings: [{ id: meeting.id, title: meeting.title, start: meeting.start, calendar_name: 'Work', mode: 'observe' },
    { id: 'daily-second', title: 'Alternate daily', start: meeting.start, calendar_name: 'Team', mode: 'auto' }],
} satisfies NonNullable<Snapshot['calls']>[number]
export const driveFolder = {
  id: 'test-drive', type: 'drive', kind: 'transcript', label: 'Synthetic QA', folder: 'fixture-drive', account: 'other-account',
} satisfies Snapshot['destinations'][number]
export const options: SummarySettings = {
  harnesses: [
    fixtureCodex,
    { id: 'devin', name: 'Devin CLI', kind: 'cli', version: '1.0.0', reasoning: false,
      models: { 'claude-opus-4.6': 'Claude Opus 4.6' } },
    { id: 'custom', name: 'Custom CLI', kind: 'cli', version: '1.0.0', reasoning: true },
    { id: 'openai-compatible', name: 'OpenAI-compatible', kind: 'api',
      version: '1.0.0', reasoning: true },
  ],
  harnessPackages: [{ ...fixtureCodex, version: '1.1.0' }],
  agents: [
    { id: 'cli:codex', name: 'Codex', kind: 'cli', adapter: 'codex', model: 'gpt-5.4', reasoning: 'high', detected: true, executable: '/test/codex' },
    { id: 'cli:devin', name: 'Devin CLI', kind: 'cli', adapter: 'devin', model: '', reasoning: '', detected: true, executable: '/test/devin' },
  ],
  prompts: [{ id: 'release', name: 'Release notes', body: '## First revision', filename: 'release.md', version: 1 }],
  default_agent: 'cli:codex', default_prompt: 'release',
}
export const finished = {
  id: job.id, status: 'ready' as const, path: '/test/meeting-summary.md',
  available: true, updated_at: '2026-11-23T10:16:00Z',
}
export const markdown = '# Launch decisions\n\n| Decision | Owner |\n| --- | --- |\n| Ship on Tuesday | Alex |'
export const agendaMarkdown = markdown + '\n\n- [ ] Check delivery'
export const fixtureLive: LiveMeetingText = { state: 'lagging', lines: [
  { id: 1, track: 'microphone', offset: 54, end: 57, text: 'Fixture confirmed text' },
  { id: 2, track: 'call', offset: 60, end: 64, text: 'Fixture draft text', draft: true },
] }
export const fixturePanel: MeetingPanel = { id: job.id, series: 'daily-series', entries: [],
  agenda: [], agenda_index: 0, agenda_started: 0,
  description: 'Discuss the launch',
  description_html: '<h2>Discuss the launch</h2><p><a href="https://calendar.example.test/launch">Release link</a></p>',
}

export const calls: { name: string; fields?: Record<string, unknown> }[] = []
export const dictationModel = { ready: Promise.resolve(), release: () => {} }
export const dictationAudio = { ready: Promise.resolve(), release: () => {}, held: false }
export const mediaSelection: { paths: string[] } = { paths: [] }
export const calendarPluginPicker: { path: string | null } = { path: pluginPath }
const listeners = new Set<(event: StudioEvent) => void>()
const pausedCalendars = new Set<string>()
let widgetVisible = true
let widgetExpanded = false
export function finishRecognition() {
  transcript.recognizing = false
  for (const listener of listeners) listener({ event: 'speakerRecognition', data: { id: job.id } })
}
export function emitStudioEvent(event: StudioEvent) {
  for (const listener of listeners) listener(event)
}
export function finishDriveUpload(destination: string) {
  const folder = snapshot.destinations.find((row) => row.id === destination)!
  transcript.exports = [...transcript.exports, {
    kind: folder.kind, destination, url: 'https://drive.google.com/file/d/' + destination, verified: true,
  }]
  emitStudioEvent({ event: 'exported', data: { id: job.id } })
}
export function finishSummary(status: 'ready' | 'failed') {
  const summary = snapshot.summaries?.[job.id]
  if (!summary) throw new Error('The fixture summary was never started')
  const error = status === 'failed' ? 'Devin CLI rejected the model.' : null
  snapshot.summaries = { [job.id]: { ...summary, ...(status === 'ready' ? finished : {}), status, error: error ?? undefined } }
  const task = snapshot.tasks?.find((item) => item.id === job.id + ':summary')
  if (task) Object.assign(task, { state: status, error, action: error ? 'retry_summary' : '' })
  emitStudioEvent({ event: error ? 'summaryFailed' : 'summaryReady', data: { id: job.id } })
}
const revisions: PromptVersion[] = [{
  name: 'Release notes', body: '## First revision', version: 1, created_at: meeting.start,
}]
let mergedTranscript: Transcript | undefined
export const api: Desktop = {
  async call<T = void>(name: string, fields?: Record<string, unknown>): Promise<T> {
    calls.push({ name, fields })
    const index = options.prompts.findIndex((prompt) => prompt.id === fields?.id)
    let result: unknown
    switch (name) {
      case 'snapshot': result = snapshot; break
      case 'cancelTask': {
        const task = snapshot.tasks?.find((item) => item.id === fields?.id)
        if (task) Object.assign(task, { state: 'cancelled', action: 'retry' })
        const item = snapshot.jobs.find((job) => job.id === task?.job_id)
        if (item && task?.kind === 'transcription') item.state = 'cancelled'
        break
      }
      case 'removeRecording':
        snapshot.jobs = snapshot.jobs.filter((item) => item.id !== fields?.id)
        result = { recycleFailed: false }
        break
      case 'mergeRecordings': {
        const parts = (fields?.ids as string[]).map((id) => snapshot.jobs.find((item) => item.id === id)!)
        const merged = { ...job, id: 'f'.repeat(32), title: String(fields?.title) }
        snapshot.jobs = [...snapshot.jobs, merged]
        mergedTranscript = { ...transcript, job: merged, merged_parts: parts.map((part, index) =>
          ({ id: part.id, title: part.title, start: index * 30 })) }
        result = merged.id
        break
      }
      case 'folders':
        result = fields?.account === 'backup-drive-account'
          ? [{ id: 'backup', name: 'Backup', parent: null, writable: true }]
          : [{ id: 'projects', name: 'Projects', parent: null, writable: false },
            { id: 'weekly', name: 'Weekly calls', parent: 'projects', writable: true }]
        break
      case 'driveFolder': {
        const folder = { id: 'picked-' + String(fields?.folder), type: 'drive', account: fields?.account,
          kind: fields?.kind, folder: fields?.folder, label: 'Weekly calls' } as Snapshot['destinations'][number]
        snapshot.destinations = [...snapshot.destinations, folder]
        result = folder
        break
      }
      case 'authorize': result = 'https://accounts.google.com/fixture-consent'; break
      case 'calendarConnection': {
        if (!fields?.calendar) {
          snapshot.calendar_accounts = (snapshot.calendar_accounts ?? snapshot.accounts).map((account) =>
            account.id === fields?.account ? { ...account, calendar_connected: Boolean(fields.connected) } : account)
        } else {
          const key = fields.account + '/' + fields.calendar
          if (fields.connected) pausedCalendars.delete(key)
          else pausedCalendars.add(key)
        }
        const account = (snapshot.calendar_accounts ?? snapshot.accounts).find((row) => row.id === fields?.account)
        snapshot.calendars = snapshot.calendars.map((calendar) =>
          calendar.account === fields?.account ? { ...calendar, connected: account?.calendar_connected !== false
            && !pausedCalendars.has(calendar.account + '/' + calendar.id) } : calendar)
        break
      }
      case 'calendarRemoveConnection': {
        const removed = (item: { account: string }) =>
          item.account === fields?.account
        if (!fields?.calendar) {
          snapshot.calendar_accounts = (snapshot.calendar_accounts ?? snapshot.accounts)
            .filter((account) => account.id !== fields?.account)
        }
        snapshot.calendars = snapshot.calendars.filter((item) =>
          !removed(item) || fields?.calendar && item.id !== fields.calendar)
        snapshot.events = snapshot.events.map((item) =>
          removed(item) && (!fields?.calendar || fields.calendar === item.calendar)
            ? { ...item, calendar_removed: true } : item)
        break
      }
      case 'previewStudioPlugin':
        if (fields?.packaged === true && fields.id === fixtureCodex.id) {
          const manifest = options.harnessPackages![0]
          const previous = options.harnesses?.find(({ id }) => id === manifest.id)
          result = { type: 'harness', manifest, digest: 'codex-catalog', source: JSON.stringify(manifest),
            environment: [], update: { previous: previous?.version ?? '', additions: [], reconnect: false } }
          break
        }
        if (!calendarPluginPicker.path) { result = null; break }
        if (calendarPluginPicker.path === pluginPath || calendarPluginPicker.path === pluginUpdatePath) {
          if (fields?.type && (fields.type !== 'calendar' || fields.id !== calendarPlugin.id)) {
            throw new Error('Choose a package for the plugin you are updating.')
          }
          result = calendarPluginPicker.path === pluginPath ? calendarPreview : {
            ...calendarPreview, digest: 'fixture-calendar-next', manifest: updateManifest,
            update: { previous: '1.0.0', additions: [{ kind: 'write', value: '' }], reconnect: false },
          }
        } else if (calendarPluginPicker.path === rejectedPluginPath) {
          result = { ...calendarPreview, module: {
            imports: ['wasi_snapshot_preview1 · path_open'], problem: 'imports',
          } }
        } else if (calendarPluginPicker.path === harnessPluginPath) {
          if (fields?.type && (fields.type !== 'harness' || fields.id !== fixtureHarness.id)) {
            throw new Error('Choose a package for the plugin you are updating.')
          }
          result = { type: 'harness', manifest: fixtureHarness, digest: 'fixture-harness',
            source: '{"format":1,"type":"harness","id":"fixture-cli"}', environment: [],
            update: { previous: '', additions: [], reconnect: false } }
        } else throw new Error('Invalid Studio plugin file.')
        break
      case 'cancelStudioPlugin': break
      case 'installStudioPlugin':
        if (fields?.digest === 'fixture-calendar') snapshot.calendar_plugins = [calendarPlugin]
        else if (fields?.digest === 'fixture-calendar-next' && fields.approve === true) {
          snapshot.calendar_plugins = [updateManifest]
        }
        else if (fields?.digest === 'fixture-harness') options.harnesses?.push(fixtureHarness)
        else if (fields?.digest === 'codex-catalog') {
          options.harnesses = [...(options.harnesses ?? []).filter(({ id }) => id !== fixtureCodex.id), options.harnessPackages![0]]
        }
        else throw new Error('Invalid fixture digest')
        break
      case 'removeStudioPlugin':
        if (fields?.type === 'calendar') {
          snapshot.calendar_plugins = snapshot.calendar_plugins?.filter((plugin) => plugin.id !== fields?.id)
        } else options.harnesses = options.harnesses?.filter((plugin) => plugin.id !== fields?.id)
        break
      case 'openHarnessPackages': break
      case 'calendarPluginAuthorize':
        result = { id: 'fixture-browser-flow', url: 'https://signin.example.test/oauth' }
        break
      case 'calendarPluginAuthStatus':
        result = { status: 'failed', message: 'Calendar tools are unavailable on this portal.' }
        break
      case 'calendarPluginAuthCancel': break
      case 'calendarPluginConnect':
        snapshot.calendar_accounts = [...snapshot.accounts, {
          id: pluginCalendar.account, name: 'person@example.test', email: 'person@example.test',
          calendar_plugin: String(fields?.plugin), full_drive: false,
        }]
        snapshot.calendars = [...snapshot.calendars, pluginCalendar]
        break
      case 'calendarWrite': {
        if (fields?.action === 'delete') {
          snapshot.events = snapshot.events.filter((event) => event.id !== fields.id)
          result = { deleted: true }
          break
        }
        const values = fields?.values as { summary: string } | undefined
        if (fields?.action === 'update') {
          const current = snapshot.events.find((event) => event.id === fields.id)!
          result = { ...current, title: values?.summary ?? current.title }
          snapshot.events = snapshot.events.map((event) => event.id === current.id ? result as Meeting : event)
          break
        }
        const target = snapshot.calendars.find((row) => row.id === fields?.calendar && row.account === fields?.account) ?? pluginCalendar
        const original = snapshot.events.find((event) => event.id === fields?.original) ?? meeting
        const occurrence = original.occurrence ?? original.id
        const copy = { ...original, id: 'fixture-copy', title: values?.summary ?? original.title,
          account: target.account, calendar: target.id, calendar_name: target.name, calendar_plugin: target.plugin,
          attendees: [], attendee_contacts: [], organizer_copy: true, remote_id: 'remote-copy', occurrence }
        snapshot.events = snapshot.events.map((event) => event.id === original.id ? { ...event, occurrence } : event)
        snapshot.events = [...snapshot.events, copy]
        result = copy
        break
      }
      case 'liveSnapshot': result = { ...snapshot, events: [], event_tags: {} }; break
      case 'recordDetected':
        snapshot.recording = { active: true, started: meeting.start, id: job.id, call: String(fields?.id),
          backend: 'native', mode: 'screen', loopback: true, metadata: { title: meeting.title, event_key: fields?.event },
          panel: structuredClone(fixturePanel), live: fixtureLive }
        if (fields?.id) {
          widgetVisible = widgetExpanded = true
          calls.push({ name: 'widget.open' })
        }
        break
      case 'meetingAnnotation': {
        const panel = snapshot.recording?.panel
        if (!panel) break
        if (fields?.action === 'mark' || fields?.action === 'note') {
          panel.entries.push({ id: `entry-${panel.entries.length}`, offset: 61, kind: fields.action,
            text: typeof fields.text === 'string' ? fields.text : '' })
        }
        if (fields?.action === 'agenda') panel.agenda = fields.agenda as typeof panel.agenda
        if (fields?.action === 'document') panel.markdown = String(fields.markdown)
        if (fields?.action === 'next') { panel.agenda_index++; panel.agenda_started = 61 }
        transcript.meeting_panel = structuredClone(panel)
        result = structuredClone(panel)
        break
      }
      case 'recordStop':
        if (snapshot.recording) snapshot.recording = { ...snapshot.recording, active: false }
        break
      case 'calendarDrive': {
        const selected = fields?.kinds as string[]
        snapshot.settings.calendar_drive = { [String(fields?.calendar)]: { folder: String(fields?.destination),
          destinations: Object.fromEntries(selected.map((kind) => [kind, fields?.destination])) } }
        break
      }
      case 'exportCalendar':
        transcript.exports = [{ kind: 'transcript', destination: String(fields?.destination),
          name: 'launch.md', url: 'https://drive.google.com/file/d/fixture-drive' }]
        break
      case 'removeDriveOriginal': {
        const copy = transcript.exports.find((row) => row.destination === fields?.destination && row.verified)
        if (!copy || copy.kind !== 'summary') throw new Error('The summary Drive copy is missing')
        job.summary_path = null
        job.summary_url = copy.url
        snapshot.summaries = { [job.id]: { ...finished, available: false } }
        break
      }
      case 'inspectMediaBatch':
        result = (fields?.paths as string[]).map((path, index) => ({
          path, name: path.split('/').at(-1), started: new Date(Date.parse(meeting.start) + index * 60_000).toISOString(),
          ended: new Date(Date.parse(meeting.start) + index * 60_000 + 30_000).toISOString(),
        }))
        break
      case 'submitTranscriptionBatch': {
        const results = (fields?.paths as string[]).map((path, index) => {
          if (path.includes('broken')) return { path, error: 'Choose a supported audio or video file' }
          const id = String(index + 3).repeat(32)
          if (!snapshot.jobs.some((job) => job.source === path)) {
            snapshot.jobs.push({ ...pendingJob, id, title: path.split('/').at(-1) ?? path, source: path, state: 'queued' })
          }
          return { path, id, state: 'queued', existing: false }
        })
        result = { batch_id: 'batch', results }
        break
      }
      case 'localFolder':
        result = {
          id: 'local-' + String(fields?.kind), type: 'local', kind: fields?.kind,
          label: 'Target folder', folder: fields?.path,
        }
        break
      case 'transcript':
        if (mergedTranscript && fields?.id === mergedTranscript.job.id) {
          result = mergedTranscript
          break
        }
        result = { ...transcript, job: { ...transcript.job }, segments: transcript.segments.map((line, index) => {
          const speakerId = line.speaker_id ?? line.speaker
          const assigned = line.assigned_speaker_id
          const person = snapshot.people?.find((profile) => profile.id === line.person_id)
          return { ...line, speaker_id: speakerId, speaker: person?.name ?? (assigned
            ? transcript.job.names[assigned] ?? assigned
            : transcript.job.overrides[index] ?? transcript.job.names[speakerId] ?? line.speaker) }
        }) }
        break
      case 'editTranscriptLine':
      case 'editTranscriptLines': {
        const rows = name === 'editTranscriptLine' ? [{ index: Number(fields?.index) }]
          : fields?.selection as { index: number }[]
        let id = fields?.person_id as string | undefined
        const attendee = meeting.attendee_contacts?.find((entry) => entry.email === fields?.attendee_email)
        const newName = fields?.create_name as string | undefined ?? attendee?.name
        if (newName) {
          id = newName.toLowerCase()
          snapshot.people = [...(snapshot.people ?? []), { id, name: newName, emails: attendee ? [attendee.email] : [] }]
        }
        for (const { index } of rows) {
          const line = transcript.segments[index]
          if (typeof fields?.text === 'string') line.text = fields.text
          if (typeof fields?.speaker_id === 'string') {
            line.assigned_speaker_id = fields.speaker_id
            line.person_id = undefined
          }
          if (id) { line.assigned_speaker_id = undefined; line.person_id = id }
        }
        break
      }
      case 'match': result = snapshot.events; break
      case 'configureProcessing': {
        const { url, username, video, days, live, archive } = fields ?? {}
        snapshot.settings.processing = url ? { url, username, video, days, live, archive } as typeof snapshot.settings.processing : {}
        break
      }
      case 'preferences': Object.assign(snapshot.settings, fields?.values); break
      case 'importModel':
        snapshot.models = [...snapshot.models, { ...snapshot.models[0], role: 'dictation',
          id: 'imported-stream--v2', label: 'Imported stream', languages: ['en'], version: '2' }]
        break
      case 'queue': {
        const metadata = fields?.metadata as Partial<Job>
        snapshot.jobs = snapshot.jobs.map((item) => item.id === fields?.id
          ? { ...item, ...metadata, state: 'queued' }
          : item)
        break
      }
      case 'linkMeeting': {
        const metadata = fields?.metadata as Partial<Job>
        snapshot.jobs = snapshot.jobs.map((item) => item.id === fields?.id ? { ...item, ...metadata } : item)
        if (fields?.id === transcript.job.id) transcript.job = { ...transcript.job, ...metadata }
        result = snapshot.jobs.find((item) => item.id === fields?.id)
        break
      }
      case 'names': {
        // Match Electron's structured-clone boundary instead of accepting renderer proxies.
        const submitted = structuredClone(fields)
        transcript.job = {
          ...transcript.job,
          names: { ...(submitted?.names as Record<string, string>) },
          overrides: { ...(submitted?.overrides as Record<string, string>) },
        }
        for (const name of Object.values(transcript.job.names)) {
          const id = name.toLowerCase()
          if (!snapshot.people?.some((person) => person.id === id)) {
            snapshot.people = [...(snapshot.people ?? []), { id, name }]
          }
        }
        break
      }
      case 'people':
        result = (snapshot.people ?? []).map((person) => ({
          ...person, recordings: Object.values(transcript.job.names).includes(person.name)
            || transcript.segments.some((line) => line.person_id === person.id)
            ? [{ id: transcript.job.id, title: transcript.job.title, started: transcript.job.started, examples: [] }]
            : [],
        }))
        break
      case 'addPerson': {
        const name = String(fields?.name).trim()
        result = { id: name.toLowerCase(), name }
        snapshot.people = [...(snapshot.people ?? []), { id: name.toLowerCase(), name }]
        break
      }
      case 'updatePerson':
        snapshot.people = snapshot.people?.map((person) => person.id === fields?.id
          ? { ...person, name: String(fields?.name), emails: fields?.emails as string[], is_self: fields?.is_self === true }
          : { ...person, is_self: fields?.is_self === true ? false : person.is_self })
        break
      case 'linkParticipant': {
        const email = String(fields?.email)
        if (fields?.create_name) {
          const name = String(fields.create_name)
          snapshot.people = [...(snapshot.people ?? []), { id: name.toLowerCase(), name, emails: [email] }]
        } else {
          snapshot.people = snapshot.people?.map((person) => person.id === fields?.person_id
            ? { ...person, emails: [...(person.emails ?? []), email] } : person)
        }
        break
      }
      case 'rediarize':
        transcript.job = {
          ...transcript.job, diarization_state: 'queued', speaker_count: (fields?.speaker_count as number) ?? null,
        }
        break
      case 'recognizeSpeakers':
        transcript.recognizing = true
        break
      case 'setRecordingTags':
        snapshot.recording_tags = { ...snapshot.recording_tags, [String(fields?.id)]: (fields?.tags as string[]) }
        snapshot.tag_catalog = [...new Set([...(snapshot.tag_catalog ?? []), ...fields?.tags as string[]])]
        result = fields?.tags
        break
      case 'setEventTags':
        snapshot.event_tags = { ...snapshot.event_tags, [String(fields?.id)]: (fields?.tags as string[]) }
        snapshot.tag_catalog = [...new Set([...(snapshot.tag_catalog ?? []), ...fields?.tags as string[]])]
        result = fields?.tags
        break
      case 'setTagColor':
        snapshot.tag_colors = { ...snapshot.tag_colors, [String(fields?.tag)]: fields?.color as TagColor }
        break
      case 'renameRecordingTag': {
        const oldTag = String(fields?.old).toLocaleLowerCase()
        const next = String(fields?.new)
        let count = 0
        snapshot.recording_tags = Object.fromEntries(Object.entries(snapshot.recording_tags ?? {}).map(([id, tags]) => {
          if (!tags.some((tag) => tag.toLocaleLowerCase() === oldTag)) return [id, tags]
          count += 1
          return [id, [...new Set(tags.map((tag) => tag.toLocaleLowerCase() === oldTag ? next : tag))]]
        }))
        snapshot.event_tags = Object.fromEntries(Object.entries(snapshot.event_tags ?? {}).map(([id, tags]) =>
          [id, tags.map((tag) => tag.toLocaleLowerCase() === oldTag ? next : tag)]))
        snapshot.tag_catalog = snapshot.tag_catalog?.map((tag) => tag.toLocaleLowerCase() === oldTag ? next : tag)
        result = { tag: next, count }
        break
      }
      case 'summarySettings':
        result = { ...options, agents: options.agents.map((agent) => ({ ...agent,
          harnessMissing: !options.harnesses?.some(({ id }) => id === agent.adapter) })) }
        break
      case 'saveSummaryAgent': {
        const agent = fields as SummaryAgent
        options.agents = options.agents.map((item) => item.id === agent.id ? { ...item, ...agent } : item)
        break
      }
      case 'importPromptFolder':
        options.prompts.push({ id: 'imported', name: 'Weekly planning', filename: 'weekly.md',
          body: '- [ ] Check milestones\n\n| Item |\n| --- |\n| Plan |', version: 1 })
        result = { imported: ['imported'], skipped: 1, failed: 1 }
        break
      case 'promptHistory': result = [...revisions].reverse(); break
      case 'summaryMarkdown': result = markdown; break
      case 'meetingFile': result = null; break
      case 'preview': result = { available: true, audible: false, duration: 20, path: 'ignored' }; break
      case 'summarize': {
        const summary = { ...finished, status: 'running' as const, available: false,
          path: null, agent_id: String(fields?.agent_id) }
        snapshot.summaries = { [job.id]: summary }
        snapshot.tasks = [...(snapshot.tasks ?? []).filter((item) => item.id !== job.id + ':summary'),
          { id: job.id + ':summary', job_id: job.id, kind: 'summary', title: job.title,
            event_key: job.event_key, started: job.started, state: 'running', stage: 'summary',
            progress: 0, error: null, result: null, result_available: false, action: '' }]
        result = summary
        break
      }
      case 'saveSummaryPrompt': {
        const name = String(fields?.name)
        const body = String(fields?.body)
        const id = String(fields?.id || 'added')
        const version = (options.prompts[index]?.version ?? 0) + 1
        const saved = { id, name, body, version, filename: id + '.md' }
        if (index < 0) options.prompts.push(saved)
        else options.prompts[index] = saved
        revisions.push({ name, body, version, created_at: meeting.end })
        result = saved
        break
      }
      case 'summaryDefault':
        if (fields?.kind === 'agent') options.default_agent = String(fields.id)
        else options.default_prompt = String(fields?.id)
        break
    }
    return result as T
  },
  choose: async () => null,
  chooseMany: async () => mediaSelection.paths.splice(0),
  openLink: async (url) => { calls.push({ name: 'openLink', fields: { url } }) },
  openMeetingFile: async () => {},
  removeTranscript: async () => {},
  deleteTask: async (id) => {
    calls.push({ name: 'deleteTask', fields: { id } })
    const [jobId, kind] = id.split(':')
    const item = snapshot.jobs.find((entry) => entry.id === jobId)
    if (kind === 'summary') delete snapshot.summaries?.[jobId]
    else if (item?.state === 'ready' && item.diarization_state === 'failed') item.diarization_state = 'off'
    else if (item) Object.assign(item, { state: 'inbox', error: null })
    snapshot.tasks = snapshot.tasks?.filter((task) => task.id !== id)
  },
  reveal: async (id, kind) => { calls.push({ name: 'reveal', fields: { id, kind } }) },
  mcp: async () => '',
  extension: async (action) => { calls.push({ name: 'extension', fields: { action } }) },
  showMain: async () => {},
  logUi: () => {},
  logs: async () => [
    { time: meeting.start, source: 'system', level: 'info', event: 'app.started', details: {} },
    { time: meeting.end, source: 'system', level: 'error', event: 'agent.failure', details: {} },
  ] satisfies DiagnosticEntry[],
  captureChunk: async () => {},
  captureLive: async () => {},
  captureEnded: () => {},
  pcmProbe: async (start) => { calls.push({ name: 'pcmProbe', fields: { start } }) },
  async meetingWidget<T = void>(command: MeetingWidgetCommand): Promise<T> {
    if (command.action !== 'state') calls.push({ name: 'widget.' + command.action, fields: { ...command } })
    const recording = snapshot.recording
    const panel = recording?.panel ?? fixturePanel
    const state = (): MeetingWidgetState => {
      const current = snapshot.recording
      const id = current ? current.id ?? '' : panel.id
      return { id, title: id ? meeting.title : '', source: id ? 'Screen and Windows system audio' : '',
        active: current?.active ?? true, paused: current?.paused, visible: widgetVisible, expanded: widgetExpanded, elapsed: id ? 65 : 0,
        live: id ? current?.live ?? fixtureLive : undefined }
    }
    let result: unknown
    switch (command.action) {
      case 'state': result = state(); break
      case 'open': widgetVisible = widgetExpanded = true; break
      case 'expand': widgetExpanded = command.expanded; break
      case 'hide': widgetVisible = false; break
      case 'start':
        await api.call('recordDetected', { event: meeting.id })
        result = state()
        break
      case 'stop':
        if (command.id === state().id) await api.call('recordStop', { id: command.id })
        result = state()
        break
      case 'pause':
      case 'resume':
        if (recording?.active && recording.id === command.id) recording.paused = command.action === 'pause'
        result = state()
        break
      case 'agenda': result = structuredClone(panel); break
      case 'save':
        if (recording?.panel) return api.call<T>('meetingAnnotation', { action: 'document', markdown: command.markdown })
        panel.markdown = command.markdown; result = structuredClone(panel); break
      case 'annotate': return api.call<T>('meetingAnnotation', { action: command.kind, ...command.fields })
      case 'download': calls.push({ name: 'widget.file', fields: { markdown: panel.markdown } }); break
    }
    return result as T
  },
  async dictation(command, value) {
    const audio = value instanceof Float32Array ? value : undefined
    const audible = audio?.some((sample) => Math.abs(sample) > 0.03)
    calls.push({ name: `dictation.${command}`, fields: audio ? { audible, held: dictationAudio.held }
      : typeof value === 'string' ? { value } : undefined })
    if (command === 'arm') return { confirmed: '', draft: '', target: 'noField', capture: {
      input: snapshot.settings.audio_input ?? '', output: snapshot.settings.audio_output ?? '', signal: false,
    } }
    if (command === 'start') {
      await dictationModel.ready
      return { confirmed: '', draft: '', target: 'ready', model: 'Test streaming model' }
    }
    if (command === 'audio' && audible) {
      await dictationAudio.ready
      return { confirmed: 'Live partial', draft: ' text', target: 'paused' }
    }
    if (command === 'finish') return { confirmed: 'Live partial text, including the last word.', draft: '', target: 'ready' }
  },
  onEvent: (listener) => {
    listeners.add(listener)
    return () => { listeners.delete(listener) }
  },
}
