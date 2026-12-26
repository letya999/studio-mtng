import type { CaptureMode } from '../../shared/contracts'

export async function openCapture(mode: CaptureMode, loopback: boolean, input = '') {
  const streams: MediaStream[] = []
  let context: AudioContext | undefined
  async function close() {
    for (const stream of streams) for (const track of stream.getTracks()) track.stop()
    if (context && context.state !== 'closed') await context.close()
  }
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
    const recorder = new MediaRecorder(new MediaStream([...video, ...audio]), {
      mimeType: video.length ? 'video/webm;codecs=vp8,opus' : 'audio/webm;codecs=opus',
      ...(video.length ? { videoBitsPerSecond: 2_500_000 } : {}),
    })
    return { recorder, display, microphone, close }
  } catch (error) {
    await close()
    throw error
  }
}
