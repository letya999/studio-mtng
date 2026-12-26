import type { LiveLine, LiveMeetingText, LiveTrack } from './contracts'
import type { Desktop } from './contracts'

const rate = 16_000
const historyLimit = 160
const bufferSeconds = 45
const bufferPackets = 225
const maxBlockSeconds = 12
type Track = { id: number; window: number; cursor: number; offset: number; end: number
  confirmed: string; text: string; draft: string }
type Packet = { track: LiveTrack; pcm: Float32Array; offset: number }

function encodePcm(pcm: Float32Array) {
  const bytes = new Uint8Array(pcm.buffer, pcm.byteOffset, pcm.byteLength)
  return btoa(String.fromCharCode(...bytes))
}

export class LiveMeeting {
  private state: LiveMeetingText['state'] = 'warming'
  private readonly lines: LiveLine[] = []
  private readonly queue: Packet[] = []
  private readonly tracks = new Map<LiveTrack, Track>()
  private readonly timestamp = performance.now()
  private sequence = 0
  private busy = false
  private closed = false
  private firstText = false
  private overflow = false

  constructor(private readonly engine: Pick<Desktop, 'call'>, model: string,
    private readonly report: (event: string, value: number) => void = () => {}, remote = false) {
    if (remote) this.session = crypto.randomUUID().replaceAll('-', '')
    this.start(model)
  }

  private readonly session?: string

  private request<T>(method: string, args: Record<string, unknown> = {}) {
    return this.session
      ? this.engine.call<T>('remoteLive', { method, session: this.session, args })
      : this.engine.call<T>(method, args)
  }

  private start(model: string) {
    void this.request('meetingStart', { model }).then(() => {
      if (this.closed) return
      this.state = 'ready'
      this.report('model.ready', Math.round(performance.now() - this.timestamp))
      void this.drain()
    }).catch(() => { this.fail() })
  }

  snapshot(elapsed = 0): LiveMeetingText {
    const open = [...this.tracks].flatMap(([track, row]) => this.line(track, row))
    const lagging = this.queue.length > 0 && elapsed - this.queue[0].offset > 3
    return {
      state: this.state === 'ready' && (lagging || this.overflow) ? 'lagging' : this.state,
      lines: [...this.lines, ...open].sort((a, b) => a.offset - b.offset).slice(-historyLimit),
    }
  }

  audio(track: LiveTrack, pcm: Float32Array, offset: number) {
    if (this.closed || this.state === 'unavailable') return
    while (this.queue.length && (this.queue.length >= bufferPackets || this.queue[0].offset < offset - bufferSeconds)) {
      this.queue.shift()
      if (!this.overflow) this.report('audio.gap', Math.round(offset * 1000))
      this.overflow = true
    }
    this.queue.push({ track, pcm, offset })
    void this.drain()
  }

  private async drain() {
    if (this.busy || this.state !== 'ready') return
    this.busy = true
    try {
      let packet: Packet | undefined
      while (!this.closed && (packet = this.queue.shift())) await this.decode(packet)
      if (!this.queue.length) this.overflow = false
    } catch { this.fail() }
    finally { this.busy = false }
  }

  // Offsets are the approximate PCM boundaries of the block, rather than word timestamps.
  private async decode({ track, pcm, offset }: Packet) {
    let row = this.tracks.get(track)
    const gap = !!row && offset - row.cursor > 0.15
    const reset = !row || gap || (!row.draft && !row.text && offset - row.window >= 60)
    if (!row || reset) {
      if (row) this.finish(track, row, gap)
      row = { id: ++this.sequence, window: offset, cursor: offset, offset, end: offset,
        confirmed: '', text: '', draft: '' }
      this.tracks.set(track, row)
    }
    const update = await this.request<{ confirmed: string; draft: string; boundary: boolean }>('meetingAudio', {
      track, reset, pcm: encodePcm(pcm),
    })
    if (this.closed) return
    const end = offset + pcm.length / rate
    const previous = row.text + ' ' + row.draft
    const addition = update.confirmed.startsWith(row.confirmed)
      ? update.confirmed.slice(row.confirmed.length).trim() : ''
    const draft = update.draft.trim()
    if (!row.text && !row.draft) row.offset = offset
    if (addition) row.text = [row.text, addition].filter(Boolean).join(' ')
    row.confirmed = update.confirmed
    row.draft = draft
    row.cursor = end
    if (previous !== row.text + ' ' + row.draft) row.end = end
    if (!this.firstText && (row.text || row.draft)) {
      this.firstText = true
      this.report('first.text', Math.round(performance.now() - this.timestamp))
    }
    if (!draft && row.text && update.boundary && (row.end - row.offset >= 4 || end - row.end >= 1.5)) {
      this.finish(track, row)
    } else if (row.text && row.end - row.offset >= maxBlockSeconds) {
      const tail = row.draft
      row.draft = ''
      this.finish(track, row)
      row.draft = tail
      row.offset = row.end = end
    }
  }

  private line(track: LiveTrack, row: Track): LiveLine[] {
    const text = [row.text, row.draft].filter(Boolean).join(' ')
    return text ? [{ id: row.id, track, offset: row.offset, end: row.end, text,
      ...(row.draft ? { draft: true, tail: row.draft } : {}) }] : []
  }

  private finish(track: LiveTrack, row: Track, interrupted = false) {
    for (const line of this.line(track, row)) {
      this.lines.push({ id: line.id, track, offset: line.offset, end: line.end, text: line.text,
        ...(interrupted && row.draft ? { interrupted: true } : {}) })
    }
    if (this.lines.length > historyLimit) this.lines.splice(0, this.lines.length - historyLimit)
    row.id = ++this.sequence
    row.text = row.draft = ''
  }

  private fail() {
    this.queue.length = 0
    if (this.closed) return
    if (this.session) {
      for (const [track, row] of this.tracks) this.finish(track, row, true)
      this.tracks.clear()
      this.state = 'warming'
      setTimeout(() => { if (!this.closed) this.start('server') }, 3000)
    } else this.state = 'unavailable'
    this.report('unavailable', Math.round(performance.now() - this.timestamp))
  }

  stop() {
    this.closed = true
    this.queue.length = 0
    void this.request('meetingStop').catch(() => {})
  }
}
