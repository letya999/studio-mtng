import { expect, test } from 'bun:test'
import type { Engine } from './engine'
import { LiveMeeting } from './liveMeeting'

const pcm = new Float32Array(6400)
const tick = () => new Promise<void>((resolve) => setImmediate(resolve))

test('buffers the first audio during warm-up and grows one block through several partials', async () => {
  const packets: unknown[] = []
  const replies = [
    { confirmed: '', draft: 'Hello', boundary: false },
    { confirmed: 'Hello', draft: ' from', boundary: false },
    { confirmed: 'Hello from', draft: ' the meeting', boundary: false },
    { confirmed: 'Hello from the meeting', draft: '', boundary: true },
    { confirmed: 'Hello from the meeting', draft: '', boundary: true },
  ]
  let warmed!: () => void
  const ready = new Promise<void>((resolve) => { warmed = resolve })
  const reports: string[] = []
  const fixture = {
    call: (method: string, values?: Record<string, unknown>) => {
      if (method === 'meetingStart') return ready
      if (method === 'meetingAudio') {
        packets.push(values?.reset)
        return Promise.resolve(replies.shift())
      }
      return Promise.resolve()
    },
  }
  const live = new LiveMeeting(fixture as Pick<Engine, 'call'>, 'test-streaming-model', (name) => reports.push(name))
  live.audio('microphone', pcm, 0)
  live.audio('microphone', pcm, 0.4)
  live.audio('microphone', pcm, 0.8)
  expect(live.snapshot(1.2).state).toBe('warming')
  expect(packets).toHaveLength(0)
  warmed()
  await tick()
  expect(packets).toEqual([true, false, false])
  expect(live.snapshot().lines).toEqual([
    { id: 1, track: 'microphone', offset: 0, end: 0.8 + 0.4, text: 'Hello from the meeting', draft: true, tail: 'the meeting' },
  ])
  live.audio('microphone', pcm, 1.2)
  await tick()
  live.audio('microphone', pcm, 1.6)
  await tick()
  expect(live.snapshot().lines.map(({ text }) => text)).toEqual(['Hello from the meeting'])
  expect(reports).toEqual(['model.ready', 'first.text'])
  live.stop()
})

test('drops old warm-up packets to keep the buffer bounded and accounts for a later gap', async () => {
  let warmed!: () => void
  const ready = new Promise<void>((resolve) => { warmed = resolve })
  const resets: unknown[] = []
  const fixture = { call(method: string, values?: Record<string, unknown>) {
    if (method === 'meetingStart') return ready
    if (method === 'meetingAudio') {
      resets.push(values?.reset)
      return Promise.resolve({ confirmed: '', draft: 'Draft', boundary: false })
    }
    return Promise.resolve()
  } }
  const live = new LiveMeeting(fixture as Pick<Engine, 'call'>, 'test-streaming-model')
  live.audio('call', pcm, 0)
  live.audio('call', pcm, 47)
  warmed()
  await tick()
  expect(live.snapshot().lines[0]?.offset).toBe(47)
  expect(resets).toEqual([true])
  live.audio('call', pcm, 53)
  await tick()
  expect(live.snapshot().lines).toMatchObject([
    { offset: 47, interrupted: true }, { offset: 53, draft: true },
  ])
  expect(resets).toEqual([true, true])
  live.stop()
})

test('server live transcript uses a single private session from start to stop', async () => {
  const requests: Record<string, unknown>[] = []
  const engine = { call: async (method: string, fields: Record<string, unknown>) => {
    expect(method).toBe('remoteLive')
    requests.push(fields)
    return { confirmed: 'hello', draft: '', boundary: false }
  } }
  const live = new LiveMeeting(engine as Pick<Engine, 'call'>, 'server', undefined, true)
  live.audio('microphone', pcm, 0)
  await tick()
  expect(live.snapshot().lines[0].text).toBe('hello')
  live.stop()
  expect(requests.map((row) => row.method)).toEqual(['meetingStart', 'meetingAudio', 'meetingStop'])
  expect(requests[0].session).toMatch(/^[0-9a-f]{32}$/)
  expect(new Set(requests.map((row) => row.session)).size).toBe(1)
})
