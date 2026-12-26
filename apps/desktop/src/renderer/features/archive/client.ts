import type { Desktop, Meeting, Model, SummarySettings } from '../../../shared/contracts'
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

export function workspaceApi(request: Request, words: Words): Pick<Desktop, 'call' | 'openLink' | 'onEvent'> {
  return {
    async call<T>(name: string, fields: Record<string, unknown> = {}) {
      try {
        if (name === 'downloadPrompt') {
          const { prompts } = await request<SummarySettings>('summarySettings', {})
          const prompt = prompts.find(row => row.id === fields.id)
          if (!prompt) throw new Error()
          download(prompt.name, prompt.body)
          return undefined as T
        }
        return await request<T>(name, fields)
      } catch (error) { throw new Error(failure(error, words)) }
    },
    async openLink(url) {
      if (!/^https?:\/\//i.test(url)) return
      if (window.studio) return window.studio.openLink(url)
      window.open(url, '_blank', 'noopener,noreferrer')
    },
    // Calendar authorization is managed outside this client.
    onEvent: () => () => {},
  }
}

export function installed(list?: Listing) {
  return list?.models?.filter(m => m.ready &&
    ['russian', 'fast_russian', 'multilingual'].includes(m.role)).map(m => m.id) ?? []
}

export type Preferences = {
  model: string; speakers: number; input: string; capture: 'mic' | 'video' | 'screen'; live: boolean
}
export function preferences(): Preferences {
  const defaults: Preferences = { model: '', speakers: 0, input: '', capture: 'mic', live: false }
  try { return { ...defaults, ...JSON.parse(localStorage.getItem('studio.server.preferences') || '{}') } }
  catch { return defaults }
}
