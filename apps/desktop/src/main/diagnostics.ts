import { appendFileSync, mkdirSync, readFileSync, renameSync, rmSync } from 'node:fs'
import { join } from 'node:path'
import type { DiagnosticEntry } from '../shared/contracts'

export class Diagnostics {
  private count?: number
  private readonly current: string
  private readonly previous: string

  constructor(private readonly directory: string, private readonly limit = 1000) {
    this.current = join(directory, 'events.jsonl')
    this.previous = join(directory, 'events.previous.jsonl')
  }

  private read(file: string): DiagnosticEntry[] {
    try {
      return readFileSync(file, 'utf8').split('\n').flatMap((line) => {
        if (!line) return []
        try { return [JSON.parse(line) as DiagnosticEntry] }
        catch { return [] }
      })
    } catch { return [] }
  }

  recent() {
    return [...this.read(this.previous), ...this.read(this.current)].slice(-2 * this.limit).reverse()
  }

  write(source: DiagnosticEntry['source'], event: string, details: DiagnosticEntry['details'] = {},
        level: DiagnosticEntry['level'] = 'info') {
    try {
      if (this.count === undefined) {
        mkdirSync(this.directory, { recursive: true })
        this.count = this.read(this.current).length
      }
      if (this.count >= this.limit) {
        rmSync(this.previous, { force: true })
        renameSync(this.current, this.previous)
        this.count = 0
      }
      const row: DiagnosticEntry = { time: new Date().toISOString(), source, level, event, details }
      appendFileSync(this.current, JSON.stringify(row) + '\n', 'utf8')
      this.count++
    } catch {
      // A full or unavailable disk must not interrupt recording or transcription.
    }
  }
}

export function safeError(message: string) {
  return message.replace(/https?:\/\/\S+/gi, '[url]')
    .replace(/\b[^\s<>"']+@[^\s<>"']+\.[^\s<>"']+/g, '[email]')
    .replace(/(?:[a-z]:[\\/]|\\\\)[^\r\n"']+/gi, '[path]')
    .replace(/(^|\s)\/(?:[^\s"']+\/)[^\s"']*/g, '$1[path]')
    .trim().slice(0, 400)
}

// stderr can contain transcripts, credentials and file names. Keep exception types only.
export function engineErrorType(line: string) {
  return /^(?:[\w.]+\.)?([A-Za-z]\w{0,60}(?:Error|Exception)|KeyboardInterrupt):/.exec(line.trim())?.[1]
}

export function persistentEvent(event: string, level: DiagnosticEntry['level']) {
  return event !== 'sync' || level !== 'info'
}
