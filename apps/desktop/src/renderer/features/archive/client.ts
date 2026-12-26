export type Row = {
  id: string; revision: number; title: string; started: string; duration: number
  state: 'ready' | 'running' | 'failed' | 'queued'; progress: number
  original: string; ext: string; audio: string; hasSummary: boolean
  edited: boolean; model: string; excerpt?: boolean
}
export type Document = Row & {
  segments: { start: number; end: number; speaker: string; text: string }[]
  summary: string
}
export type Listing = {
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
