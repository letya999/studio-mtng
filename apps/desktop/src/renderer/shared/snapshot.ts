import type { Snapshot } from '../../shared/contracts'

export function emptySnapshot(): Snapshot {
  return {
    version: 0, default_model: 'gigaam-v3-e2e-rnnt', jobs: [], events: [], calendars: [],
    accounts: [], destinations: [], models: [],
    obs: { connected: false, recording: false, started: '', origin: 'obs', problem: '', binary: '' },
    settings: {}, syncing: false, paths: { recordings: '', outputs: '', models: '' }, export_progress: {},
  }
}
