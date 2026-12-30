// Installed only by the reviewer recorder after screencast.start(). Both
// timestamps use the same browser clock, including user and service wait time.
async check => {
  const videoStart = performance.now()
  const mimeType = 'audio/webm;codecs=opus'
  if (!window.MediaRecorder?.isTypeSupported(mimeType)) return false
  const title = $('voiceHeading')
  let recording
  function mix(ctx, input, playback) {
    // One-way tap. The microphone never goes to speakers and playback never
    // goes to the model. Mute and local attenuation happen before this mix.
    const destination = ctx.createMediaStreamDestination()
    const gain = ctx.createGain()
    gain.gain.value = .5
    gain.connect(destination)
    input.connect(gain)
    playback.connect(gain)
    const recorder = new MediaRecorder(destination.stream, {mimeType, audioBitsPerSecond:96000})
    const chunks = []
    const offset = performance.now() - videoStart
    const finished = new Promise(resolve => {
      recorder.ondataavailable = e => { if (e.data.size) chunks.push(e.data) }
      recorder.onerror = () => resolve(null)
      recorder.onstop = () => {
        gain.disconnect()
        destination.stream.getTracks().forEach(t => t.stop())
        const blob = new Blob(chunks, {type:mimeType})
        resolve(blob.size ? {offset, blob} : null)
      }
    })
    recorder.start(1000)
    recording = finished
    return () => { if (recorder.state !== 'inactive') recorder.stop() }
  }
  // Keep the take in memory until the caller has checked the approved edit
  // and the new PDF. Closing the page discards an unsuccessful take.
  window.reviewerAudio = async () => {
    const result = await Promise.race([recording, new Promise(r => setTimeout(r, 5000))])
    if (!result) return null
    const reader = new FileReader()
    return new Promise(resolve => {
      reader.onerror = () => resolve(null)
      reader.onload = () => resolve({offset:result.offset, data:reader.result.split(',')[1]})
      reader.readAsDataURL(result.blob)
    })
  }
  if (check) {
    const ctx = new AudioContext()
    try {
      await ctx.resume()
      const a = ctx.createOscillator(), b = ctx.createOscillator()
      a.frequency.value = 440
      b.frequency.value = 880
      await new Promise(r => setTimeout(r, 250))
      const stop = mix(ctx, a, b)
      const t = ctx.currentTime
      a.start(t + .05)
      a.stop(t + .35)
      b.start(t + .45)
      b.stop(t + .75)
      await new Promise(r => setTimeout(r, 900))
      stop()
    } finally { await ctx.close() }
    return true
  }

  title.textContent = '开始对话后录制双方声音'
  $('voiceStart').addEventListener('click', event => {
    if (!event.isTrusted) return
    const begin = MiniAudio.prototype.begin
    MiniAudio.prototype.begin = function () {
      MiniAudio.prototype.begin = begin
      const active = begin.call(this)
      if (!active) return active
      try {
        const stop = mix(this.ctx, this.input, this.node)
        title.textContent = '正在录制双方声音'
        const close = this.close
        this.close = function () {
          this.close = close
          try { stop() } catch { recording = null }
          title.textContent = '录音已停止'
          return close.call(this)
        }
      } catch { title.textContent = '录音失败，请结束通话' }
      return active
    }
  }, {once:true, capture:true})
  return true
}
