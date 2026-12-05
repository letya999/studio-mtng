import type { CaptureMode } from '../shared/contracts'

export function setupRecorder() {
  const api = window.studio
  if (!api) return
  let recorder: MediaRecorder | undefined
  let streams: MediaStream[] = []
  let context: AudioContext | undefined
  let writes = Promise.resolve()
  let stopped: Promise<void> | undefined

  async function release() {
    for (const stream of streams) for (const track of stream.getTracks()) track.stop()
    streams = []
    recorder = undefined
    if (context && context.state !== 'closed') await context.close()
    context = undefined
  }

  Object.assign(window, { studioRecorder: {
    async start(mode: CaptureMode, loopback: boolean, input = '') {
      if (recorder) throw new Error('A recording is already active.')
      if (!navigator.mediaDevices) throw new Error('Recording devices are unavailable.')
      writes = Promise.resolve()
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
        stopped = new Promise((resolve) => recorder?.addEventListener('stop', () => resolve(), { once: true }))
        recorder.addEventListener('dataavailable', (event) => {
          if (event.data.size) {
            writes = writes.then(async () => api.captureChunk(new Uint8Array(await event.data.arrayBuffer())))
            void writes.catch(() => api.captureEnded())
          }
        })
        recorder.addEventListener('error', () => api.captureEnded(), { once: true })
        for (const track of [...video, ...microphone.getAudioTracks()]) {
          track.addEventListener('ended', () => api.captureEnded(), { once: true })
        }
        recorder.start(1000)
      } catch (error) {
        await release()
        throw error
      }
    },
    async stop() {
      try {
        if (recorder && recorder.state !== 'inactive') recorder.stop()
        if (recorder) await stopped
        await writes
      } finally { await release() }
    },
  } })
}
