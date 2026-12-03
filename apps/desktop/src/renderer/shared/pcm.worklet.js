class PcmCapture extends AudioWorkletProcessor {
  constructor({ processorOptions: { frameSize, limit } }) {
    super()
    this.frameSize = frameSize
    this.remaining = limit
    this.frame = new Float32Array(frameSize)
    this.used = 0
    this.port.onmessage = () => this.finish()
  }

  sendFrame() {
    const frame = this.used === this.frameSize ? this.frame : this.frame.slice(0, this.used)
    this.port.postMessage(frame, [frame.buffer])
    this.used = 0
  }

  finish() {
    if (!this.frame) return
    if (this.used) this.sendFrame()
    this.frame = null
    this.port.postMessage(null)
  }

  process(inputs) {
    if (!this.frame) return false
    const channel = inputs[0]?.[0]
    if (!channel?.length) return true
    for (const sample of channel) {
      this.frame[this.used++] = sample
      if (this.used === this.frameSize) {
        this.sendFrame()
        this.frame = new Float32Array(this.frameSize)
      }
      if (--this.remaining === 0) {
        this.finish()
        return false
      }
    }
    return true
  }
}

registerProcessor('studio-pcm-capture', PcmCapture)
