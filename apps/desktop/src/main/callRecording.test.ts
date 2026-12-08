import { expect, test } from 'bun:test'
import type { DetectedCall, Snapshot } from '../shared/contracts'
import { CallRecording } from './callRecording'

test('only a matching, unambiguous call owns a recording and only its departure stops it', () => {
  const coordinator = new CallRecording()
  const call: DetectedCall = { id: 'zoom-1', client: 'Zoom', started: '2026-12-05T09:00:00Z',
    state: 'active', offer: true, auto_event: 'event', meetings: [{ id: 'event', title: 'Daily', calendar_name: 'Work',
      start: '2026-12-05T09:00:00Z', mode: 'auto' }] }
  const reconnecting: DetectedCall = { ...call, state: 'reconnecting' }
  const second = { ...call, id: 'zoom-2' }
  const recording: Snapshot['recording'] = { active: true, id: 'manual', backend: 'native', started: call.started }
  expect(coordinator.action({ calls: [call], recording })).toBeUndefined()
  expect(coordinator.action({ calls: [], recording })).toBeUndefined()
  expect(coordinator.action({ calls: [call, second] })).toBeUndefined()
  expect(coordinator.action({ calls: [call] })).toEqual({ start: { id: call.id, event: 'event', automatic: true } })
  coordinator.attempt(call.id)
  expect(coordinator.action({ calls: [call] })).toBeUndefined()
  coordinator.started(call.id, 'owned', call.client)
  const owned = { ...recording, id: 'owned' }
  expect(coordinator.action({ calls: [reconnecting, second], recording: owned })).toBeUndefined()
  expect(coordinator.action({ calls: [call, { ...second, state: 'ended' }], recording: owned })).toBeUndefined()
  expect(coordinator.action({ calls: [second], recording: owned })).toEqual({ stop: 'owned' })
  expect(coordinator.action({ calls: [second], recording })).toBeUndefined()
  expect(coordinator.action({ calls: [second] })).toEqual({ start: { id: second.id, event: 'event', automatic: true } })
})

test('automatic capture starts unlinked and sees a late exact event without starting again', () => {
  const coordinator = new CallRecording()
  const call: DetectedCall = { id: 'meet', client: 'Google Meet', started: '2026-12-05T09:00:00Z',
    state: 'active', offer: true, auto_event: '', meetings: [] }
  expect(coordinator.action({ calls: [call] })).toEqual({ start: { id: 'meet', event: '', automatic: true } })
  coordinator.started(call.id, 'capture', call.client, true)
  const recording: Snapshot['recording'] = { active: true, id: 'capture', backend: 'native', started: call.started }
  expect(coordinator.action({ calls: [call], recording })).toBeUndefined()
  const exact = { ...call, offer: false, auto_event: 'invite' }
  expect(coordinator.action({ calls: [exact], recording })).toEqual({ link: { id: 'meet', event: 'invite', automatic: true } })
  coordinator.linked()
  expect(coordinator.action({ calls: [exact], recording })).toBeUndefined()
})
