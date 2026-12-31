'use strict'
// Tap the same, already permitted microphone stream. No second input device,
// audio playback, permanent recording or automatic download of ASR weights.
if (typeof AudioWorkletProcessor !== 'undefined') {
  registerProcessor('voice-pcm',class extends AudioWorkletProcessor {
    constructor() {
      super()
      this.data = new Int16Array(800)
      this.at = this.phase = this.sum = 0
    }
    process(inputs) {
      const input = inputs[0]?.[0]
      if (!input) return true
      for (const value of input) {
        let ticks = 16000
        while (ticks) {
          const take = Math.min(ticks,sampleRate-this.phase)
          this.sum += take*value
          ticks -= take
          this.phase += take
          if (this.phase < sampleRate) continue
          this.data[this.at++] = Math.max(-32768,Math.min(32767,Math.round(32768*this.sum/sampleRate)))
          this.sum = this.phase = 0
          if (this.at === this.data.length) {
            this.port.postMessage(this.data,[this.data.buffer])
            this.data = new Int16Array(800)
            this.at = 0
          }
        }
      }
      return true
    }
  })
} else {
  window.VoiceASR = {
    create(fail) {
      let ctx,node,input,closed = false,muted = false,recording = false,overflow = false
      let frames = [], lastEnergy = 0
      function clear() {
        frames = []
        recording = overflow = false
        lastEnergy = 0
      }
      async function attach(stream) {
        if (closed || !stream || ctx) return
        try {
          ctx = new AudioContext()
          await Promise.all([ctx.resume(),ctx.audioWorklet.addModule('voice-asr.js')])
          if (closed) return
          input = ctx.createMediaStreamSource(stream)
          node = new AudioWorkletNode(ctx,'voice-pcm',{channelCount:1,channelCountMode:'explicit'})
          node.port.onmessage = ({data}) => {
            if (closed || muted || overflow) return
            if (recording) {
              let sum = 0
              for (const value of data) sum += value*value
              if (sum / data.length > 160*160) lastEnergy = performance.now()
            }
            frames.push(data)
            // A short pre-roll also covers VAD delay on the WebRTC path.
            if (!recording && frames.length > 14) frames.shift()
            if (frames.length > 500) { frames = []; overflow = true }
          }
          node.onprocessorerror = fail
          input.connect(node)
          node.connect(ctx.destination)
        } catch { if (!closed) fail() }
      }
      function finish() {
        const clip = frames
        clear()
        if (!clip.length) return ''
        const bytes = new Uint8Array(clip.length*1600)
        clip.forEach((part,i) => bytes.set(new Uint8Array(part.buffer),i*1600))
        let binary = ''
        for (let i=0; i<bytes.length; i+=8192)
          binary += String.fromCharCode(...bytes.subarray(i,i+8192))
        return btoa(binary)
      }
      return {
        attach,clear,finish,
        begin() { recording = true },
        recent() { return lastEnergy > 0 && performance.now()-lastEnergy < 260 },
        mute(value) { muted = value; clear() },
        close() {
          closed = true
          clear()
          input?.disconnect()
          node?.disconnect()
          ctx?.close().catch(() => {})
        }
      }
    }
  }
}
