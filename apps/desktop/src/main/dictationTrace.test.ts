import { expect, test } from 'bun:test'
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { DictationTrace } from './dictationTrace'

test('dictation trace logs text only for opted-in sessions and distinguishes recognition from delivery', () => {
  const directory = mkdtempSync(join(tmpdir(), 'studio-dictation-trace-'))
  try {
    let now = 1_000_000
    const log = new DictationTrace(directory, () => now)
    const file = join(directory, 'dictation-trace.jsonl')
    const old = Symbol()
    log.start(old)
    log.update(old, 'finish', { confirmed: 'private', draft: '', target: 'ready' })
    expect(existsSync(file)).toBe(false)

    log.setEnabled(true)
    expect(log.accepts(old)).toBe(false)
    const session = Symbol()
    log.start(session)
    log.audio(session, new Float32Array([0.125, -0.25]))
    const paused = {
      confirmed: 'первая фраза', draft: ' следующ', target: 'paused' as const,
      trace: { written: '', targetApp: 'Notepad.exe', foregroundApp: 'Telegram.exe' },
    }
    log.update(session, 'audio', paused)
    log.update(session, 'audio', paused)
    log.update(session, 'finish', {
      confirmed: 'первая фраза готова', draft: '', target: 'ready',
      trace: { written: 'первая фраза готова', targetApp: 'Notepad.exe', foregroundApp: 'Notepad.exe' },
    })
    log.end(session, 'session.finish')
    now += 30 * 60_000
    expect(log.enabled).toBe(false)
    log.start(Symbol())
    const contents = readFileSync(file, 'utf8')
    const rows = contents.trim().split('\n').map((line) => JSON.parse(line))
    expect(rows.map((row) => row.event)).toEqual([
      'trace.start', 'session.start', 'text.update', 'text.update', 'audio.level', 'session.finish',
    ])
    expect(rows[2]).toMatchObject({ target: 'paused', confirmedAdded: 'первая фраза', sent: '', foregroundApp: 'Telegram.exe' })
    expect(rows[3]).toMatchObject({ target: 'ready', confirmedAdded: ' готова', sent: 'первая фраза готова', foregroundApp: 'Notepad.exe' })
    expect(rows[4]).toMatchObject({ samples: 2, peak: 0.25 })
    expect(contents).not.toContain('0.125')
    expect(contents).not.toContain('private')
  } finally { rmSync(directory, { recursive: true, force: true }) }
})
