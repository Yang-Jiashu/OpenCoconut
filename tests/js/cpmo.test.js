'use strict'
const test = require('node:test')
const assert = require('node:assert/strict')
const {readFileSync} = require('node:fs')
const {join} = require('node:path')
const vm = require('node:vm')
const CPMoCore = require('../../third_party/cpmo/duplex')
const source = readFileSync(join(__dirname, '../../frontend/js/minicpm.js'), 'utf8')
const unit = btoa('a'.repeat(64000))
const next = () => new Promise(resolve => setImmediate(resolve))

function setup(t, overrides = {}, clock = Date) {
  const sent = [], played = [], progress = [], ended = [], timers = new Map()
  class Socket {
    readyState = 1
    bufferedAmount = 0
    send(data) { sent.push(JSON.parse(data)) }
    close() { this.readyState = 3 }
  }
  class MiniAudio {
    constructor(opts) { this.opts = opts }
    async open() { return true }
    begin() { this.started = true }
    mute() {}
    play(audio,rate) { played.push([audio, rate]) }
    interrupt() { played.push('stop') }
    close() { this.closed = true }
  }
  const window = {CPMoCore,MiniAudio}
  vm.runInNewContext(source, {
    window, WebSocket:Socket, URL, btoa, Date:clock,
    setTimeout(fn,ms) { timers.set(fn, ms); return fn },
    clearTimeout(id) { timers.delete(id) }
  })
  const client = new window.MiniCPMVoice({
    server:'ws://127.0.0.1:8000/v1/realtime',
    instructions:'edit', tools:[{name:'read_selection'}],
    onState() {}, onTranscript() {}, onProgress:text => progress.push(text),
    onEnd:msg => ended.push(msg), ...overrides
  })
  t.after(() => client.stop())
  const receive = (type,fields) => client.receive({type, ...fields})
  async function connect() {
    const ready = client.start()
    await next()
    client.ws.onopen()
    receive('session.queued',{position:4})
    assert.match(progress.at(-1), /4/)
    assert.equal(client.audio.started, undefined)
    receive('session.created')
    assert.equal(await ready, true)
  }
  return {client, connect, receive, sent, played, ended, timers}
}

test('self-hosting accepts secure gateways and loopback without embedded credentials', t => {
  const {client} = setup(t)
  const valid = client.constructor.validServer
  for (const address of ['ws://localhost:9000/', 'ws://[::1]:8000/path',
    'wss://server.example/realtime?model=test&ref_audio_lang=zh']) assert.equal(valid(address), true)
  for (const address of ['ws://remote.example', 'https://localhost', 'ws://127.0.0.1.example',
    'wss://name:secret@example.com', 'wss://server.example/?token=key',
    'ws://localhost/#key','ws://127.0.0.1/ with space']) assert.equal(valid(address), false)
})

test('queued units never re-share an old page or audio muted while stalled', async t => {
  const {client, connect, receive, sent} = setup(t, {omni:true})
  client.frame = () => 'blank'
  await connect()
  client.page = 'authorized'
  client.chunk(unit)
  client.chunk(unit)
  assert.deepEqual(sent[1].input.video_frames, ['authorized'])
  assert.equal(sent[0].payload.max_slice_nums, undefined)
  assert.equal(sent[1].input.max_slice_nums, 4)
  assert.equal(sent.length, 2)
  client.clearPage()
  client.mute(true)
  client.mute(false)
  receive('response.unit.committed', {input_id:sent[1].input.input_id})
  assert.deepEqual(sent[2].input.video_frames, ['blank'])
  assert.equal(atob(sent[2].input.audio_base64), '\0'.repeat(64000))
  assert.equal(client.sendText('新选区'), true)
  assert.equal(sent.at(-1).content, '新选区')
})

test('audio-only interruption suppresses the rest of the turn and yields once', async t => {
  const {client, connect, receive, sent, played} = setup(t)
  await connect()
  const speak = audio => receive('response.spoken.delta', {audio})
  const end = reason => receive('response.spoken.end', {reason})
  speak('one')
  client.interrupt()
  client.chunk(unit)
  assert.equal(sent.at(-1).input.force_listen, true)
  end('slot_eos')
  speak('ignore')
  end('listen')
  speak('two')
  end('turn_eos')
  end('listen')
  speak('three')
  end('listen')
  assert.deepEqual(played, [['one',24000],'stop',['two',24000],['three',24000],'stop'])
})

test('late, duplicate and aborted tool replies cannot overwrite the next turn', async t => {
  let calls = 0
  const {client, connect, receive, sent} = setup(t, {onTool:async () => {
    calls++
    await next()
    return {text:'一段文字'}
  }})
  await connect()
  const read = id => receive('response.tool_call.done', {
    tool_call_id:id, call:{name:'read_selection', arguments:'{}'}
  })
  read('old')
  client.interrupt()
  read('cancel')
  receive('response.tool_call.abort',{tool_call_id:'cancel'})
  read('ok')
  read('ok')
  await next()
  assert.equal(calls,3)
  assert.deepEqual(sent.slice(1), [{type:'input.tool_result', tool_call_id:'ok', content:'{"text":"一段文字"}'}])
})

test('a late tool completion from an interrupted reply cannot start a writer', async t => {
  const calls = []
  const {client, connect, receive} = setup(t, {
    tools:[{name:'rewrite_selection'}], onTool:(name, args) => calls.push(args.instruction)
  })
  await connect()
  const done = id => receive('response.tool_call.done', {
    tool_call_id:id, call:{name:'rewrite_selection', arguments:{instruction:id}}
  })
  receive('response.tool_call.begin', {tool_call_id:'partial'})
  receive('response.spoken.delta', {audio:'sample'})
  client.interrupt()
  done('late')
  receive('response.spoken.end', {reason:'listen'})
  done('partial')
  done('late')
  receive('response.tool_call.delta', {tool_call_id:'next', args_delta:'{'})
  done('next')
  await next()
  assert.deepEqual(calls,['next'])
})

test('manual interruption before first audio suppresses a delayed answer', async t => {
  const {client, connect, receive, played} = setup(t)
  await connect()
  receive('response.think.begin', {})
  assert.equal(client.thinking, true)
  client.interrupt()
  receive('response.spoken.delta', {audio:'late'})
  receive('response.spoken.end', {reason:'listen'})
  receive('response.spoken.delta', {audio:'new'})
  assert.deepEqual(played, ['stop', ['new', 24000]])
})

test('a server yield during speech retires both partial calls and late results', async t => {
  let interrupted = 0, calls = 0
  const {client, connect, receive, sent, played} = setup(t, {
    onInterrupt:() => interrupted++,
    onTool:async () => { calls++; await next(); return {text:'selection'} }
  })
  await connect()
  const done = id => receive('response.tool_call.done', {
    tool_call_id:id, call:{name:'read_selection', arguments:'{}'}
  })
  receive('response.spoken.delta', {audio:'speech'})
  receive('response.tool_call.begin', {tool_call_id:'partial'})
  done('running')
  receive('response.spoken.end', {reason:'listen'})
  receive('response.spoken.end', {reason:'listen'})
  done('partial')
  done('new')
  await next()
  assert.equal(interrupted, 1)
  assert.equal(client.turn, 1)
  assert.equal(played.at(-1), 'stop')
  assert.equal(calls, 2)
  assert.deepEqual(sent.filter(e => e.type === 'input.tool_result').map(e => e.tool_call_id), ['new'])
})

test('bounded backpressure and ACK timeout release capture, playback and socket', async t => {
  const {client, connect, ended, timers} = setup(t)
  await connect()
  for (let i=0; i<50; i++) client.chunk(unit)
  assert.equal(client.queue.queuedCount, 30)
  assert.equal(timers.size, 1)
  const [timeout] = timers.keys()
  timeout()
  assert.equal(client.queue.queuedCount, 0)
  assert.equal(client.audio.closed, true)
  assert.equal(client.ws.readyState, 3)
  assert.equal(timers.size, 0)
  assert.match(ended[0], /未确认/)
})

test('a queued gateway refreshes its timeout and gets exactly one init before capture', async t => {
  const {client, receive, sent, timers} = setup(t, {gateway:true})
  const ready = client.start()
  await next()
  client.ws.onopen()
  const [first] = timers.keys()
  receive('session.queued',{position:2})
  receive('session.queue_update',{position:1})
  assert.equal(timers.has(first), false)
  assert.equal(sent.length, 0)
  receive('session.queue_done')
  receive('session.queue_done')
  assert.equal(sent.length, 1)
  assert.equal(sent[0].type, 'session.init')
  assert.equal(client.audio.started, undefined)
  receive('session.created')
  assert.equal(await ready, true)
  assert.equal(client.audio.started, true)
  assert.equal(timers.size, 0)
})

test('a delayed first ACK keeps the start of the utterance', async t => {
  const {client, connect, receive, sent} = setup(t)
  await connect()
  for (let i=0; i<6; i++) client.chunk(unit)
  receive('response.unit.committed',{input_id:'unit_001'})
  assert.equal(sent.at(-1).input.input_id, 'unit_002')
})

test('an interrupt trims the backlog without advancing the ACK or losing new speech', async t => {
  const {client, connect, receive, sent, timers, played} = setup(t)
  await connect()
  const latest = btoa('b'.repeat(64000))
  for (let i=0; i<5; i++) client.chunk(unit)
  client.chunk(latest)
  const [deadline] = timers.keys()
  receive('response.unit.started', {input_id:'unit_001', unit_index:42})
  receive('response.spoken.delta', {audio:'reply'})
  client.interrupt()
  assert.equal(client.queue.queuedCount, 1)
  receive('response.spoken.delta', {audio:'tail'})
  assert.deepEqual(played, [['reply',24000], 'stop'])
  client.chunk(unit)
  client.chunk(unit)
  receive('response.unit.committed', {input_id:'unit_002'})
  assert.equal(sent.length, 2)
  assert.deepEqual([...timers.keys()], [deadline])
  receive('response.unit.committed', {unit_index:42})
  assert.equal(sent[2].input.input_id, 'unit_006')
  assert.equal(sent[2].input.audio_base64, latest)
  assert.equal(sent[2].input.force_listen, true)
  receive('response.unit.committed', {input_id:'unit_001'})
  assert.equal(sent.length, 3)
  receive('response.unit.committed', {input_id:'unit_006'})
  receive('response.unit.committed', {input_id:'unit_007'})
  assert.deepEqual(sent.slice(3).map(e => e.input.input_id), ['unit_007','unit_008'])
  assert.ok(sent.slice(3).every(e => !e.input.force_listen))
  receive('response.unit.committed', {input_id:'unit_008'})
  assert.equal(timers.size, 0)
})

test('a retained interruption frame captured while muted stays silent after unmute', async t => {
  const {client, connect, receive, sent} = setup(t)
  await connect()
  client.chunk(unit)
  client.chunk(unit)
  client.mute(true)
  client.chunk(unit)
  client.interrupt()
  client.mute(false)
  receive('response.unit.committed', {input_id:'unit_001'})
  assert.equal(sent[2].input.input_id, 'unit_003')
  assert.equal(atob(sent[2].input.audio_base64), '\0'.repeat(64000))
  assert.equal(sent[2].input.force_listen, true)
})

test('ModelBest streams through delayed commits and keeps a single stall timeout', async t => {
  const {client, connect, receive, sent, timers, ended} = setup(t, {server:'', apiKey:'fake'})
  await connect()
  client.chunk(unit)
  const [deadline] = timers.keys()
  client.mute(true)
  client.chunk(unit)
  client.mute(false)
  client.chunk(unit)
  assert.equal(sent.filter(e => e.type === 'input.append').length, 3)
  assert.equal(atob(sent[2].input.audio_base64), '\0'.repeat(64000))
  assert.equal(sent[3].input.audio_base64, unit)
  assert.deepEqual([...timers.keys()], [deadline])
  receive('response.unit.started', {unit_index:0,input_id:sent[1].input.input_id})
  receive('response.unit.committed', {unit_index:0})
  assert.equal(timers.size, 0)
  client.chunk(unit)
  const [timeout] = timers.keys()
  timeout()
  assert.match(ended[0], /未确认/)
})

test('associate mic turns with transmitted frames and pin partial tool calls before a new utterance', async t => {
  const markers = []
  const {client, connect, receive, sent} = setup(t, {
    onTool:(name,args,meta) => markers.push([meta.speechId, meta.lastAudioId])
  })
  await connect()
  const done = id => receive('response.tool_call.done', {
    tool_call_id:id, call:{name:'read_selection', arguments:{}}
  })
  client.chunk(unit)
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  // The second frame is still waiting behind the ACK.
  done('queued')
  receive('response.tool_call.begin', {tool_call_id:'partial'})
  receive('response.unit.committed', {input_id:sent[1].input.input_id})
  done('partial')
  done('current')
  client.audio.opts.onSpeech(true)
  done('early')
  client.chunk(unit)
  receive('response.unit.committed', {input_id:sent[2].input.input_id})
  done('second')
  client.mute(true)
  client.mute(false)
  done('muted')
  assert.deepEqual(markers, [[0,1], [0,1], [1,1], [1,2], [2,2], [0,2]])
  assert.ok(!JSON.stringify(sent).includes('speechId'))
  assert.equal(client.callSpeech.size, 0)
})

test('a dropped onset in a stalled queue cannot reappear on a later silent frame', async t => {
  const {client, connect, receive} = setup(t)
  await connect()
  client.chunk(unit)
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  client.chunk(unit)
  client.interrupt()
  receive('response.unit.committed', {input_id:'unit_001'})
  assert.equal(client.sentSpeechId, 0)
  assert.equal(client.lastAudioId, 1)
})

test('only paper plans get 12 seconds from the end of a long utterance', async t => {
  let now = 1000
  const markers = []
  const {client, connect, receive} = setup(t, {
    tools:[{name:'paper_plan'}, {name:'review_edit'}, {name:'plan_control'}],
    onTool:(name,args,meta) => markers.push(meta.speechId)
  }, {now:() => now})
  await connect()
  const done = (id, name = 'paper_plan') => receive('response.tool_call.done', {
    tool_call_id:id, call:{name,arguments:{}}
  })
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  done('still-talking')
  now += 25000
  done('still-talking-long')
  client.audio.opts.onSpeech(false)
  done('plan')
  done('confirm', 'review_edit')
  done('continue', 'plan_control')
  now += 12000
  done('at-limit')
  client.audio.opts.onSpeech(false) // Extra quiet events cannot extend the window.
  now++
  done('too-late')
  assert.deepEqual(markers, [0,0,1,0,0,1,0])
})

test('a partial plan cannot borrow a new mic turn or an unsent or muted frame', async t => {
  const markers = []
  const {client, connect, receive} = setup(t, {
    tools:[{name:'paper_plan'}, {name:'review_edit'}],
    onTool:(name,args,meta) => markers.push([meta.speechId,meta.lastAudioId])
  })
  await connect()
  const done = (id, name = 'paper_plan') => receive('response.tool_call.done', {
    tool_call_id:id, call:{name,arguments:{}}
  })
  const speak = client.audio.opts.onSpeech
  speak(true)
  client.chunk(unit)
  speak(false)
  receive('response.tool_call.begin', {tool_call_id:'old-plan'})
  receive('response.tool_call.begin', {tool_call_id:'old-confirm'})
  speak(true)
  client.chunk(unit)
  speak(false)
  done('before-ack')
  receive('response.unit.committed', {input_id:'unit_001'})
  done('old-plan')
  done('old-confirm', 'review_edit') // Pinned to the old turn, rejected by takeSpeech.
  done('current')
  client.mute(true)
  client.mute(false)
  done('after-mute')
  assert.deepEqual(markers, [[0,2],[0,2],[1,2],[2,2],[0,2]])
})
