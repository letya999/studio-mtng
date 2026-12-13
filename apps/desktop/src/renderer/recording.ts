import type { CaptureMode, LiveTrack } from '../shared/contracts'
import workletUrl from './shared/pcm.worklet.js?url&no-inline'
import { pcmRate } from './shared/streamPcm'

export function setupRecorder() {
  const api = window.studio
  if (!api) return
  let recorder: MediaRecorder | undefined
  let streams: MediaStream[] = []
  let context: AudioContext | undefined
  let writes = Promise.resolve()
  let stopped: Promise<void> | undefined
  let liveAudio: AudioContext | undefined
  let liveOffset = 0
  let pausedAt = 0
  let generation = 0
  let stopping = false

  async function release() {
    for (const stream of streams) for (const track of stream.getTracks()) track.stop()
    streams = []
    recorder = undefined
    if (context && context.state !== 'closed') await context.close()
    context = undefined
    const live = liveAudio
    liveAudio = undefined
    if (live && live.state !== 'closed') await live.close()
  }

  async function liveText(microphone: MediaStream, display: MediaStream | undefined, started: number) {
    const pcm = new AudioContext({ sampleRate: pcmRate })
    liveAudio = pcm
    try {
      await pcm.audioWorklet.addModule(workletUrl)
      if (liveAudio !== pcm) return
      const listen = (track: LiveTrack, source: MediaStream) => {
        const input = new AudioWorkletNode(pcm, 'studio-pcm-capture', {
          channelCount: 1, channelCountMode: 'explicit',
          processorOptions: { frameSize: 6400, limit: Number.POSITIVE_INFINITY },
        })
        let seenGeneration = -1
        let offset = 0
        input.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
          if (liveAudio !== pcm || recorder?.state !== 'recording') return
          if (generation !== seenGeneration) {
            seenGeneration = generation
            offset = Math.max(0, (performance.now() - started - liveOffset) / 1000 - data.length / pcmRate)
          }
          void api!.captureLive(track, data, offset).catch(() => {})
          offset += data.length / pcmRate
        }
        pcm.createMediaStreamSource(source).connect(input).connect(pcm.destination)
      }
      listen('microphone', microphone)
      if (display?.getAudioTracks().length) listen('call', display)
      await pcm.resume()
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
        const display = mode === 'screen' ? await navigator.mediaDevices.getDisplayMedia({
          video: { frameRate: { ideal: 15, max: 20 }, width: { ideal: 1920, max: 1920 } },
          audio: loopback,
        }) : undefined
        if (display) streams.push(display)
        const microphone = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: mode === 'screen', ...(input ? { deviceId: { exact: input } } : {}) },
        })
        streams.push(microphone)
        if (loopback && !display?.getAudioTracks().length) {
          throw new Error('Screen audio could not be captured. Check the Windows output device.')
        }
        let audio = microphone.getAudioTracks()
        if (display?.getAudioTracks().length) {
          context = new AudioContext()
          const mixed = context.createMediaStreamDestination()
          for (const source of [display, microphone]) {
            context.createMediaStreamSource(source).connect(mixed)
          }
          await context.resume()
          audio = mixed.stream.getAudioTracks()
          streams.push(mixed.stream)
        }
        const video = display?.getVideoTracks() ?? []
        recorder = new MediaRecorder(new MediaStream([...video, ...audio]), {
          mimeType: video.length ? 'video/webm;codecs=vp8,opus' : 'audio/webm;codecs=opus',
          ...(video.length ? { videoBitsPerSecond: 2_500_000 } : {}),
        })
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
