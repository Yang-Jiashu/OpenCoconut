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
  const images = []
  class Image {
    decode() {
      return new Promise((resolve,reject) => images.push({resolve,reject}))
    }
  }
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
    window, WebSocket:Socket, Image, URL, btoa, Date:clock,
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
  return {client, connect, receive, sent, played, ended, timers, images}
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

async function pageSession(t, overrides = {}) {
  const session = setup(t,{omni:true,server:'',apiKey:'fake',...overrides})
  const {client,connect,sent} = session
  client.frame = image => image ? image.src.split(',')[1] : 'blank'
  await connect()
  return {...session,
    share:n => client.sendPage('data:image/jpeg;base64,' + btoa(String(n)),n),
    frame:() => {
      client.chunk(unit)
      return sent.at(-1).input.video_frames[0]
    }
  }
}

const jpeg = 'data:image/jpeg;base64,/9j/2Q=='

test('automatic crops do not grant page sharing and expire even while decoding', async t => {
  const {client,images,frame,share,sent} = await pageSession(t,{autoContext:true})
  const signal = new AbortController().signal
  assert.equal(await share(1),false)
  assert.equal(images.length,0)
  const pending = client.sendVisual(jpeg,'看图',signal)
  client.audio.opts.onSpeech(true)
  images[0].resolve()
  assert.equal(await pending,false)
  client.audio.opts.onSpeech(false)
  assert.equal(frame(),'blank')
  const second = client.sendVisual(jpeg,'看图',signal)
  images[1].resolve()
  await next()
  client.chunk(unit)
  assert.equal(await second,true)
  assert.equal(sent.at(-2).input.video_frames[0],jpeg.split(',')[1])
  assert.equal(sent.at(-1).content,'看图')
  assert.equal(frame(),'blank')
})

test('MiniCPM refuses unauthorized visual frames before decoding', async t => {
  for (const options of [{},{guarded:true,omni:false},{guarded:true}]) {
    const {client,images,sent} = await pageSession(t,options)
    const controller = new AbortController()
    const send = (url = jpeg) => client.sendVisual(url,'看图',controller.signal)
    if (options.guarded && options.omni !== false) {
      assert.equal(await send('https://example.org/figure.jpg'),false)
      assert.equal(await send(jpeg + 'A'.repeat(client.pageBudget())),false)
      client.mute(true)
      assert.equal(await send(),false)
      client.mute(false)
      controller.abort()
    }
    assert.equal(await send(),false)
    assert.equal(images.length,0)
    assert.equal(sent.length,1)
  }
})

test('MiniCPM sends one visual frame, then its prompt, then blank frames without self-interruption', async t => {
  const controller = new AbortController()
  const {client,images,sent,frame} = await pageSession(t,{guarded:true,onInterrupt:() => controller.abort()})
  client.page = 'old'
  const pending = client.sendVisual(jpeg,'看图一',controller.signal)
  assert.equal(frame(),'blank')
  images[0].resolve()
  await next()
  assert.equal(sent.length,2)
  client.chunk(unit)
  assert.equal(await pending,true)
  assert.equal(controller.signal.aborted,false)
  assert.deepEqual(sent[2].input.video_frames,[jpeg.split(',')[1]])
  assert.equal(sent[3].type,'input.standalone_event')
  assert.equal(sent[3].content,'看图一')
  assert.equal(frame(),'blank')
  assert.equal(frame(),'blank')
  assert.equal(sent.length,6)
})

test('MiniCPM revokes a queued crop on mute, interruption or new speech even without a UI listener', async t => {
  for (const cancel of [c=>c.mute(true),c=>c.interrupt(),c=>c.audio.opts.onSpeech(true)]) {
    const {client,images,frame} = await pageSession(t,{guarded:true})
    const pending = client.sendVisual(jpeg,'看图',new AbortController().signal)
    images[0].resolve()
    await next()
    cancel(client)
    assert.equal(await pending,false)
    assert.equal(frame(),'blank')
  }
})

test('MiniCPM never appends an aborted visual request after decode or a worker stall', async t => {
  const {client,images,sent,receive,frame} = await pageSession(t,{guarded:true,server:'ws://127.0.0.1:8000/v1/realtime'})
  const first = new AbortController()
  const decoding = client.sendVisual(jpeg,'旧任务',first.signal)
  first.abort()
  images[0].resolve()
  assert.equal(await decoding,false)
  assert.equal(frame(),'blank')
  client.chunk(unit)
  const second = new AbortController()
  const queued = client.sendVisual(jpeg,'取消任务',second.signal)
  images[1].resolve()
  await next()
  assert.equal(sent.length,2)
  second.abort()
  assert.equal(await queued,false)
  receive('response.unit.committed',{input_id:sent[1].input.input_id})
  assert.deepEqual(sent[2].input.video_frames,['blank'])
  assert.equal(sent.length,3)
})

test('switching pages blanks pending frames and only announces the newest successful decode', async t => {
  const {share,frame,images,sent} = await pageSession(t)
  const first = share(1)
  images[0].resolve()
  assert.equal(await first,true)
  assert.equal(frame(),btoa('1'))
  const second = share(2)
  assert.equal(frame(),'blank')
  const third = share(3)
  images[2].resolve()
  assert.equal(await third,true)
  images[1].resolve()
  assert.equal(await second,false)
  assert.equal(frame(),btoa('3'))
  const notices = sent.filter(event => event.type === 'input.standalone_event')
  assert.equal(notices.length,2)
  assert.match(notices.at(-1).content,/第 3 页/)
})

test('a failed, cancelled or unannounced page stays out of subsequent frames', async t => {
  const {client,share,frame,images,sent} = await pageSession(t)
  client.page = 'old'
  const failed = share(1)
  images[0].reject(new Error('decode'))
  assert.equal(await failed,false)
  assert.equal(frame(),'blank')
  const cancelled = share(2)
  client.clearPage()
  images[1].resolve()
  assert.equal(await cancelled,false)
  assert.equal(frame(),'blank')
  assert.ok(!sent.some(event => event.type === 'input.standalone_event'))
  client.sendText = () => false
  const rejected = share(3)
  images[2].resolve()
  assert.equal(await rejected,false)
  assert.equal(frame(),'blank')
})

test('guarded MiniCPM never schedules model audio, including audio-only and interrupted replies', async t => {
  const transcripts = [], interruptions = [], turns = []
  const {client, connect, receive, played, sent} = setup(t, {
    guarded:true, allowReply:() => false, // Guarded text still goes to the local verifier.
    onTranscript:text => transcripts.push(text),
    onInterrupt:reason => interruptions.push(reason),
    onTool:(name,args,meta) => { turns.push(meta.speechId); return {ok:true} }
  })
  client.options.guarded = false // The constructor fixes the policy for this call.
  await connect()
  const end = reason => receive('response.spoken.end', {reason})
  const speak = (audio, text) => receive('response.spoken.delta', {
    audio, steps:text ? [{kind:'text',text}] : []
  })
  speak('audio-only')
  end('turn_eos')
  speak('before-text')
  assert.deepEqual(played, [])
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  client.audio.opts.onSpeech(false)
  end('listen')
  speak('next', 'partial')
  client.interrupt()
  speak('late', 'stale')
  end('listen')
  speak('fresh', 'current')
  receive('response.spoken.end', {reason:'turn_eos',full_text:'complete'})
  receive('response.tool_call.done', {tool_call_id:'read',call:{name:'read_selection',arguments:{}}})
  await next()
  assert.deepEqual(played, ['stop','stop'])
  assert.deepEqual(interruptions, ['listen',undefined])
  assert.deepEqual(transcripts, ['partial','current','complete'])
  assert.equal(client.health().audio, 4)
  assert.deepEqual(turns, [1])
  assert.equal(sent.at(-1).tool_call_id, 'read')
})

test('a blocked audio-only reply stays silent through its final transcript without blocking tools', async t => {
  const text = [], ids = [], tools = []
  let allowed = false
  const {client,connect,receive,sent,played} = setup(t,{
    allowReply:id => { ids.push(id); return allowed },
    onTranscript:value => text.push(value),
    onTool:name => { tools.push(name); return {ok:true} }
  })
  await connect()
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  client.audio.opts.onSpeech(false)
  receive('response.spoken.delta',{audio:'blocked'})
  allowed = true
  receive('response.spoken.end',{reason:'slot_eos'})
  receive('response.spoken.delta',{audio:'tail',steps:[{kind:'text',text:'tail'}]})
  receive('response.tool_call.done',{tool_call_id:'read',call:{name:'read_selection',arguments:{}}})
  receive('response.spoken.end',{reason:'turn_eos',full_text:'blocked'})
  await next()
  assert.deepEqual(played,[])
  assert.deepEqual(text,[])
  assert.deepEqual(ids,[1])
  assert.deepEqual(tools,['read_selection'])
  assert.equal(sent.at(-1).tool_call_id,'read')
  assert.equal(client.stats.audio,2)
  assert.equal(client.stats.text,1)
  receive('response.spoken.delta',{audio:'fresh',steps:[{kind:'text',text:'ok'}]})
  receive('response.spoken.end',{reason:'turn_eos',full_text:'complete'})
  assert.deepEqual(played,[['fresh',24000]])
  assert.deepEqual(text,['ok','complete'])
})

test('late spoken output and end-only transcripts stay bound to their original microphone turn', async t => {
  const text = [], ids = []
  const {client,connect,receive,sent,played} = setup(t,{
    server:'',apiKey:'fake',
    allowReply:id => { ids.push(id); return id === client.lastAudioId },
    onTranscript:value => text.push(value)
  })
  await connect()
  function speak(index) {
    client.audio.opts.onSpeech(true)
    client.chunk(unit)
    client.audio.opts.onSpeech(false)
    const {input_id} = sent.at(-1).input
    receive('response.unit.started',{unit_index:index,input_id})
    return input_id
  }
  const old = speak(40)
  receive('response.spoken.delta',{unit_index:40,audio:'prefix'})
  speak(41)
  receive('response.spoken.end',{unit_index:41,reason:'turn_eos',full_text:'old tail'})
  receive('response.spoken.end',{input_id:old,reason:'turn_eos',full_text:'old only'})
  receive('response.spoken.delta',{unit_index:40,audio:'late'})
  receive('response.spoken.end',{reason:'listen'})
  receive('response.spoken.delta',{unit_index:41,audio:'current'})
  receive('response.spoken.end',{reason:'turn_eos',full_text:'current'})
  assert.deepEqual(ids,[1,1,1,1,2,2])
  assert.deepEqual(played,[['prefix',24000],'stop',['current',24000]])
  assert.deepEqual(text,['current'])
  assert.equal(client.turn,0)
})

test('an interrupted reply filter resets at the forced-listen boundary, even without spoken.end', async t => {
  const {client,connect,receive,sent,played} = setup(t,{
    server:'',apiKey:'fake',allowReply:id => id === 1 ? false : undefined
  })
  await connect()
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  client.audio.opts.onSpeech(false)
  receive('response.spoken.delta',{audio:'blocked'})
  client.interrupt()
  client.chunk(unit)
  receive('response.unit.committed',{input_id:sent.at(-1).input.input_id,unit_index:42})
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  client.audio.opts.onSpeech(false)
  receive('response.spoken.delta',{audio:'current'})
  assert.deepEqual(played,['stop',['current',24000]])
})

test('MiniCPM reports the active mic stream and speech boundaries only while capturing', async t => {
  const signals = [], stream = {getAudioTracks:() => []}
  const {client, receive} = setup(t, {
    onMicStream:mic => signals.push(mic),
    onSpeechStart:id => signals.push(['start',id]),
    onSpeechEnd:id => signals.push(['end',id])
  })
  const ready = client.start()
  await next()
  client.audio.stream = stream
  const speak = client.audio.opts.onSpeech
  speak(true)
  assert.deepEqual(signals, [])
  client.ws.onopen()
  receive('session.created')
  assert.equal(await ready, true)
  assert.equal(signals[0], stream)
  speak(false)
  speak(true)
  speak(false)
  speak(false)
  client.mute(true)
  speak(true)
  speak(false)
  client.mute(false)
  speak(true)
  client.stop()
  speak(false)
  assert.deepEqual(signals, [stream,['start',1],['end',1],['start',2]])
})

test('manual interruption silences the old reply but a passive listen keeps the buffered tail', async t => {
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
  assert.deepEqual(played, [['one',24000],'stop',['two',24000],['three',24000]])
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

test('a return to listening without a new voice keeps the queued reply and in-flight tool result', async t => {
  const {connect,receive,played,sent} = setup(t,{
    onTool:async () => { await next(); return {status:'ok'} }
  })
  await connect()
  receive('response.spoken.delta',{audio:'reply'})
  receive('response.tool_call.done',{tool_call_id:'inflight',call:{name:'read_selection',arguments:{}}})
  receive('response.spoken.end',{reason:'listen'})
  await next()
  assert.deepEqual(played,[['reply',24000]])
  assert.equal(sent.at(-1).tool_call_id,'inflight')
})

test('a server yield after a new mic onset stops playback and retires partial calls and late results', async t => {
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
  // A short interruption can finish before the server yields the floor.
  client.audio.opts.onSpeech(true)
  client.audio.opts.onSpeech(false)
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

test('only the matching forced-listen commit releases an interrupted silent thinking turn', async t => {
  const calls = []
  const {client,connect,receive,sent,played} = setup(t, {
    server:'',apiKey:'fake',onTool:(_,args) => calls.push(args.id)
  })
  await connect()
  const start = index => {
    client.chunk(unit)
    const input = sent.at(-1).input
    receive('response.unit.started', {unit_index:index,input_id:input.input_id})
    return input
  }
  const done = (id,index) => receive('response.tool_call.done', {
    tool_call_id:id,unit_index:index,call:{name:'read_selection',arguments:{id}}
  })
  const old = start(41)
  receive('response.think.begin', {unit_index:41})
  client.interrupt()
  receive('response.think.end', {unit_index:41})
  receive('response.non_spoken.end', {unit_index:41,reason:'eos'})
  const forced = start(42)
  assert.equal(forced.force_listen,true)
  receive('response.unit.committed', {unit_index:41,input_id:old.input_id})
  receive('response.unit.committed', {unit_index:42,input_id:'unrelated'})
  receive('response.spoken.delta', {audio:'late',unit_index:41})
  assert.deepEqual(played,['stop'])
  assert.equal(client.skipping,true)
  // Workers may omit input_id, and their unit index can start anywhere.
  // Recover the association from the start even after the unrelated ACK.
  receive('response.unit.committed', {unit_index:42})
  assert.equal(client.skipping,false)
  start(43)
  receive('response.spoken.delta', {audio:'old',unit_index:41})
  done('stale',41)
  done('boundary',42)
  receive('response.spoken.delta', {audio:'new',unit_index:43})
  done('current',43)
  assert.deepEqual(played,['stop',['new',24000]])
  assert.deepEqual(calls,['current'])
})

test('a forced-listen commit with only input_id fences off the unit index from its start', async t => {
  const {client,connect,receive,sent,played} = setup(t)
  await connect()
  receive('response.think.begin', {})
  client.interrupt()
  client.chunk(unit)
  const {input_id} = sent.at(-1).input
  receive('response.unit.started', {unit_index:71,input_id})
  receive('response.unit.committed', {input_id})
  receive('response.spoken.delta', {audio:'stale',unit_index:70})
  receive('response.spoken.delta', {audio:'fresh',unit_index:72})
  assert.deepEqual(played,['stop',['fresh',24000]])
})

test('a late indexed tool completion cannot borrow a more recent microphone turn', async t => {
  const markers = []
  const {client,connect,receive,sent} = setup(t, {
    server:'',apiKey:'fake',tools:[{name:'review_edit'}],
    onTool:(_,args,meta) => markers.push([meta.speechId,meta.lastAudioId])
  })
  await connect()
  for (const index of [105,106]) {
    client.audio.opts.onSpeech(true)
    client.chunk(unit)
    client.audio.opts.onSpeech(false)
    const input_id = sent.at(-1).input.input_id
    // Only the commit arrived for 105. For 106 the start carried the id.
    if (index === 105) receive('response.unit.committed',{unit_index:index,input_id})
    else {
      receive('response.unit.started',{unit_index:index,input_id})
      receive('response.unit.committed',{unit_index:index})
    }
  }
  for (const index of [105,106]) receive('response.tool_call.done',{
    tool_call_id:'approval'+index,unit_index:index,
    call:{name:'review_edit',arguments:{phrase:'确认',proposal_id:1}}
  })
  assert.equal(markers.length,2)
  assert.ok([0,1].includes(markers[0][0]))
  assert.equal(markers[0][1],2)
  assert.deepEqual(markers[1],[2,2])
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

test('a 45-second slow session separates local capture, transport backlog and missing replies', async t => {
  let now = 1000
  const {client,connect,receive,sent} = setup(t,{server:'',apiKey:'fake'},{now:()=>now})
  await connect()
  const meter = () => client.audio.opts.onMeter({db:-26,outputDb:-100,ducked:false})
  for (let i=1;i<=45;i++) {
    now+=1000
    meter()
    client.chunk(unit)
    if (i<=17) receive('response.unit.committed',{input_id:sent[i].input.input_id})
    if (i===19) receive('response.spoken.delta',{audio:'one'})
  }
  const h=client.health()
  assert.equal(h.status,'等待服务处理')
  assert.deepEqual([h.sent,h.committed,h.waiting,h.audio,h.interval],[45,17,28,1,1000])
  assert.equal(sent.filter(e=>e.type==='session.init').length,1)
  client.ws.bufferedAmount=200000
  assert.equal(client.health().status,'本机发送积压')
  client.ws.bufferedAmount=0
  client.audio.ctx={state:'interrupted'}
  assert.equal(client.health().status,'音频已暂停')
  client.audio.ctx.state='running'
  now+=3000
  assert.equal(client.health().status,'麦克风输入中断')
  meter()
  client.chunk(unit)
  receive('response.unit.committed',{input_id:sent.at(-1).input.input_id})
  assert.equal(client.health().warning,false)
  assert.equal(client.health().waiting,0)
})

test('cloud audio streams through delayed replies and counts anonymous commits once per index', async t => {
  let now = 1000
  const {client,connect,receive,sent} = setup(t, {server:'',apiKey:'fake'}, {now:() => now})
  await connect()
  for (let i=0; i<4; i++) {
    client.chunk(unit)
    now += 1000
  }
  assert.equal(sent.filter(e => e.type === 'input.append').length,4)
  assert.equal(client.health().waiting,4)
  receive('response.unit.committed',{input_id:'unit_001'})
  receive('response.unit.committed',{input_id:'unit_001'})
  assert.equal(client.health().delay,4000)
  assert.equal(client.health().committed,1)
  receive('response.unit.committed',{unit_index:97})
  receive('response.unit.committed',{unit_index:97})
  receive('response.unit.committed',{unit_index:98})
  assert.equal(client.health().committed,3)
  assert.equal(client.health().waiting,1)
  receive('response.unit.committed',{})
  assert.equal(client.health().committed,4)
  assert.equal(client.health().waiting,0)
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

test('draft requests get 12 seconds from the end of dictation without extending consent or controls', async t => {
  let now = 1000
  const drafts = ['paper_task','paper_plan','propose_delete','fix_compile_error']
  const commands = ['review_edit','plan_control','history_edit','file_version','share_paragraph','end_call']
  const markers = new Map()
  const {client, connect, receive} = setup(t, {
    tools:[...drafts,...commands].map(name => ({name})),
    onTool:(name,args,meta) => { markers.set(name,meta.speechId) }
  }, {now:() => now})
  await connect()
  function check(names, phase, expected) {
    markers.clear()
    for (const name of names) {
      receive('response.tool_call.done', {tool_call_id:name+'-'+phase,call:{name,arguments:{}}})
      assert.equal(markers.get(name),expected,name+' '+phase)
    }
  }
  client.audio.opts.onSpeech(true)
  client.chunk(unit)
  check(drafts,'still-talking',0)
  now += 25000
  check(drafts,'still-talking-long',0)
  client.audio.opts.onSpeech(false)
  check(drafts,'just-finished',1)
  check(commands,'just-finished',0)
  now += 12000
  check(drafts,'at-limit',1)
  client.audio.opts.onSpeech(false) // Extra quiet events cannot extend the window.
  now++
  check(drafts,'too-late',0)
})

test('a partial draft cannot borrow a new mic turn or an unsent or muted frame', async t => {
  const markers = []
  const {client, connect, receive} = setup(t, {
    tools:[{name:'paper_plan'}, {name:'paper_task'}, {name:'review_edit'}],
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
  receive('response.tool_call.begin', {tool_call_id:'old-task'})
  receive('response.tool_call.begin', {tool_call_id:'old-confirm'})
  speak(true)
  client.chunk(unit)
  speak(false)
  done('before-ack')
  receive('response.unit.committed', {input_id:'unit_001'})
  done('old-plan')
  done('old-task', 'paper_task')
  done('old-confirm', 'review_edit') // Pinned to the old turn, rejected by takeSpeech.
  done('current')
  client.mute(true)
  client.mute(false)
  done('after-mute')
  assert.deepEqual(markers, [[0,2],[0,2],[0,2],[1,2],[2,2],[0,2]])
})
