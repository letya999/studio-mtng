// A microphone test must preserve pauses and low levels instead of gating speech.
export class PhraseBuffer {
  private frames: Float32Array[] = []
  private peak = 0

  push(frame: Float32Array) {
    this.frames.push(frame)
    let level = 0
    for (const sample of frame) level = Math.max(level, Math.abs(sample))
    this.peak = Math.max(this.peak, level)
    return level
  }

  get quiet() { return this.peak > 0 && this.peak < 0.05 }

  finish() {
    if (!this.frames.length || !this.peak) return
    const samples = new Float32Array(this.frames.reduce((size, frame) => size + frame.length, 0))
    let offset = 0
    for (const frame of this.frames) {
      samples.set(frame, offset)
      offset += frame.length
    }
    // Boost only the test copy. Keep the meter and meeting capture at the original level.
    if (this.quiet) {
      const gain = Math.min(20, 0.1 / this.peak)
      for (let i = 0; i < samples.length; i++) samples[i] *= gain
    }
    return samples
  }
}
