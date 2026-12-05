import workletUrl from './pcm.worklet.js?url&no-inline'

export const pcmRate = 16_000
export const pcmFrame = 320

export async function streamPcm(signal: AbortSignal, onFrame: (pcm: Float32Array) => void, seconds: number,
  device = '', onTrack?: (track: MediaStreamTrack) => void, onLost?: () => void) {
  const audio = { channelCount: 1, ...(device ? { deviceId: { exact: device } } : {}) }
  const mic = await navigator.mediaDevices.getUserMedia({ audio })
  const track = mic.getAudioTracks()[0]
  let context: AudioContext | undefined
  try {
    if (signal.aborted) return
    onTrack?.(track)
    context = new AudioContext({ sampleRate: pcmRate })
    if (context.sampleRate !== pcmRate) throw new Error('The microphone test requires 16 kHz audio.')
    await context.audioWorklet.addModule(workletUrl)
    if (signal.aborted) return

    const source = context.createMediaStreamSource(mic)
    const input = new AudioWorkletNode(context, 'studio-pcm-capture', {
      channelCount: 1, channelCountMode: 'explicit',
      processorOptions: { frameSize: pcmFrame, limit: pcmRate * seconds },
    })
    let interrupted = false
    let drain: ReturnType<typeof setTimeout> | undefined
    let watchdog: ReturnType<typeof setTimeout> | undefined
    const stop = () => {
      if (drain) return
      input.port.postMessage(null)
      drain = setTimeout(() => { interrupted = true; finish() }, 1000)
    }
    const lost = () => {
      if (interrupted || signal.aborted) return
      interrupted = true
      onLost?.()
      stop()
    }
    const checkDevice = async () => {
      const selected = track.getSettings().deviceId
      if (!selected || selected === 'default') return
      try {
        const devices = await navigator.mediaDevices.enumerateDevices()
        if (!devices.some((item) => item.kind === 'audioinput' && item.deviceId === selected)) lost()
      } catch { /* Track and packet watchdog still detect capture failures. */ }
    }
    let finish!: () => void
    const ended = new Promise<void>((resolve) => { finish = resolve })
    input.port.onmessage = ({ data }: MessageEvent<Float32Array | null>) => {
      if (!data) { finish(); return }
      onFrame(data)
      clearTimeout(watchdog)
      watchdog = setTimeout(lost, 2500)
    }

    try {
      signal.addEventListener('abort', stop, { once: true })
      track.addEventListener('ended', lost, { once: true })
      navigator.mediaDevices.addEventListener('devicechange', checkDevice)
      input.addEventListener('processorerror', lost, { once: true })
      source.connect(input).connect(context.destination)
      watchdog = setTimeout(lost, 2500)
      await Promise.race([context.resume(), ended])
      if (signal.aborted) stop()
      else if (track.readyState === 'ended') lost()
      await ended
      return { interrupted }
    } finally {
      clearTimeout(drain)
      clearTimeout(watchdog)
      signal.removeEventListener('abort', stop)
      track.removeEventListener('ended', lost)
      navigator.mediaDevices.removeEventListener('devicechange', checkDevice)
      input.port.close()
    }
  } finally {
    for (const track of mic.getTracks()) track.stop()
    if (context && context.state !== 'closed') await context.close()
  }
}
