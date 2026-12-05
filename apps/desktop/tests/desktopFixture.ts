import type { Desktop, DiagnosticEntry, Job, Meeting, Snapshot, SummarySettings, Transcript, PromptVersion, TagColor } from '../src/shared/contracts'
import { demo } from '../src/renderer/shared/fixture'

const now = new Date()
const meetingStart = new Date(now.getTime() - 10 * 60_000)
const meetingEnd = new Date(now.getTime() + 35 * 60_000)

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
export const options: SummarySettings = {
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

export const calls: { name: string; fields?: Record<string, unknown> }[] = []
export const dictationModel = { ready: Promise.resolve(), release: () => {} }
export const dictationAudio = { ready: Promise.resolve(), release: () => {}, held: false }
export const mediaSelection: { paths: string[] } = { paths: [] }
const revisions: PromptVersion[] = [{
  name: 'Release notes', body: '## First revision', version: 1, created_at: meeting.start,
}]
export const api: Desktop = {
  async call<T = void>(name: string, fields?: Record<string, unknown>): Promise<T> {
    calls.push({ name, fields })
    const index = options.prompts.findIndex((prompt) => prompt.id === fields?.id)
    let result: unknown
    switch (name) {
      case 'snapshot': result = snapshot; break
      case 'liveSnapshot': result = { ...snapshot, events: [], event_tags: {} }; break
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
      case 'match': result = [meeting]; break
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
          ? { ...person, name: String(fields?.name), emails: fields?.emails as string[] } : person)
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
      case 'setRecordingTags':
        snapshot.recording_tags = { ...snapshot.recording_tags, [String(fields?.id)]: (fields?.tags as string[]) }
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
        result = { tag: next, count }
        break
      }
      case 'summarySettings': result = options; break
      case 'promptHistory': result = [...revisions].reverse(); break
      case 'summaryMarkdown': result = markdown; break
      case 'meetingFile': result = null; break
      case 'preview': result = { available: true, audible: false, duration: 20, path: 'ignored' }; break
      case 'summarize': snapshot.summaries = { [job.id]: finished }; result = finished; break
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
    else snapshot.jobs = snapshot.jobs.filter((entry) => entry.id !== jobId)
  },
  reveal: async (id, kind) => { calls.push({ name: 'reveal', fields: { id, kind } }) },
  mcp: async () => '',
  extension: async () => {},
  showMain: async () => {},
  logUi: () => {},
  logs: async () => [
    { time: meeting.start, source: 'system', level: 'info', event: 'app.started', details: {} },
    { time: meeting.end, source: 'system', level: 'error', event: 'agent.failure', details: {} },
  ] satisfies DiagnosticEntry[],
  captureChunk: async () => {},
  captureEnded: () => {},
  pcmProbe: async (start) => { calls.push({ name: 'pcmProbe', fields: { start } }) },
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
  onEvent: () => () => {},
}
