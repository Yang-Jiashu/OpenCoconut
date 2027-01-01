'use strict'
const {test} = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const vm = require('node:vm')
const path = require('node:path')
const script = name => fs.readFileSync(path.join(__dirname, '../../frontend/js/' + name + '.js'), 'utf8')

function setup(sampleRate = 48000, permission, missingWorklet = false, options = {}) {
  const spoken = [], chunks = [], errors = [], buffers = []
  const track = {enabled:true, stop() { this.stopped = true }}
  const stream = {getAudioTracks:() => [track], getTracks:() => [track]}
  const mediaDevices = {getUserMedia(opts) {
    assert.equal(opts.video,false)
    return permission ? permission(stream) : Promise.resolve(stream)
  }}
  let Capture, ctx, processor, node
  class AudioWorkletProcessor {
    constructor() { this.port = {postMessage:data => node.port.onmessage({data})} }
  }
  vm.runInNewContext(script('mini-capture'), {
    AudioWorkletProcessor, sampleRate, registerProcessor(name, impl) {
      assert.equal(name,'mini-capture')
      Capture = impl
    }
  })
  class AudioWorkletNode {
    constructor() {
      node = this
      processor = new Capture()
      this.port = {postMessage:data => processor.port.onmessage({data}), close:() => { this.closed = true }}
    }
    connect() {}
    disconnect() {}
  }
  class AudioContext {
    constructor() {
      ctx = this
      this.currentTime = 3
      this.audioWorklet = {async addModule(url) {
        assert.equal(url, 'mini-capture.js')
        if (missingWorklet) throw Error()
      }}
    }
    async resume() {}
    createMediaStreamSource() { return {connect(){},disconnect(){}} }
    createBuffer(channels,n,rate) {
      const samples = new Float32Array(n)
      return {rate,samples,getChannelData:() => samples}
    }
    createBufferSource() {
      const source = {connect(){},disconnect(){},start(t){this.startTime = t},stop(){this.stopped = true}}
      buffers.push(source)
      return source
    }
    async close() { this.closed = true }
  }
  const window = {}
  vm.runInNewContext(script('mini-audio'), {window, navigator:{mediaDevices}, AudioContext, AudioWorkletNode, atob, btoa})
  const client = new window.MiniAudio({
    ...options,
    onChunk:data => chunks.push(Buffer.from(data,'base64')),
    onError:msg => errors.push(msg),
    onSpeaking:state => spoken.push(state)
  })
  function feed(size, value) {
    while (size > 0) {
      const length = Math.min(128,size)
      const input = value === undefined ? [] : [typeof value === 'function' ?
        Float32Array.from({length}, (_, i) => value(i)) : new Float32Array(length).fill(value)]
      processor.process([input],[[new Float32Array(length)]])
      size -= length
    }
  }
  return {client, feed, spoken, chunks, errors, buffers, track, context:() => ctx, node:() => node}
}

test('a small playback lead absorbs jitter without accumulating or delaying interrupt', async () => {
  const {client,context,buffers} = setup(48000,undefined,false,{bufferMs:70})
  await client.open()
  client.begin()
  const pcm = Buffer.alloc(2400 * 4).toString('base64')
  client.play(pcm)
  assert.equal(buffers[0].startTime,3.07)
  context().currentTime = 3.14
  client.play(pcm)
  assert.ok(Math.abs(buffers[1].startTime - 3.17) < .00001)
  client.interrupt()
  assert.ok(buffers.every(b => b.stopped))
  client.close()
})

test('meter epochs and live duck toggles never alter the current capture frame', async () => {
  const levels = []
  const {client,feed,node,chunks} = setup(16000,undefined,false,{onMeter:m => levels.push(m)})
  await client.open()
  client.begin()
  feed(8000,.25)
  client.setDucking(false)
  feed(8000,.3)
  assert.equal(chunks.length,1)
  assert.equal(chunks[0].readFloatLE(0),.25)
  assert.equal(levels.length,10)
  const prev = levels[0]
  client.mute(true)
  node().port.onmessage({data:prev})
  assert.equal(levels.length,10)
  client.close()
})

test('local narration protects its tail, then normal 40 ms detection resumes', async () => {
  const events = []
  const {client,feed,node} = setup(16000,undefined,false,{onSpeech:value=>events.push(value)})
  const tone = i => .15 * Math.sin(i * .2)
  await client.open()
  client.begin()
  client.narrating(true)
  feed(2240,tone)
  client.narrating(false)
  feed(1600,0)
  feed(2240,tone)
  feed(160,0)
  assert.deepEqual(events,[])
  feed(640,tone)
  assert.deepEqual(events,[true])
  const epoch = client.epoch
  client.narrating(true)
  client.mute(true)
  client.mute(false)
  node().port.postMessage({type:'narration',active:true,epoch})
  feed(640,tone)
  assert.deepEqual(events,[true,true])
  client.close()
  client.narrating(false)
})

test('mic onsets require sustained audio, ignore clicks and stale muted packets even with ducking off', async () => {
  const {client, feed, node} = setup(16000)
  const events = []
  client.onSpeech = active => events.push(active)
  client.duck = false
  await client.open()
  client.begin()
  const tone = i => .15 * Math.sin(i * .2)
  feed(160,tone)
  feed(3200,0)
  feed(639,tone)
  assert.deepEqual(events,[])
  feed(1,tone)
  feed(2400,tone)
  assert.deepEqual(events,[true])
  feed(4000,0)
  feed(1000,tone)
  assert.deepEqual(events,[true,false,true])
  const epoch = client.epoch
  client.mute(true)
  feed(1000,tone)
  client.mute(false)
  node().port.onmessage({data:{type:'speech',epoch}})
  assert.deepEqual(events,[true,false,true])
  client.close()
})

for (const rate of [44100,48000,16000]) {
  test('mono float32 little endian pacing at ' + rate + ' Hz, silent before begin and while muted', async () => {
    const {client,feed,chunks,errors,track,node,context} = setup(rate)
    assert.equal(await client.open(),true)
    assert.equal(track.enabled,false)
    feed(rate,.25)
    assert.equal(chunks.length,0)
    assert.equal(client.begin(),true)
    assert.equal(track.enabled,true)
    feed(rate-1,.25)
    assert.equal(chunks.length,0)
    feed(1,.25)
    assert.equal(chunks[0].length,64000)
    assert.equal(chunks[0].readFloatLE(0),.25)
    assert.equal(chunks[0].readFloatLE(63996),.25)
    feed(rate/2,.5)
    client.mute(true)
    assert.equal(track.enabled,false)
    feed(rate/2,.5)
    assert.deepEqual(chunks[1], Buffer.alloc(64000))
    client.mute(false)
    feed(rate)
    assert.deepEqual(chunks[2], Buffer.alloc(64000))
    feed(rate,-.5)
    assert.equal(chunks[3].readFloatLE(0),-.5)
    assert.deepEqual(errors,[])
    client.close()
    assert.ok(track.stopped && node().closed && context().closed)
    feed(rate,.5)
    assert.equal(chunks.length,4)
  })
}

test('queues variable rate speech, reports speaking transitions and interrupts without losing capture', async () => {
  const {client,buffers,spoken,track,errors} = setup()
  await client.open()
  client.begin()
  const pcm = Buffer.alloc(2400 * 4)
  pcm.writeFloatLE(-.75,0)
  assert.ok(client.play(pcm.toString('base64')))
  assert.ok(client.play(pcm.toString('base64'),16000))
  assert.equal(buffers[0].buffer.samples[0],-.75)
  assert.equal(buffers[0].buffer.rate,24000)
  assert.equal(buffers[1].buffer.rate,16000)
  assert.equal(buffers[1].startTime,3.1)
  buffers[0].onended()
  assert.deepEqual(spoken,[true])
  client.interrupt()
  assert.ok(buffers[1].stopped && track.enabled)
  assert.deepEqual(spoken,[true,false])
  client.play(pcm.toString('base64'))
  assert.equal(buffers[2].startTime,3)
  buffers[2].onended()
  assert.deepEqual(spoken,[true,false,true,false])
  assert.deepEqual(errors,[])
  client.close()
})

test('invalid output or worklet backlog ends the session once and releases the mic', async () => {
  for (const action of [
    ({client}) => client.play('AAA='),
    ({client}) => client.play('AAAAAA==',0),
    ({client}) => client.play(Buffer.alloc(9*24000*4).toString('base64')),
    ({node}) => node().port.onmessage({data:{type:'overflow'}})
  ]) {
    const env = setup()
    await env.client.open()
    env.client.begin()
    action(env)
    env.client.close()
    assert.ok(env.track.stopped)
    assert.equal(env.errors.length,1)
  }
})

test('releases late microphone permission after stop or module load failure', async () => {
  for (const failed of [false,true]) {
    let permit
    const {client,track,errors,context} = setup(48000, stream => new Promise(resolve => {
      permit = () => resolve(stream)
    }), failed)
    const result = client.open()
    if (failed) await result
    else client.close()
    permit()
    assert.equal(await result,false)
    assert.ok(track.stopped && context().closed)
    assert.equal(errors.length,Number(failed))
  }
})
