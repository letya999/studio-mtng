const preRoll = 20
const tail = 20

export class PhraseBuffer {
  private preceding: Float32Array[] = []
  private phrase: Float32Array[] = []
  private quiet = 0

  push(frame: Float32Array): Float32Array | undefined {
    let power = 0
    for (const sample of frame) power += sample * sample
    const audible = power >= frame.length * 0.0001
    if (!this.phrase.length && !audible) {
      this.preceding.push(frame)
      if (this.preceding.length > preRoll) this.preceding.shift()
      return
    }
    if (this.preceding.length) {
      this.phrase = this.preceding
      this.preceding = []
    }
    this.phrase.push(frame)
    this.quiet = audible ? 0 : this.quiet + 1
    if (this.quiet === tail) return this.finish()
  }

  finish(): Float32Array | undefined {
    this.preceding = []
    if (!this.phrase.length) return
    const samples = new Float32Array(this.phrase.reduce((total, frame) => total + frame.length, 0))
    let offset = 0
    for (const frame of this.phrase) {
      samples.set(frame, offset)
      offset += frame.length
    }
    this.phrase = []
    this.quiet = 0
    return samples
  }
}
