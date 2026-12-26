import type { Job } from '../../../shared/contracts'
import type { Message } from '../../../shared/i18n'

export const states: Record<Job['state'], Message> = {
  inbox: 'pending', queued: 'queued', running: 'running', cancelled: 'cancelled',
  failed: 'failed', review: 'review', ready: 'ready',
}
export const stages: Record<string, Message> = {
  upload: 'processingUpload', offline: 'processingOffline',
  extract: 'extract', transcribe: 'transcription', diarize: 'diarization', export: 'exporting',
}
