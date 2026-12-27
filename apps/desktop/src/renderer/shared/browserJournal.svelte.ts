import type { DiagnosticEntry } from '../../shared/contracts'

const storageKey = 'studio.diagnostics'
const limit = 2000

export class BrowserJournal {
  private rows: DiagnosticEntry[] = []
  private timer?: ReturnType<typeof setTimeout>
  trace = $state(false)
  phrases = $state<string[]>([])

  constructor() {
    try {
      const stored = JSON.parse(sessionStorage.getItem(storageKey) ?? '[]')
      if (Array.isArray(stored)) this.rows = stored.slice(0, limit)
    } catch { /* Storage may be disabled. */ }
  }

  write(event: string, details: DiagnosticEntry['details'] = {}, error = false, source: DiagnosticEntry['source'] = 'system') {
    this.rows.unshift({ time: new Date().toISOString(), event, details, source, level: error ? 'error' : 'info' })
    this.rows.length = Math.min(this.rows.length, limit)
    try { sessionStorage.setItem(storageKey, JSON.stringify(this.rows)) }
    catch { /* Keep the in-memory log available. */ }
  }

  recent(server: DiagnosticEntry[]) {
    return [...this.rows, ...server].sort((a, b) => Date.parse(b.time) - Date.parse(a.time)).slice(0, limit)
  }

  setTrace(enabled: boolean) {
    clearTimeout(this.timer)
    this.trace = enabled
    this.phrases = []
    if (enabled) this.timer = setTimeout(() => this.setTrace(false), 30 * 60 * 1000)
  }

  clear() {
    this.setTrace(false)
    this.rows = []
    try { sessionStorage.removeItem(storageKey) } catch { /* Storage may be disabled. */ }
  }
}
