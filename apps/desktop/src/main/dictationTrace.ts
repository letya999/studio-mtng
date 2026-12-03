import { appendFileSync, mkdirSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import type { DictationUpdate } from '../shared/contracts'

export type TracedDictationUpdate = DictationUpdate & {
  trace?: { written: string; targetApp?: string; foregroundApp?: string }
}

export class DictationTrace {
  private readonly file: string
  private deadline = 0
  private size = 0
  private session?: symbol
  private number = 0
  private previous?: TracedDictationUpdate
  private audioAt = 0
  private samples = 0
  private peak = 0

  constructor(private readonly directory: string, private readonly now = Date.now) {
    this.file = join(directory, 'dictation-trace.jsonl')
    try {
      if (now() - statSync(this.file).mtimeMs >= 24 * 60 * 60_000) rmSync(this.file)
    } catch { /* There may be no previous trace. */ }
  }

  get enabled() { return this.now() < this.deadline }

  setEnabled(enabled: boolean) {
    if (!enabled) {
      this.write('trace.stop')
      this.deadline = 0
      this.session = undefined
      this.previous = undefined
      return
    }
    try {
      mkdirSync(this.directory, { recursive: true })
      writeFileSync(this.file, '', { mode: 0o600 })
      this.deadline = this.now() + 30 * 60_000
      this.size = 0
      this.number = 0
      this.session = undefined
      this.previous = undefined
      this.write('trace.start', { expiresAt: new Date(this.deadline).toISOString() })
    } catch { this.deadline = 0 }
  }

  accepts(token: symbol) { return this.enabled && token === this.session }

  start(token: symbol) {
    if (!this.enabled) return
    this.session = token
    this.number++
    this.previous = undefined
    this.samples = this.peak = 0
    this.audioAt = this.now()
    this.write('session.start')
  }

  event(token: symbol, event: string, details: Record<string, unknown> = {}) {
    if (this.accepts(token)) this.write(event, details)
  }

  audio(token: symbol, pcm: Float32Array) {
    if (!this.accepts(token)) return
    this.samples += pcm.length
    for (const sample of pcm) this.peak = Math.max(this.peak, Math.abs(sample) || 0)
    if (this.now() - this.audioAt >= 1000) this.flushAudio()
  }

  private flushAudio() {
    if (!this.samples) return
    this.write('audio.level', { samples: this.samples, peak: Math.min(1, this.peak) })
    this.samples = this.peak = 0
    this.audioAt = this.now()
  }

  update(token: symbol, phase: 'start' | 'audio' | 'finish', value: TracedDictationUpdate) {
    if (!this.accepts(token)) return
    const old = this.previous
    const { confirmed, draft, target, trace } = value
    if (phase !== 'audio' || !old || old.target !== target || old.confirmed !== confirmed || old.draft !== draft
      || old.trace?.foregroundApp !== trace?.foregroundApp || old.trace?.written !== trace?.written) {
      const before = old?.confirmed ?? ''
      const sent = trace?.written.slice(old?.trace?.written.length ?? 0)
      this.write('text.update', {
        phase, target, targetApp: trace?.targetApp, foregroundApp: trace?.foregroundApp,
        ...(confirmed.startsWith(before) ? { confirmedAdded: confirmed.slice(before.length) } : { confirmedReset: confirmed }),
        draft, sent,
      })
      this.previous = value
    }
  }

  end(token: symbol, event: 'session.finish' | 'session.cancel') {
    if (!this.accepts(token)) return
    this.flushAudio()
    this.write(event)
    this.session = undefined
    this.previous = undefined
  }

  private write(event: string, details: Record<string, unknown> = {}) {
    if (!this.enabled) return
    const line = JSON.stringify({ time: new Date(this.now()).toISOString(), event, session: this.number, ...details }) + '\n'
    try {
      this.size += Buffer.byteLength(line)
      if (this.size > 2 * 1024 * 1024) this.deadline = 0
      else appendFileSync(this.file, line)
    } catch { this.deadline = 0 }
  }
}
