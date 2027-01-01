'use strict'

const meterSamples = Math.round(sampleRate / 10)
const dbfs = power => power > 1e-10 ? Math.min(0, 10 * Math.log10(power)) : -100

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
      if (data.type === 'duck') this.duck = !!data.enabled
      if (data.type === 'narration' && data.epoch === this.epoch && data.active !== this.narrating) {
        this.narrating = data.active
        this.tail = this.narrating ? 0 : 25
        if (this.narrating && !this.hold) this.loud = 0
      }
      if (data.type === 'begin' || data.type === 'mute') {
        this.active = this.active || data.type === 'begin'
        this.muted = data.muted
        this.duck = data.duck !== false
        this.meter = data.meter === true
        this.micPower = this.outputPower = this.meterCount = 0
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
    this.narrating = false
    this.tail = 0
    this.energy = this.dc = this.loud = this.hold = 0
    this.previous = this.change = this.steady = 0
    this.remaining = 160
  }

  // 10 ms of 16 kHz audio. Ignore DC, isolated clicks and low-level noise.
  // One onset per burst. This is motion on the mic, not a transcript.
  detect(sample) {
    this.dc += sample
    this.energy += sample * sample
    const delta = sample - this.previous
    this.change += delta * delta
    this.previous = sample
    if (--this.remaining) return
    const power = Math.max(0, this.energy / 160 - (this.dc / 160) ** 2)
    // Adjacent samples of broadband hiss are weakly correlated. Require
    // some coherence as well as the existing energy and duration gates.
    const coherent = this.change / 160 < 1.5 * power
    this.energy = this.dc = this.change = 0
    this.remaining = 160
    // A fan that starts above the threshold used to hold ducking forever:
    // its energy was never eligible for the noise estimate. Learn only
    // stationary levels (within ~4 dB for half a second) during a burst.
    if (!this.steady || power > this.low * 2.5 || power * 2.5 < this.high) {
      this.low = this.high = power
      this.steady = 1
    } else {
      this.low = Math.min(this.low, power)
      this.high = Math.max(this.high, power)
      if (++this.steady === 50) {
        this.noise = Math.max(this.noise, this.low)
        this.steady = 0
      }
    }
    const above = power > Math.max(.00016, this.noise * 8)
    if (!above) this.noise += (power - this.noise) * (power < this.noise ? .15 : .02)
    const loud = above && coherent
    // Brief speaker bleed from local narration must not open a new turn.
    // Require 180 ms of voiced frames, allowing short consonant gaps. After
    // a real onset keep the usual hold rules. PCM delivery is unaffected.
    const protectedOnset = !this.hold && (this.narrating || this.tail > 0)
    const threshold = protectedOnset ? 18 : 4
    this.loud = loud ? Math.min(threshold, this.loud + 1)
      : protectedOnset ? Math.max(0,this.loud - 2) : 0
    if (this.loud === threshold) {
      if (!this.hold) this.port.postMessage({type:'speech', epoch:this.epoch})
      this.hold = 20
    } else if (this.hold && --this.hold === 0) {
      this.port.postMessage({type:'quiet', epoch:this.epoch})
    }
    // Keep the guard through 250 ms of room echo, then restart the normal
    // detector without promoting an incomplete echo to a 40 ms onset.
    if (this.tail && --this.tail === 0 && !this.hold) this.loud = 0
  }

  process(inputs, outputs) {
    if (!this.active) return true
    const input = inputs[0]?.[0]
    const playback = inputs[1]?.[0], out = outputs[0][0]
    const count = out.length
    for (let i = 0; i < count; i++) {
      if (this.duck && this.hold) this.gain = Math.max(.1, this.gain - this.attack)
      else if (this.gain < 1) this.gain = Math.min(1, this.gain + this.release)
      out[i] = playback ? playback[i] * this.gain : 0
      const value = this.muted || !input ? 0 : input[i]
      if (this.meter) {
        this.micPower += value * value
        this.outputPower += out[i] * out[i]
        if (++this.meterCount === meterSamples) {
          this.port.postMessage({type:'meter',epoch:this.epoch,db:dbfs(this.micPower / meterSamples),
            noise:this.muted ? -100 : dbfs(this.noise),ducked:this.gain < 1,
            outputDb:dbfs(this.outputPower / meterSamples)})
          this.micPower = this.outputPower = this.meterCount = 0
        }
      }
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
