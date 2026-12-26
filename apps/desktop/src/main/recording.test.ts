import { expect, mock, test } from 'bun:test'
import type { DesktopHost } from './desktopHost'
import type { Dictation } from './dictation'

mock.module('electron', () => ({ app: {}, screen: {}, dialog: {} }))
const { createRecording } = await import('./recording')

function setup() {
  const commands: string[] = []
  const events: string[] = []
  let active = false
  const host = {
    engine: {
      async call(method: string, fields?: Record<string, unknown>) {
        commands.push(method)
        switch (method) {
          case 'snapshot':
          case 'liveSnapshot':
            return {
              settings: { capture_backend: 'obs', meeting_panel_auto: false },
              jobs: [], obs: { recording: active, capture_id: active ? 'current' : undefined },
            }
          case 'obsStart': active = true; return true
          case 'obsStop':
            expect(fields?.capture_id).toBe('current')
            active = false
            return
          case 'meetingPanel': return { title: 'Test' }
          default: throw new Error(method)
        }
      },
    },
    sendToMain: ({ event }: { event: string }) => events.push(event),
    refreshTray: async () => {},
  } as unknown as DesktopHost
  const voice = { active: false, trace: { enabled: false } }
  const controls = createRecording(host, voice as Dictation, () => 'extension')
  return { controls, commands, events, host, voice }
}

test('simultaneous starts share one recording and a stale stop cannot end it', async () => {
  const { controls, commands, events } = setup()
  const [one, two] = await Promise.all([controls.record(true), controls.record(true)])
  expect(one.id).toBe('current')
  expect(two.id).toBe(one.id)
  expect(commands.filter((method) => method === 'obsStart')).toHaveLength(1)
  expect(events).toEqual(['recordingStarted'])
  expect(controls.widget.window).toBeUndefined()
  expect(controls.widget.recording?.active).toBe(true)
  await controls.record(false, {}, undefined, 'old')
  expect(commands).not.toContain('obsStop')
  expect((await controls.currentSnapshot(true)).recording?.active).toBe(true)
  await controls.record(false, {}, undefined, one.id)
  expect(controls.widget.recording?.active).toBe(false)
  expect((await controls.currentSnapshot(true)).recording?.active).toBe(false)
})

test('recording checks current dictation and microphone ownership before calling the worker', async () => {
  const { controls, commands, host, voice } = setup()
  voice.active = true
  await expect(controls.record(true)).rejects.toThrow('Stop dictation')
  voice.active = false
  host.pcmProbe = 'permission'
  await expect(controls.record(true)).rejects.toThrow('microphone test')
  expect(commands).toEqual([])
  host.pcmProbe = undefined
  expect((await controls.record(true)).active).toBe(true)
})
