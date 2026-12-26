import { expect, test } from 'bun:test'
import { mkdtempSync, readdirSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Diagnostics, engineErrorType, persistentEvent, safeError } from './diagnostics'

test('worker errors retain the exception class without private text', () => {
  expect(engineErrorType('sqlite3.OperationalError: private meeting')).toBe('OperationalError')
  expect(engineErrorType('ValueError: secret')).toBe('ValueError')
  expect(engineErrorType('Authorization: Bearer secret')).toBeUndefined()
  expect(engineErrorType('File "/private/path"')).toBeUndefined()
})

test('logs keep only the active and previous batches across restarts', () => {
  const directory = mkdtempSync(join(tmpdir(), 'studio-logs-'))
  try {
    const log = new Diagnostics(directory, 2)
    for (let number = 1; number <= 5; number++) log.write('ui', 'click', { number })
    const reopened = new Diagnostics(directory, 2)
    reopened.write('system', 'jobFailed', { number: 6, errorType: 'ValueError' }, 'error')
    const entries = reopened.recent()
    expect(entries.map((row) => row.details.number)).toEqual([6, 5, 4, 3])
    expect(entries[0].level).toBe('error')
    expect(readdirSync(directory).sort()).toEqual(['events.jsonl', 'events.previous.jsonl'])
    const detail = safeError('Cannot read "C:\\Users\\Alice\\meeting.wav" at https://example.test/auth?token=private')
    expect(detail).toContain('[path]')
    expect(detail).toContain('[url]')
    expect(detail).not.toContain('Alice')
    expect(detail).not.toContain('token')
    expect(safeError('Account alice@example.test was denied')).toBe('Account [email] was denied')
    expect(persistentEvent('sync', 'info')).toBe(false)
    expect(persistentEvent('sync', 'error')).toBe(true)
    expect(persistentEvent('jobStage', 'info')).toBe(true)
  } finally { rmSync(directory, { recursive: true, force: true }) }
})
