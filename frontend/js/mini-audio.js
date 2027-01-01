'use strict'
;(() => {
  const littleEndian = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1
  function encode(frame) {
    const bytes = new Uint8Array(frame.buffer, frame.byteOffset, frame.byteLength)
    if (!littleEndian) {
      const view = new DataView(frame.buffer, frame.byteOffset, frame.byteLength)
      for (let i = 0; i < frame.length; i++) view.setFloat32(i * 4, frame[i], true)
    }
    if (bytes.toBase64) return bytes.toBase64()
    let binary = ''
    for (let i = 0; i < bytes.length; i += 4096)
      binary += String.fromCharCode(...bytes.subarray(i, i + 4096))
    return btoa(binary)
  }

  function decode(data) {
    if (Uint8Array.fromBase64) return Uint8Array.fromBase64(data)
    const raw = atob(data), bytes = new Uint8Array(raw.length)
    for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
    return bytes
  }

  window.MiniAudio = class MiniAudio {
    constructor({onChunk, onSpeech, onSpeaking, onError, onMeter, duck = true, bufferMs = 0}) {
      this.duck = duck
      this.lead = Math.min(120,Math.max(0,bufferMs)) / 1000
      this.onSpeech = onSpeech
      this.onChunk = onChunk
      this.onSpeaking = onSpeaking
      this.onError = onError
      this.onMeter = onMeter
      this.sources = new Set()
      this.next = this.epoch = 0
      this.muted = this.active = this.closed = false
    }

    async open() {
      if (this.closed || this.ctx) return false
      if (!navigator.mediaDevices?.getUserMedia || typeof AudioContext === 'undefined' ||
          typeof AudioWorkletNode === 'undefined') {
        return this.fail('此浏览器无法采集实时语音，请使用本机地址或 HTTPS 和支持 AudioWorklet 的浏览器。')
      }
      try {
        const ctx = this.ctx = new AudioContext()
        const resume = ctx.resume()
        const mic = navigator.mediaDevices.getUserMedia({
          audio:{channelCount:1, echoCancellation:true, noiseSuppression:true}, video:false
        }).then(stream => {
          if (this.closed) {
            for (const track of stream.getTracks()) track.stop()
            return
          }
          this.stream = stream
          for (const track of stream.getAudioTracks()) {
            track.enabled = false
            track.onended = () => this.fail('麦克风连接已断开。')
          }
        })
        await Promise.all([resume, mic, ctx.audioWorklet.addModule('mini-capture.js')])
        if (this.closed) return false
        const node = this.node = new AudioWorkletNode(ctx, 'mini-capture', {
          numberOfInputs:2, channelCount:1, channelCountMode:'explicit', outputChannelCount:[1]
        })
        node.onprocessorerror = () => this.fail('音频处理失败，请重新连接。')
        node.port.onmessage = ({data}) => {
          if (!this.active || this.closed) return
          if (data.type === 'meter') {
            if (data.epoch === this.epoch) this.onMeter?.(data)
            return
          }
          if (data.type === 'speech' || data.type === 'quiet') {
            if (!this.muted && data.epoch === this.epoch) this.onSpeech?.(data.type === 'speech')
            return
          }
          if (data.type === 'overflow') return this.fail('音频发送跟不上录音进度，已结束本次通话。')
          if (data.type !== 'frame') return
          node.port.postMessage({type:'ack'})
          if (this.muted || data.epoch !== this.epoch) data.frame.fill(0)
          this.onChunk(encode(data.frame))
        }
        this.input = ctx.createMediaStreamSource(this.stream)
        this.input.connect(node)
        node.connect(ctx.destination)
        return true
      } catch (e) {
        return this.fail(e.name === 'NotAllowedError' ? '请允许麦克风访问后重试。' : '无法启动实时音频，请检查麦克风和浏览器。')
      }
    }

    begin() {
      if (this.closed || !this.node || this.active) return false
      this.active = true
      this.capture('begin')
      return true
    }

    resume() {
      if (!this.closed && this.ctx && this.ctx.state !== 'running') {
        this.ctx.resume().catch(() => {})
      }
    }

    setDucking(enabled) {
      this.duck = !!enabled
      this.node?.port.postMessage({type:'duck',enabled:this.duck})
    }

    // Local system narration doesn't pass through the model playback input.
    narrating(active) {
      if (!this.active || this.closed || this.muted) return
      this.node.port.postMessage({type:'narration',active:!!active,epoch:this.epoch})
    }

    mute(muted) {
      this.muted = !!muted
      if (this.active) this.capture('mute')
    }

    capture(type) {
      for (const track of this.stream.getAudioTracks()) track.enabled = !this.muted
      this.node.port.postMessage({type, muted:this.muted, epoch:++this.epoch, duck:this.duck, meter:!!this.onMeter})
    }

    play(base64, sampleRate = 24000) {
      if (!this.active || this.closed) return false
      // Cap both bytes and scheduled nodes, including extremely short chunks.
      if (typeof base64 !== 'string' || !base64.length || base64.length > 2097152 ||
          !Number.isInteger(sampleRate) || sampleRate < 8000 || sampleRate > 96000)
        return this.fail('模型返回的音频格式无效。')
      try {
        const raw = decode(base64)
        if (!raw.length || raw.length % 4) throw Error()
        const count = raw.length / 4
        const ctx = this.ctx
        // Give a new burst a small lead, then schedule every piece directly
        // against its predecessor. Never accumulate a delay per chunk.
        const start = this.next > ctx.currentTime ? this.next : ctx.currentTime + this.lead
        if (start + count / sampleRate - ctx.currentTime > 8 || this.sources.size >= 128)
          return this.fail('待播放语音过长，已结束本次通话。')
        const view = new DataView(raw.buffer, raw.byteOffset, raw.byteLength)
        const buffer = ctx.createBuffer(1, count, sampleRate)
        const samples = buffer.getChannelData(0)
        for (let i = 0; i < count; i++) {
          const value = view.getFloat32(i * 4, true)
          if (!Number.isFinite(value)) throw Error()
          samples[i] = Math.max(-1, Math.min(1, value))
        }
        const source = ctx.createBufferSource()
        source.buffer = buffer
        source.connect(this.node, 0, 1)
        source.onended = () => {
          source.disconnect()
          if (this.sources.delete(source) && !this.sources.size) this.onSpeaking(false)
        }
        this.sources.add(source)
        source.start(start)
        this.next = start + count / sampleRate
        if (this.sources.size === 1) this.onSpeaking(true)
        return true
      } catch { return this.fail('模型返回的音频无法播放。') }
    }

    interrupt() {
      const speaking = this.sources.size > 0
      for (const source of this.sources) {
        source.onended = null
        source.stop()
        source.disconnect()
      }
      this.sources.clear()
      this.next = 0
      if (speaking) this.onSpeaking(false)
    }

    fail(message) {
      if (!this.closed) {
        this.close()
        this.onError(message)
      }
      return false
    }

    close() {
      if (this.closed) return
      this.closed = true
      this.active = false
      for (const track of this.stream?.getTracks() || []) {
        track.onended = null
        track.stop()
      }
      this.input?.disconnect()
      this.node?.port.close()
      this.node?.disconnect()
      this.interrupt()
      this.ctx?.close().catch(() => {})
    }
  }
})()
