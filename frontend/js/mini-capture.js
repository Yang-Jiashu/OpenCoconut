'use strict'

// This node has a silent output so the microphone never feeds the speakers.
class MiniCapture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Float32Array(16000)
    this.offset = this.sum = this.phase = this.epoch = 0
    this.active = this.muted = this.pending = false
    this.port.onmessage = ({data}) => {
      if (data.type === 'ack') this.pending = false
      if (data.type === 'begin' || data.type === 'mute') {
        this.active = this.active || data.type === 'begin'
        this.muted = data.muted
        this.epoch = data.epoch
        // Discard any partial speech when the mute state changes. Keep
        // sample timing to maintain the server's one-frame-per-second clock.
        this.frame.fill(0)
        this.sum = 0
      }
    }
  }

  process(inputs, outputs) {
    if (!this.active) return true
    const input = inputs[0]?.[0]
    const count = outputs[0][0].length
    for (let i = 0; i < count; i++) {
      const value = this.muted || !input ? 0 : input[i]
      // Each input sample spans 16,000 ticks, and each output sample spans
      // sampleRate ticks. Area averaging handles 44.1 kHz and 48 kHz without
      // resetting fractional positions at a render quantum boundary.
      let ticks = 16000
      while (ticks) {
        const part = Math.min(ticks, sampleRate - this.phase)
        this.sum += value * part
        ticks -= part
        this.phase += part
        if (this.phase < sampleRate) continue
        this.frame[this.offset++] = this.sum / sampleRate
        this.phase = this.sum = 0
        if (this.offset < this.frame.length) continue
        if (this.pending) {
          this.port.postMessage({type:'overflow'})
          return false
        }
        this.pending = true
        const frame = this.frame
        this.port.postMessage({type:'frame', frame, epoch:this.epoch}, [frame.buffer])
        this.frame = new Float32Array(16000)
        this.offset = 0
      }
    }
    return true
  }
}
registerProcessor('mini-capture', MiniCapture)
