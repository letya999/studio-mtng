import { reviewWasm } from '../../../shared/pluginReview'
import type { StudioPluginPreview, Job, Meeting, Model, Preferences as Settings, Snapshot, SummarySettings, TagColor, WorkspaceApi } from '../../../shared/contracts'
import { emptySnapshot } from '../../shared/snapshot'
import type { Words } from '../../../shared/i18n'

export type Row = {
  id: string; revision: number; title: string; started: string; duration: number
  tags?: string[]; attendees?: string; event?: string; speakers?: number
  stage?: string; failedStage?: string
  state: 'trash' | 'cancelled' | 'ready' | 'running' | 'failed' | 'queued'; progress: number
  original: string; ext: string; audio: string; hasSummary: boolean
  edited: boolean; model: string; excerpt?: boolean
}
export type DocumentAction = 'rename' | 'event' | 'tags' | 'summary' | 'export' | 'trash'
export type Document = Row & {
  segments: { start: number; end: number; speaker: string; text: string; speaker_id?: string; person_id?: string }[]
  notes?: string; summary: string
}
export type Listing = {
  profile?: Pick<Snapshot, 'calendars' | 'accounts' | 'calendar_accounts' | 'calendar_plugins' | 'destinations' |
    'google_authorizing' | 'google_oauth_path' | 'oauthRedirect' | 'authFailed' | 'events'> &
    { calendar_drive?: Settings['calendar_drive'] }
  events?: Meeting[]; defaultModel?: string
  tagState?: { events: Record<string, string[]>; colors: Record<string, TagColor>; version: number }
  models?: (Omit<Model, 'path' | 'downloading' | 'quantization'> & { quantization?: string | null })[]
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

function pickFiles(accept: string, multiple = false, folder = false) {
  return new Promise<File[]>(resolve => {
    const input = document.createElement('input')
    input.type = 'file'
    input.accept = accept
    input.multiple = multiple
    if (folder) input.webkitdirectory = true
    input.onchange = () => resolve(Array.from(input.files ?? []))
    input.oncancel = () => resolve([])
    input.click()
  })
}

async function importPrompts(request: Request) {
  const files = await pickFiles('.md,.markdown,.txt', true, true)
  if (!files.length) return null
  const { prompts } = await request<SummarySettings>('summarySettings', {})
  const imported: string[] = []
  let skipped = 0
  let failed = 0
  for (const file of files) {
    if (file.name.startsWith('.') || !/\.(md|markdown|txt)$/i.test(file.name)
        || file.webkitRelativePath.split('/').length > 2) continue
    const name = file.name.replace(/\.[^.]+$/, '').trim().slice(0, 120) || 'Prompt'
    if (file.size > 96004) { failed++; continue }
    try {
      const body = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()).replace(/\r\n?/g, '\n').trim()
      if (!body || body.length > 24000 || body.includes('\0')) { failed++; continue }
      if (prompts.some(p => p.name === name && p.body === body)) { skipped++; continue }
      const item = await request<SummarySettings['prompts'][number]>('saveSummaryPrompt', { id: '', name, body })
      imported.push(item.id)
      prompts.push(item)
    } catch (error) {
      if (String(error).includes('401')) throw error
      failed++
    }
  }
  return { imported, skipped, failed }
}

async function importHistory(request: Request) {
  const files = await pickFiles('.json', true)
  let count = 0
  for (const file of files) {
    const raw = JSON.parse(await file.text())
    if (!raw?.segments?.length || !Array.isArray(raw.segments)) continue
    // Keep local paths, word metadata and credentials out of the request.
    const title = String(raw.source_path || file.name).split(/[\\/]/).pop()!.replace(/\.[^.]+$/, '')
    const segments = raw.segments.map(({ start, end, speaker, text }: Document['segments'][number]) =>
      ({ start, end, speaker: speaker ?? '', text }))
    const bytes = new TextEncoder().encode(JSON.stringify({ title, segments }))
    const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
    const id = Array.from(hash.slice(0, 16), n => n.toString(16).padStart(2, '0')).join('')
    await request('import', { id, started: new Date(file.lastModified).toISOString(), title, segments,
      summary: '', audio: '', text_only: true })
    count++
  }
  return count
}

async function pluginPreview(request: Request, fields: Record<string, unknown>) {
  if (!fields.packaged) {
    const [file] = await pickFiles('.stplug,.studioplugin,.studioharness')
    if (!file) return null
    if (file.size > 12 * 1024 ** 2) throw new Error()
    const content = await new Promise<string>((resolve, reject) => {
      const reader = new FileReader()
      reader.onerror = reject
      reader.onload = () => resolve(String(reader.result).split(',')[1])
      reader.readAsDataURL(file)
    })
    fields = { ...fields, suffix: file.name.slice(file.name.lastIndexOf('.')).toLowerCase(), content }
  }
  const preview = await request<StudioPluginPreview & { wasm: string }>('previewStudioPlugin', fields)
  if (preview.type === 'calendar') {
    const { wasm, ...rest } = preview
    return { ...rest, module: await reviewWasm(wasm) }
  }
  return preview
}

export function workspaceApi(request: Request, words: Words, prefs: Preferences,
  save: (settings: Settings) => void, provider?: string): WorkspaceApi {
  return {
    async call<T>(name: string, fields: Record<string, unknown> = {}) {
      try {
        if (name === 'dictate') return await request<T>(name, { ...fields, model: prefs.dictation_model,
          language: prefs.dictation_language, languages: prefs.dictation_languages })
        if (name === 'importPromptFolder') return await importPrompts(request) as T
        if (name === 'importHistory') return await importHistory(request) as T
        if (name === 'previewStudioPlugin') return await pluginPreview(request, fields) as T
        if (name === 'setOAuthClient') {
          const [file] = await pickFiles('.json')
          if (!file) return undefined as T
          if (file.size > 65536) throw new Error()
          return await request<T>(name, { content: await file.text() })
        }
        if (name === 'preferences') {
          const values = fields.values as Settings
          for (const zone of [values.calendar_zone, ...Object.values(values.calendar_zones ?? {})]) {
            if (zone && zone !== 'local') new Intl.DateTimeFormat('en', { timeZone: zone })
          }
          save(values)
          return undefined as T
        }
        if (name === 'calendarConnection' && ['studio', 'web'].includes(String(fields.account))) {
          const key = fields.calendar ? fields.account + '/' + fields.calendar : String(fields.account)
          prefs.paused = { ...prefs.paused, [key]: !fields.connected }
          return undefined as T
        }
        if (name === 'summarySettings' && provider) {
          const config = await request<SummarySettings>(name, fields)
          if (config.agents.length) return config as T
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
      } catch (error) {
        if (name === 'setOAuthClient' || name === 'authorize') throw new Error(words.webOAuthError)
        if (name === 'previewStudioPlugin') throw new Error(words.webPluginError)
        throw new Error(error instanceof RangeError ? words.invalidTimeZone : failure(error, words))
      }
    },
    openLink,
    // Account changes arrive in the next server snapshot.
    onEvent: () => () => {},
  }
}

export function installed(list?: Listing) {
  return list?.models?.filter(m => m.ready &&
    ['russian', 'fast_russian', 'multilingual'].includes(m.role)).map(m => m.id) ?? []
}

export type Preferences = Pick<Settings, 'dictation_model' | 'dictation_language' | 'dictation_languages'> & {
  calendar?: Pick<Settings, 'calendar_poll' | 'calendar_labels' | 'calendar_colors' | 'calendar_zones' | 'account_labels'>
  paused?: Record<string, boolean>
  output?: string; dictionary?: string; panelAuto?: boolean; hideOnShare?: boolean
  signal?: boolean; shortcut?: string; hold?: boolean; widget?: boolean; autoCopy?: boolean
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
    state: row.state === 'trash' ? 'ready' : row.state, stage: row.stage ?? null, progress: row.progress,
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
  state.event_tags = list?.tagState?.events ?? {}
  const colors = list?.tagState?.colors ?? {}
  const all = [...Object.values(state.event_tags), ...Object.values(state.recording_tags)].flat()
  state.tag_colors = Object.fromEntries(all.map(tag => [tag, colors[tag.toLowerCase()]]))
  const names: Record<string, string> = { studio: 'Studio Meeting' }
  if (list?.services?.calendar) names.web = 'Google Calendar'
  state.settings = { ...prefs.calendar, audio_input: prefs.input, audio_output: prefs.output,
    dictation_language: prefs.dictation_language, dictation_languages: prefs.dictation_languages,
    dictation_model: prefs.dictation_model, dictation_dictionary: prefs.dictionary, dictation_hold: prefs.hold, dictation_hotkey: prefs.shortcut,
    dictation_widget: prefs.widget, dictation_copy: prefs.autoCopy, dictation_signal: prefs.signal,
    ...settings, model: prefs.model || list?.defaultModel }
  state.calendar_accounts = Object.entries(names).map(([id, name]) => ({
    id, name, email: name, full_drive: false, calendar_connected: !prefs.paused?.[id],
  }))
  state.calendars = state.calendar_accounts.map(({ id, name }) => ({
    id, account: id, name, writable: id === 'studio', primary: true, color: '#295fba',
    connected: !prefs.paused?.[id + '/' + id],
  }))
  if (list?.profile) {
    const { calendars, calendar_accounts, accounts, calendar_plugins, calendar_drive,
      google_authorizing, google_oauth_path, destinations, oauthRedirect, authFailed } = list.profile
    Object.assign(state, { accounts, calendar_plugins, google_authorizing, google_oauth_path, oauthRedirect, authFailed })
    state.settings.calendar_drive = calendar_drive
    state.calendar_accounts.push(...(calendar_accounts ?? []))
    state.calendars.push(...calendars)
    state.destinations.push(...destinations)
  }
  state.models = (list?.models ?? []).map(model => ({
    ...model, path: '', downloading: false, quantization: model.quantization ?? null,
  }))
  if (folder) {
    for (const kind of ['video', 'transcript', 'summary'] as const) {
      state.destinations.push({ id: kind, type: 'drive', kind, label: 'Google Drive', folder })
    }
  }
  return state
}
