import type { Job, Meeting, Model, Preferences as Settings, Snapshot, SummarySettings, WorkspaceApi } from '../../../shared/contracts'
import { emptySnapshot } from '../../shared/snapshot'
import type { Words } from '../../../shared/i18n'

export type Row = {
  id: string; revision: number; title: string; started: string; duration: number
  tags?: string[]; attendees?: string; event?: string; speakers?: number
  state: 'trash' | 'cancelled' | 'ready' | 'running' | 'failed' | 'queued'; progress: number
  original: string; ext: string; audio: string; hasSummary: boolean
  edited: boolean; model: string; excerpt?: boolean
}
export type Document = Row & {
  segments: { start: number; end: number; speaker: string; text: string; speaker_id?: string; person_id?: string }[]
  notes?: string; summary: string
}
export type Listing = {
  events?: Meeting[]; defaultModel?: string
  models?: Pick<Model, 'id' | 'role' | 'ready' | 'languages' | 'bytes'>[]
  meetings: Row[]; free: number; issues?: Record<string, string>
  services?: { provider?: string; calendar: boolean; folder?: string }
}
export type Request = <T>(action: string, data: Record<string, unknown>) => Promise<T>

export async function desktopAudio(request: Request, id: string) {
  const parts: BlobPart[] = []
  let offset = 0
  for (;;) {
    const part = await request<{ chunk: string; size: number; end: number }>('listen', { id, offset })
    const bytes = Uint8Array.from(atob(part.chunk), char => char.charCodeAt(0))
    if (!bytes.length || part.end !== offset + bytes.length || part.size > 512 * 1024 ** 2) {
      throw new Error('Invalid audio')
    }
    parts.push(bytes)
    offset = part.end
    if (offset === part.size) break
  }
  return URL.createObjectURL(new Blob(parts, { type: 'audio/flac' }))
}

export function download(title: string, body: string) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([body], { type: 'text/markdown;charset=utf-8' }))
  link.download = title.replace(/[\\/:*?"<>|]/g, '-') + '.md'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export function failure(reason: unknown, words: Words) {
  return /409|edited in the server/.test(String(reason)) ? words.archiveConflict : words.archiveFailed
}

export async function openLink(url: string) {
  if (!/^https?:\/\//i.test(url)) return
  if (window.studio) return window.studio.openLink(url)
  window.open(url, '_blank', 'noopener,noreferrer')
}

export function workspaceApi(request: Request, words: Words, prefs: Preferences,
  save: (settings: Settings) => void, provider?: string): WorkspaceApi {
  return {
    async call<T>(name: string, fields: Record<string, unknown> = {}) {
      try {
        if (name === 'preferences') {
          const values = fields.values as Settings
          for (const zone of [values.calendar_zone, ...Object.values(values.calendar_zones ?? {})]) {
            if (zone && zone !== 'local') new Intl.DateTimeFormat('en', { timeZone: zone })
          }
          save(values)
          return undefined as T
        }
        if (name === 'calendarConnection') {
          const key = fields.calendar ? fields.account + '/' + fields.calendar : String(fields.account)
          prefs.paused = { ...prefs.paused, [key]: !fields.connected }
          return undefined as T
        }
        if (name === 'summarySettings' && provider) {
          const config = await request<SummarySettings>(name, fields)
          return { ...config, default_agent: provider, agents: [
            { id: provider, name: provider, kind: 'api', model: '', reasoning: '' },
          ] } as T
        }
        if (name === 'downloadPrompt') {
          const { prompts } = await request<SummarySettings>('summarySettings', {})
          const prompt = prompts.find(row => row.id === fields.id)
          if (!prompt) throw new Error()
          download(prompt.name, prompt.body)
          return undefined as T
        }
        return await request<T>(name, fields)
      } catch (error) { throw new Error(error instanceof RangeError ? words.invalidTimeZone : failure(error, words)) }
    },
    openLink,
    // Calendar authorization is managed outside this client.
    onEvent: () => () => {},
  }
}

export function installed(list?: Listing) {
  return list?.models?.filter(m => m.ready &&
    ['russian', 'fast_russian', 'multilingual'].includes(m.role)).map(m => m.id) ?? []
}

export type Preferences = {
  calendar?: Pick<Settings, 'calendar_poll' | 'calendar_labels' | 'calendar_colors' | 'calendar_zones' | 'account_labels'>
  paused?: Record<string, boolean>
  model: string; speakers: number; input: string; capture: 'mic' | 'video' | 'screen'; live: boolean
}
export function preferences(): Preferences {
  const defaults: Preferences = { model: '', speakers: 0, input: '', capture: 'mic', live: false }
  try { return { ...defaults, ...JSON.parse(localStorage.getItem('studio.server.preferences') || '{}') } }
  catch { return defaults }
}

export function archiveJob(row: Row): Job {
  return {
    id: row.id, title: row.title, description: '', attendees: row.attendees?.split(',').filter(Boolean) ?? [],
    source: row.original || row.audio || '', started: row.started, ended: null, origin: 'archive',
    state: row.state === 'trash' ? 'ready' : row.state, stage: null, progress: row.progress,
    audio_duration: row.duration, audio_processed: 0, error: null, event_key: row.event || null,
    meeting_url: null, model: row.model, diarize: 0, speaker_count: row.speakers ?? null,
    track: null, result: row.state === 'ready' ? row.id : null, names: {}, overrides: {},
  }
}

export function archiveSnapshot(list: Listing | undefined, prefs: Preferences, settings: Settings, events: Meeting[]): Snapshot {
  const state = emptySnapshot()
  const folder = list?.services?.folder
  const meetings = list?.meetings ?? []
  state.events = events
  const keys = new Set(events.map(event => event.id))
  state.jobs = meetings.filter(row => row.state !== 'trash').map(row =>
    archiveJob(row.event && !keys.has(row.event) ? { ...row, event: '' } : row))
  state.summaries = Object.fromEntries(meetings.filter(row => row.hasSummary).map(row => [row.id,
    { id: row.id, status: 'ready' as const, available: true, path: null, updated_at: '' },
  ]))
  state.recording_tags = Object.fromEntries(meetings.map(row => [row.id, row.tags ?? []]))
  const names: Record<string, string> = { studio: 'Studio Meeting' }
  if (list?.services?.calendar) names.web = 'Google Calendar'
  state.settings = { ...prefs.calendar, ...settings, model: prefs.model || list?.defaultModel }
  state.calendar_accounts = Object.entries(names).map(([id, name]) => ({
    id, name, email: name, full_drive: false, calendar_connected: !prefs.paused?.[id],
  }))
  state.calendars = state.calendar_accounts.map(({ id, name }) => ({
    id, account: id, name, writable: id === 'studio', primary: true, color: '#295fba',
    connected: !prefs.paused?.[id + '/' + id],
  }))
  state.models = (list?.models ?? []).filter(model => model.ready).map(model => ({
    ...model, path: '', downloading: false, quantization: null,
  }))
  if (folder) {
    for (const kind of ['video', 'transcript', 'summary'] as const) {
      state.destinations.push({ id: kind, type: 'drive', kind, label: 'Google Drive', folder })
    }
  }
  return state
}
