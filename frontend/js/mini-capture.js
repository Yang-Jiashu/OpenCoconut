'use strict'

// Input 0 is capture only. Only input 1 (the assistant) can reach the output.
// Keep ducking on the audio thread, independent of PDF rendering and unit ACKs.
class MiniCapture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Float32Array(16000)
    this.offset = this.sum = this.phase = this.epoch = 0
    this.active = this.muted = this.pending = false
    this.gain = 1
    this.attack = 1 / (.005 * sampleRate)
    this.release = 1 / (.080 * sampleRate)
    this.noise = .00001
    this.resetDetector()
    this.port.onmessage = ({data}) => {
      if (data.type === 'ack') this.pending = false
      if (data.type === 'begin' || data.type === 'mute') {
        this.active = this.active || data.type === 'begin'
        this.muted = data.muted
        this.duck = data.duck !== false
        this.resetDetector()
        this.epoch = data.epoch
        // Discard any partial speech when the mute state changes. Keep
        // sample timing to maintain the server's one-frame-per-second clock.
        this.frame.fill(0)
        this.sum = 0
      }
    }
  }

  resetDetector() {
    this.energy = this.dc = this.loud = this.hold = 0
    this.remaining = 160
  }

  // 10 ms of 16 kHz audio. Ignore DC, isolated clicks and low-level noise.
  // One onset per burst. This is motion on the mic, not a transcript.
  detect(sample) {
    this.dc += sample
    this.energy += sample * sample
    if (--this.remaining) return
    const power = this.energy / 160 - (this.dc / 160) ** 2
    this.energy = this.dc = 0
    this.remaining = 160
    const loud = power > Math.max(.00016, this.noise * 8)
    if (!loud) this.noise += (power - this.noise) * (power < this.noise ? .15 : .02)
    this.loud = loud ? Math.min(4, this.loud + 1) : 0
    if (this.loud === 4) {
      if (!this.hold) this.port.postMessage({type:'speech', epoch:this.epoch})
      this.hold = 20
    } else if (this.hold && --this.hold === 0) {
      this.port.postMessage({type:'quiet', epoch:this.epoch})
    }
  }

  process(inputs, outputs) {
    if (!this.active) return true
    const input = inputs[0]?.[0]
    const playback = inputs[1]?.[0], out = outputs[0][0]
    const count = out.length
    for (let i = 0; i < count; i++) {
      if (this.duck && this.hold) this.gain = Math.max(.1, this.gain - this.attack)
      else if (this.gain < 1) this.gain = Math.min(1, this.gain + this.release)
      if (playback) out[i] = playback[i] * this.gain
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
        const sample = this.sum / sampleRate
        if (!this.muted) this.detect(sample)
        this.frame[this.offset++] = sample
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
