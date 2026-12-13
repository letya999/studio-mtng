import type { Snapshot } from '../shared/contracts'

export type CallStart = { id: string; event: string; automatic: boolean }

export class CallRecording {
  private attempted = new Set<string>()
  private recorded = new Set<string>()
  owner?: { call: string; capture: string; client: string; automatic: boolean; findEvent: boolean }

  action({ calls = [], recording }: Pick<Snapshot, 'calls' | 'recording'>) {
    const present = new Set(calls.filter(({ state }) => state !== 'ended').map(({ id }) => id))
    for (const id of this.attempted) if (!present.has(id)) this.attempted.delete(id)
    for (const id of this.recorded) if (!present.has(id)) this.recorded.delete(id)
    if (this.owner && (!recording?.active || this.owner.capture !== recording.id)) this.owner = undefined
    const ownedCall = calls.find(({ id }) => id === this.owner?.call)
    if (this.owner?.automatic && ownedCall?.state === 'ended' && typeof ownedCall.auto_event === 'string') {
      return { stop: this.owner.capture } as const
    }
    if (this.owner?.findEvent && !recording?.metadata?.event_key) {
      const call = calls.find(({ id, state }) => id === this.owner?.call && state === 'active')
      if (call?.auto_event) return { link: { id: call.id, event: call.auto_event, automatic: true } } as const
    }
    const eligible = calls.filter(({ state, offer }) => state === 'active' && offer)
    if (recording?.active || eligible.length !== 1) return
    const [call] = eligible
    if (this.attempted.has(call.id) || this.recorded.has(call.id) || typeof call.auto_event !== 'string') return
    return { start: { id: call.id, event: call.auto_event, automatic: true } } as const
  }

  attempt(id: string) { this.attempted.add(id) }
  hasAttempted(id: string) { return this.attempted.has(id) }
  hasRecording(id: string) { return this.recorded.has(id) }
  linked() { if (this.owner) this.owner.findEvent = false }

  keepOpen(capture: string) {
    if (this.owner?.capture === capture) this.owner.automatic = false
  }

  started(call: string, capture: string, client: string, automatic: boolean, findEvent = false) {
    this.recorded.add(call)
    this.owner = { call, capture, client, automatic, findEvent }
  }
}
