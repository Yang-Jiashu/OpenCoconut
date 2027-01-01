'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
const script = fs.readFileSync(path.join(__dirname,'../../frontend/js/mini-capture.js'),'utf8')

// The actual audio processor receives 128-sample render quanta and a
// separate assistant channel. No microphone, socket or audio device.
function capture(rate, settings = {}) {
  let Capture, elapsed = 0
  const bursts = [], meters = [], frames = []
  class AudioWorkletProcessor {
    constructor() {
      this.port = {postMessage:data => {
        switch (data.type) {
          case 'frame':
            frames.push(data.frame)
            this.port.onmessage({data:{type:'ack'}})
            break
          case 'speech': case 'quiet': bursts.push(data.type); break
          case 'meter': meters.push(data); break
          default: assert.fail('unexpected worklet event '+data.type)
        }
      }}
    }
  }
  vm.runInNewContext(script,{AudioWorkletProcessor,sampleRate:rate,registerProcessor:(_,impl) => { Capture=impl }})
  const processor = new Capture()
  const send = data => processor.port.onmessage({data})
  send({type:'begin',muted:false,epoch:1,...settings})
  function play(seconds, mic, voice = .5) {
    const output = new Float32Array(Math.round(rate*seconds))
    for (let i=0;i<output.length;i+=128) {
      const out = output.subarray(i,i+128)
      const input = Float32Array.from(out, (_,j) => mic((elapsed+j)/rate))
      const speaker = new Float32Array(out.length).fill(voice)
      assert.equal(processor.process([[input],[speaker]],[[out]]),true)
      elapsed += out.length
    }
    return output
  }
  return {play,send,bursts,meters,frames}
}

function randomSignal() {
  let seed = 0x789
  return () => (seed = (Math.imul(seed,1664525)+1013904223) >>> 0) / 2147483648 - 1
}
const tone = t => .1 * Math.sin(2*Math.PI*220*t)
const speech = t => tone(t) * (1.5 + .6*Math.sin(2*Math.PI*4*t))

for (const rate of [44100,48000]) {
  test('local narration ignores short echo but accepts sustained barge-in at '+rate+' Hz', () => {
    const {play,send,bursts,frames} = capture(rate)
    send({type:'narration',active:true,epoch:1})
    play(.15,()=>0)
    play(.14,tone)
    play(.25,()=>0)
    assert.deepEqual(bursts,[])
    play(.10,speech)
    play(.01,()=>0)
    play(.09,speech)
    assert.deepEqual(bursts,[])
    play(.02,speech)
    assert.deepEqual(bursts,['speech'])
    send({type:'narration',active:false,epoch:1})
    play(.04,speech)
    play(.20,()=>0)
    assert.deepEqual(bursts,['speech','quiet'])
    assert.equal(frames.length,1)
    assert.ok(frames[0].subarray(2400,4600).some(v=>v !== 0))
  })

  test('clicks, hiss and speech at '+rate+' Hz preserve ducking latency and PCM cadence', () => {
    const {play,bursts,meters,frames} = capture(rate)
    const noise = randomSignal()
    const playback = play(2,t => t < .02 ? tone(t) : .06*noise())
    assert.ok(playback.every(n => n === .5))
    assert.deepEqual(bursts,[])
    assert.equal(meters.length,0)
    assert.equal(frames.length,2)
    for (const frame of frames) {
      assert.equal(frame.length,16000)
      assert.ok(frame.some(v => v !== 0), 'VAD must not gate the audio stream')
    }
    const answer = play(.2,tone)
    const delay = answer.findIndex(v => v <= .0501) * 1000 / rate
    assert.ok(delay >= 40 && delay < 55, String(delay))
    assert.deepEqual(bursts,['speech'])
    assert.equal(play(.4,()=>0).at(-1),.5)
    assert.deepEqual(bursts,['speech','quiet'])
  })
}

test('steady fan cannot hold down playback and the next utterance gets a fresh onset', () => {
  const {play,bursts,meters} = capture(48000,{meter:true})
  const noise = randomSignal()
  const fan = t => .026*Math.sin(2*Math.PI*120*t) + .006*noise()
  assert.ok(play(2,fan).slice(48000).every(v => v === .5))
  assert.ok(!bursts.length || bursts.at(-1) === 'quiet')
  assert.ok(meters.at(-1).noise > -40)
  bursts.length = 0
  const reply = play(2,t => speech(t)+fan(t))
  assert.ok(reply.slice(4800).every(v => v <= .0501))
  assert.deepEqual(bursts,['speech'])
  assert.equal(play(.5,fan).at(-1),.5)
  assert.deepEqual(bursts,['speech','quiet'])
})

test('100 ms meters report actual output, exclude raw samples and reset across mute epochs', () => {
  const {play,send,meters,frames} = capture(44100,{meter:true})
  play(.25,tone)
  assert.equal(meters.length,2)
  const m = meters[1]
  assert.deepEqual(Object.keys(m).sort(),['db','ducked','epoch','noise','outputDb','type'])
  assert.equal(m.epoch,1)
  assert.equal(m.ducked,true)
  assert.ok(Math.abs(m.db - (-23.01)) < .01)
  assert.ok(Math.abs(m.outputDb - (-26.02)) < .01)
  send({type:'mute',muted:true,epoch:2,meter:true})
  play(.75,tone)
  assert.equal(meters.length,9)
  assert.ok(frames[0].every(v => v === 0))
  for (const m of meters.slice(2)) {
    assert.equal(m.epoch,2)
    assert.equal(m.db,-100)
    assert.equal(m.noise,-100)
    assert.equal(m.ducked,false)
  }
  assert.ok(Math.abs(meters.at(-1).outputDb - (-6.02)) < .01)
  send({type:'mute',muted:false,epoch:3,meter:true})
  play(.2,()=>0,0)
  assert.equal(meters.at(-1).outputDb,-100)
  assert.equal(meters.at(-1).db,-100)
  for (const m of meters) for (const v of [m.db,m.noise,m.outputDb])
    assert.ok(Number.isFinite(v) && v >= -100 && v <= 0)
  send({type:'mute',muted:true,epoch:4})
  play(.4,tone)
  assert.equal(meters.length,11)
})
