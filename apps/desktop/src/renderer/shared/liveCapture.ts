import type { LiveTrack } from '../../shared/contracts'
import workletUrl from './pcm.worklet.js?url&no-inline'
import { pcmRate } from './streamPcm'

export async function liveCapture(pcm: AudioContext, microphone: MediaStream, display: MediaStream | undefined,
  active: () => boolean, recording: () => boolean, generation: () => number, elapsed: () => number,
  send: (track: LiveTrack, frame: Float32Array, offset: number) => void) {
  await pcm.audioWorklet.addModule(workletUrl)
  if (!active()) return
  const listen = (track: LiveTrack, source: MediaStream) => {
    const input = new AudioWorkletNode(pcm, 'studio-pcm-capture', {
      channelCount: 1, channelCountMode: 'explicit',
      processorOptions: { frameSize: 6400, limit: Number.POSITIVE_INFINITY },
    })
    let seenGeneration = -1
    let offset = 0
    input.port.onmessage = ({ data }: MessageEvent<Float32Array>) => {
      if (!active() || !recording()) return
      if (generation() !== seenGeneration) {
        seenGeneration = generation()
        offset = Math.max(0, (elapsed()) / 1000 - data.length / pcmRate)
      }
      send(track, data, offset)
      offset += data.length / pcmRate
    }
    pcm.createMediaStreamSource(source).connect(input).connect(pcm.destination)
  }
  listen('microphone', microphone)
  if (display?.getAudioTracks().length) listen('call', display)
  await pcm.resume()
}
