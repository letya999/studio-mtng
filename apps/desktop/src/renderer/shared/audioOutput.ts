export const audioOutput = Symbol('audioOutput')

export async function playAudioTest(device: string, sample?: Float32Array, testOutput = false) {
  const context = new AudioContext()
  try {
    if (device) {
      const routed = context as AudioContext & { setSinkId?: (id: string) => Promise<void> }
      if (!routed.setSinkId) throw new Error('This runtime cannot select an audio output.')
      await routed.setSinkId(device)
    }
    const buffer = context.createBuffer(1, sample?.length || (testOutput ? 16000 : 3200), 16_000)
    const samples = buffer.getChannelData(0)
    if (sample) samples.set(sample)
    else {
      for (let i = 0; i < samples.length; i++) {
        const envelope = Math.min(1, i / 160, (samples.length - 1 - i) / 640)
        samples[i] = Math.sin(i * 2 * Math.PI * 880 / 16_000) * envelope * (testOutput ? 0.15 : 0.06)
      }
    }
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    await context.resume()
    await new Promise<void>((done) => { source.onended = () => done(); source.start() })
  } finally { await context.close() }
}
