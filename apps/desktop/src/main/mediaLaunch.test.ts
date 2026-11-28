import { expect, test } from 'bun:test'
import { resolve } from 'node:path'
import { launchMedia } from './mediaLaunch'

test('accepts the Explorer argument and a terminal-relative media file', () => {
  const cwd = process.cwd()
  expect(launchMedia(['--transcribe', 'file with spaces.MKV'], cwd)).toBe(resolve(cwd, 'file with spaces.MKV'))
  expect(launchMedia(['voice.vav'], cwd)).toBe(resolve(cwd, 'voice.vav'))
  expect(launchMedia(['--transcribe', 'other.exe'], cwd)).toBeUndefined()
  expect(launchMedia(['--transcribe'], cwd)).toBeUndefined()
})
