import { openCapture } from './shared/capture'
import type { CaptureMode } from '../shared/contracts'
import { liveCapture } from './shared/liveCapture'
import { pcmRate } from './shared/streamPcm'

export function setupRecorder() {
  const api = window.studio
  if (!api) return
  let recorder: MediaRecorder | undefined
  let closeCapture: (() => Promise<void>) | undefined
  let writes = Promise.resolve()
  let stopped: Promise<void> | undefined
  let liveAudio: AudioContext | undefined
  let liveOffset = 0
  let pausedAt = 0
  let generation = 0
  let stopping = false

  async function release() {
    recorder = undefined
    await closeCapture?.()
    closeCapture = undefined
    const live = liveAudio
    liveAudio = undefined
    if (live && live.state !== 'closed') await live.close()
  }

  async function liveText(microphone: MediaStream, display: MediaStream | undefined, started: number) {
    const pcm = new AudioContext({ sampleRate: pcmRate })
    liveAudio = pcm
    try {
      await liveCapture(pcm, microphone, display, () => liveAudio === pcm, () => recorder?.state === 'recording',
        () => generation, () => performance.now() - started - liveOffset,
        (track, data, offset) => { void api!.captureLive(track, data, offset).catch(() => {}) })
    } catch {
      if (liveAudio === pcm) liveAudio = undefined
      if (pcm.state !== 'closed') await pcm.close().catch(() => {})
    }
  }

  Object.assign(window, { studioRecorder: {
    async start(mode: CaptureMode, loopback: boolean, input = '', live = false) {
      if (recorder) throw new Error('A recording is already active.')
      if (!navigator.mediaDevices) throw new Error('Recording devices are unavailable.')
      writes = Promise.resolve()
      liveOffset = pausedAt = generation = 0
      stopping = false
      try {
        const capture = await openCapture(mode, loopback, input)
        const { display, microphone } = capture
        closeCapture = capture.close
        recorder = capture.recorder
        stopped = new Promise((resolve) => recorder?.addEventListener('stop', () => {
          resolve()
          if (!stopping) api.captureEnded('recorder')
        }, { once: true }))
        recorder.addEventListener('dataavailable', (event) => {
          if (event.data.size) {
            writes = writes.then(async () => api.captureChunk(new Uint8Array(await event.data.arrayBuffer())))
            void writes.catch(() => api.captureEnded('write'))
          }
        })
        recorder.addEventListener('error', () => api.captureEnded('recorder'), { once: true })
        for (const track of [...(display?.getTracks() ?? []), ...microphone.getAudioTracks()]) {
          track.addEventListener('ended', () => {
            const reason = track.kind === 'video' ? 'screen'
              : microphone.getTracks().includes(track) ? 'microphone' : 'loopback'
            const live = [display, microphone].some((stream) => stream?.getTracks().some((item) => item.readyState === 'live'))
            api.captureEnded(reason, live)
          }, { once: true })
        }
        recorder.start(1000)
        const started = Date.now()
        if (live) void liveText(microphone, display, performance.now()).catch(() => {})
        return started
      } catch (error) {
        await release()
        throw error
      }
    },
    pause(paused: boolean) {
      if (!recorder || recorder.state === 'inactive') throw new Error('The recording has ended.')
      if (paused && recorder.state === 'recording') {
        recorder.pause()
        pausedAt = performance.now()
      } else if (!paused && recorder.state === 'paused') {
        recorder.resume()
        liveOffset += performance.now() - pausedAt
        generation++
      }
    },
    async stop() {
      stopping = true
      try {
        if (recorder && recorder.state !== 'inactive') recorder.stop()
        if (recorder) await stopped
        await writes
      } finally { await release() }
    },
  } })
}
