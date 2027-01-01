"""Cloud and self-hosted CPM-o. Synthetic mic, real AudioWorklet, in-memory socket."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.paths import engine_path
from tools.benchmark_ui import local_editor


MOCK = r"""
const mock = window.mockMini = {events:[], tracks:[], ready:false, invalid:[], autoAck:true, captured:0}
// Observe real microphone units independently of the transport's ACK queue.
window.AudioWorkletNode = class extends AudioWorkletNode {
  constructor(...args) {
    super(...args)
    this.port.addEventListener('message', ({data}) => { if (data.type === 'frame') mock.captured++ })
  }
}
Object.defineProperty(navigator, 'mediaDevices', {value:{getUserMedia:async options => {
  if (options.video) throw Error('Unexpected camera access')
  const ctx = mock.context = new AudioContext({sampleRate:48000})
  const node = ctx.createOscillator(), output = ctx.createMediaStreamDestination()
  node.frequency.value = 440
  node.connect(output)
  await ctx.resume()
  node.start()
  mock.tracks = output.stream.getAudioTracks()
  return output.stream
}}})
window.WebSocket = class extends EventTarget {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSING = 2
  static CLOSED = 3
  bufferedAmount = 0
  readyState = 0
  constructor(url, protocols) {
    super()
    this.url = url
    mock.socket = this
    mock.protocols = protocols
    queueMicrotask(() => { this.readyState=1; this.emit(new Event('open')) })
  }
  emit(e) {
    this.dispatchEvent(e)
    this['on'+e.type]?.(e)
  }
  send(data) {
    const event = JSON.parse(data)
    if (event.type === 'input.append') {
      if (!mock.ready) mock.invalid.push('premature input')
      const input = event.input
      const bytes = Uint8Array.from(atob(input.audio_base64), c => c.charCodeAt(0))
      const url = new URL(this.url)
      const omni = url.searchParams.get('mode') === 'omni'
      const cloud = ['api.modelbest.cn','api.modelbest.ai'].includes(url.hostname)
      if (bytes.length !== 64000 || !input.input_id ||
          (cloud ? 'sample_rate' in input : input.sample_rate !== 16000) ||
          (omni ? input.video_frames?.length !== 1 : 'video_frames' in input))
        mock.invalid.push('wrong frame format')
      const samples = new Float32Array(bytes.buffer)
      if (!samples.every(v => Number.isFinite(v) && Math.abs(v) <= 1.01))
        mock.invalid.push('bad samples')
      event.silent = samples.every(v => v===0)
      delete input.audio_base64
      if (mock.autoAck) queueMicrotask(() => this.emit(new MessageEvent('message', {data:JSON.stringify({
        type:'response.unit.committed', input_id:input.input_id
      })})))
    }
    mock.events.push(event)
  }
  close() {
    this.readyState = 3
    this.emit(new CloseEvent('close',{code:1000}))
  }
}
mock.receive = data => mock.socket.emit(new MessageEvent('message',{data:JSON.stringify(data)}))
mock.tool = (id,name,args) => mock.receive({type:'response.tool_call.done',
    tool_call_id:id,call:{name,arguments:args}})
mock.results = id => mock.events.filter(e => e.type==='input.tool_result' && e.tool_call_id===id)
mock.frames = () => mock.events.filter(e => e.type==='input.append')
"""


def check_ducking(page):
    # Measure output samples on the browser audio thread. No clock, simulated
    # network delay, microphone permission or remote model is involved.
    for rate in [44100, 48000]:
        for enabled in [True, False]:
            result = page.evaluate("""async ([rate,duck]) => {
                const ctx = new OfflineAudioContext(1, rate * .8, rate)
                await ctx.audioWorklet.addModule('mini-capture.js')
                const node = new AudioWorkletNode(ctx,'mini-capture',{
                    numberOfInputs:2, channelCount:1, channelCountMode:'explicit', outputChannelCount:[1]
                })
                const source = (port, signal) => {
                    const input = ctx.createBufferSource()
                    input.buffer = ctx.createBuffer(1,ctx.length,rate)
                    const data = input.buffer.getChannelData(0)
                    for (let i=0; i<data.length; ++i) data[i] = signal(i / rate)
                    input.connect(node,0,port)
                    input.start()
                }
                // A short mic-only burst, a click during playback, then speech.
                source(0,t => (t < .02 || (t > .1 && t < .11) || (t >= .2 && t < .4)) ?
                    .1*Math.sin(t*440*Math.PI) : 0)
                source(1,t => t >= .05 ? .5 : 0)
                node.port.postMessage({type:'begin',epoch:1,muted:false,duck})
                node.connect(ctx.destination)
                const data = (await ctx.startRendering()).getChannelData(0)
                return {
                    noLeak:data.slice(0,rate*.05).every(x=>x===0),
                    click:data.slice(rate*.08,rate*.2).every(x=>x===.5),
                    delay:1000*(data.findIndex((v,i)=>i>=rate*.2 && v<=.0501)/rate-.2),
                    quiet:data[Math.floor(rate*.35)], recovered:data[Math.floor(rate*.76)]
                }
            }""", [rate, enabled])
            assert result['noLeak'] and result['click'] and result['recovered'] == .5, result
            if enabled:
                assert 40 <= result['delay'] < 55 and .049 <= result['quiet'] <= .051, result
                print(f"AudioWorklet {rate} Hz, 90% attenuation after {result['delay']:.1f} ms")
            else:
                assert result['quiet'] == .5, result


def self_hosted(page):
    # Switch directly from an authenticated cloud session to a local deployment.
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'cpmo')
    assert not page.is_visible('#voiceKey') and page.input_value('#voiceKey') == ''
    assert page.is_checked('#voiceDuck')
    page.uncheck('#voiceDuck')
    page.fill('#voiceServer', 'ws://127.0.0.1:8000/v1/realtime')
    page.uncheck('#voiceOmni')
    page.click('#voiceSave')
    page.evaluate("""() => {
        window.readAISettings = async () => ({target:'Local writer',name:'Local',revision:'pinned'})
        const request = api
        window.api = (op,args,...more) => op === 'ai'
            ? new Promise(resolve => { mockMini.write = {args,resolve} })
            : request(op,args,...more)
    }""")
    page.check('#voiceWriter')
    page.locator('#voiceWriterInfo',has_text='Local writer').wait_for()
    page.evaluate("""() => {
        Object.assign(mockMini, {events:[], ready:false, autoAck:false, captured:0})
    }""")
    page.click('#voiceStart')
    page.wait_for_function("() => mockMini.events[0]?.type === 'session.init'")
    assert page.evaluate("""() => {
        const url = new URL(mockMini.socket.url)
        return url.origin === 'ws://127.0.0.1:8000' && url.pathname === '/v1/realtime'
            && url.searchParams.get('mode') === 'audio' && !url.href.includes('demo-FAKE')
            && mockMini.protocols === undefined && !mockMini.tracks[0].enabled
    }""")
    init = page.evaluate('mockMini.events[0].payload')
    assert init['protocol_version'] == '5' and init['input_mode'] == 'audio'
    assert init['mode'] == 'full_duplex' and init['fc_duplex'] is True
    assert {t['function']['name'] for t in init['system']['tools']} >= {
        'read_selection', 'propose_edit', 'rewrite_selection', 'compile_and_show'}
    page.evaluate("() => {mockMini.ready=true; mockMini.receive({type:'session.created'})}")
    page.evaluate("mockMini.tool('write','rewrite_selection',{instruction:'改为学术英语'})")
    page.wait_for_function("() => mockMini.write && mockMini.results('write').length===1")
    assert page.evaluate("mockMini.write.args.revision === 'pinned'")
    page.evaluate("mockMini.tool('status','get_status',{})")
    page.wait_for_function("() => mockMini.results('status')[0]?.content.includes('改稿中')")
    page.evaluate("mockMini.write.resolve('Revised by text model')")
    page.locator('#voiceProposal').wait_for()
    assert page.input_value('#voiceReplacement') == 'Revised by text model'
    assert 'Revised by text model' not in page.evaluate('JSON.stringify(mockMini.events)')
    page.click('#voiceDiscard')
    page.wait_for_function("() => mockMini.captured >= 2")
    # The second real worklet unit is held until the server confirms the first.
    assert page.evaluate("mockMini.frames().length === 1 && !mockMini.frames()[0].silent")
    page.evaluate("""() => {
        const input_id = mockMini.frames()[0].input.input_id
        mockMini.receive({type:'response.unit.committed', input_id:'unrelated'})
        if (mockMini.frames().length !== 1) throw Error('unrelated ACK released audio')
        mockMini.receive({type:'response.unit.started', input_id, unit_index:42})
        mockMini.receive({type:'response.unit.committed', unit_index:42})
    }""")
    page.wait_for_function("() => mockMini.frames().length === 2")
    assert page.evaluate("mockMini.frames()[0].input.input_id !== mockMini.frames()[1].input.input_id")
    page.evaluate("""() => mockMini.receive({type:'response.spoken.delta',
        steps:[{kind:'text', text:'可以这样修改'}]})""")
    page.click('#voiceInterrupt')
    page.evaluate("""() => {
        mockMini.autoAck = true
        mockMini.receive({type:'response.unit.committed', input_id:mockMini.frames()[1].input.input_id})
    }""")
    page.wait_for_function("() => mockMini.frames().slice(2).some(e => e.input.force_listen === true)")
    page.click('#voiceStop')
    page.wait_for_function("() => mockMini.tracks[0].readyState === 'ended' && mockMini.socket.readyState === 3")
    page.click('#voiceSettingsOpen')
    assert not page.is_checked('#voiceDuck')
    page.click('#voiceCancel')
    assert page.evaluate("mockMini.events.at(-1).type === 'session.close' && !mockMini.invalid.length")
    assert 'demo-FAKE' not in page.evaluate("JSON.stringify(mockMini.events)")
    page.evaluate('mockMini.context.close()')
    print('Self-hosted CPM-o v5, credential isolation, ACK flow control and force_listen passed')


def exercise(driver, url):
    browser = driver.chromium.launch(args=['--mute-audio', '--autoplay-policy=no-user-gesture-required'])
    page = browser.new_page(viewport=dict(width=1280, height=800))
    page.set_default_timeout(7000)
    errors = []
    real_compile = False
    broken_settings = True
    page.on('pageerror', lambda e: errors.append(str(e)))

    def route(handler):
        req = handler.request
        if not req.url.startswith(url + '/') or 'demo-FAKE' in (req.post_data or '') + req.url:
            errors.append('Unexpected external request or key sent over HTTP')
            return handler.abort()
        if req.method == 'POST' and req.url == url + '/':
            body = req.post_data_json
            if body['op'] == 'voiceConnect':
                errors.append('ModelBest call reached OpenAI route')
                return handler.abort()
            if body['op'] == 'build' and not real_compile:
                return handler.fulfill(status=204)
            if body['op'] == 'voiceSettings':
                if body['command'] != 'get':
                    errors.append('Unexpected OpenAI settings write')
                    return handler.abort()
                if broken_settings:
                    return handler.fulfill(json={'error': 'OpenAI configuration unavailable'})
                return handler.fulfill(json={'value':dict(
                    model='gpt-realtime-mini', hasKey=False, revision='offline')})
        handler.continue_()

    page.route('**/*', route)
    page.add_init_script(MOCK)
    page.goto(url)
    check_ducking(page)
    page.click('.projectOpen')
    page.locator('#auto').uncheck()
    editor = page.locator('.CodeMirror')
    page.wait_for_function("""() => document.querySelector('.CodeMirror').CodeMirror.getLine(2) === 'Original'""")
    editor.evaluate('el=>el.CodeMirror.setSelection({line:2,ch:0},{line:2,ch:8})')
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    error = page.locator('#voiceSettingsError', has_text='OpenAI configuration unavailable')
    error.wait_for()
    assert page.is_enabled('#voiceProvider') and page.is_disabled('#voiceSave')
    page.evaluate("() => document.querySelector('#voiceForm').requestSubmit()")
    assert page.is_visible('#voiceSettings')
    page.select_option('#voiceProvider', 'modelbest')
    page.fill('#voiceKey', 'demo-FAKE')
    page.keyboard.press('Escape')
    page.locator('#voiceSettings').wait_for(state='hidden')
    page.click('#voiceSettingsOpen')
    error.wait_for()
    assert page.input_value('#voiceProvider') == 'openai' and page.input_value('#voiceKey') == ''
    page.select_option('#voiceProvider', 'desktop')
    page.locator('#voiceCopyConfig:enabled').wait_for()
    assert not page.inner_text('#voiceSettingsError')
    page.click('#voiceSave')
    page.locator('#voiceStart:enabled', has_text='允许桌面调用').wait_for()
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'openai')
    error.wait_for()
    assert page.is_disabled('#voiceSave')
    page.select_option('#voiceProvider', 'modelbest')
    assert page.input_value('#voiceModel') == 'MiniCPM-o-5.5'
    page.fill('#voiceKey', 'demo-FAKE')
    page.click('#voiceSave')
    page.locator('#voiceStart:enabled').wait_for()
    page.locator('#voiceDestination', has_text='ModelBest').wait_for()
    page.click('#voiceMode')
    assert page.input_value('#voiceKey') == ''
    broken_settings = False
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'openai')
    page.locator('#voiceSave:enabled').wait_for()
    assert page.input_value('#voiceModel') == 'gpt-realtime-mini'
    assert not page.inner_text('#voiceSettingsError')
    page.click('#voiceCancel')
    page.locator('#voiceDestination', has_text='ModelBest').wait_for()
    assert page.evaluate('mockMini.tracks.length === 0 && !mockMini.socket')
    assert page.evaluate("""() => !JSON.stringify([localStorage,sessionStorage]).includes('demo-FAKE')""")
    page.click('#voiceStart')
    page.wait_for_function("() => mockMini.events[0]?.type === 'session.init'")
    assert page.evaluate("""() => {
      const url = new URL(mockMini.socket.url)
      return url.origin === 'wss://api.modelbest.cn' && url.pathname === '/v1/realtime'
          && url.searchParams.get('model') === 'MiniCPM-o-5.5' && url.searchParams.get('mode') === 'audio'
          && !url.href.includes('demo-FAKE')
          && mockMini.protocols.join(' ') === 'map.realtime map-api-key.demo-FAKE'
    }""")
    init = page.evaluate('mockMini.events[0].payload')
    assert init['fc_duplex'] is True and init['generate_audio'] is True
    assert {t['function']['name'] for t in init['system']['tools']} >= {'read_selection','propose_edit'}
    page.evaluate("mockMini.receive({type:'session.queue_done'})")
    assert page.evaluate('mockMini.frames().length === 0 && !mockMini.tracks[0].enabled')
    page.evaluate("() => {mockMini.ready=true; mockMini.receive({type:'session.created'})}")
    page.wait_for_function("() => mockMini.frames().some(e=>!e.silent)")
    page.wait_for_function("() => $('voiceInputLevel').value > -50 && $('voiceCounts').textContent.includes('回执 1')")
    page.click('#voiceCounts')
    page.uncheck('#voiceLiveDuck')
    assert page.is_hidden('#voiceReconnect')
    page.click('#voiceMute')
    page.wait_for_function("() => mockMini.frames().some(e=>e.silent)")
    assert page.evaluate('!mockMini.tracks[0].enabled && !mockMini.invalid.length')
    page.click('#voiceMute')
    page.evaluate(r"""() => {
        mockMini.receive({type:'response.spoken.delta', steps:[
          {kind:'pending'}, {kind:'text',text:'编辑'}], audio:btoa('\0'.repeat(2400*4)), sample_rate:24000})
        mockMini.receive({type:'response.spoken.end',reason:'turn_eos',full_text:'编辑完成。'})
    }""")
    assert page.inner_text('#voiceReply') == '编辑完成。'
    page.evaluate("mockMini.tool('tc_1','read_selection',{})")
    page.wait_for_function("() => mockMini.results('tc_1').length === 1")
    assert 'Original' in page.evaluate("mockMini.results('tc_1')[0].content")
    page.evaluate("mockMini.tool('tc_1','read_selection',{})")
    page.evaluate("mockMini.tool('tc_2','propose_edit',{replacement:'Reviewed'})")
    page.wait_for_function("() => mockMini.results('tc_2').length === 1")
    page.locator('#voiceApply:enabled').wait_for()
    assert editor.evaluate('el => el.CodeMirror.getLine(2)') == 'Original'
    assert page.input_value('#voiceReplacement') == 'Reviewed'
    page.click('#voiceApply')
    assert editor.evaluate('el => el.CodeMirror.getLine(2)') == 'Reviewed'
    assert page.evaluate("mockMini.results('tc_1').length === 1")
    # A slow provider must not cause the client to serialize cloud audio,
    # re-submit the user's request or open another paid connection by itself.
    page.evaluate("""() => {
        const m = mockMini
        m.autoAck = false
        m.old = {socket:m.socket, track:m.tracks[0], context:m.context, count:m.frames().length}
    }""")
    page.locator('#voiceReconnect:enabled').wait_for(timeout=15000)
    assert '等待服务处理' in page.inner_text('#voiceHealthState')
    assert page.evaluate('mockMini.frames().length - mockMini.old.count >= 6')
    assert page.evaluate("mockMini.events.filter(e=>e.type==='session.init').length") == 1
    page.evaluate("mockMini.tool('hold','propose_edit',{replacement:'Do not lose this review'})")
    page.locator('#voiceProposal').wait_for()
    page.wait_for_function("() => $('voiceReconnect').disabled")
    page.click('#voiceDiscard')
    page.click('#voiceReconnect')
    page.wait_for_function("""() => mockMini.events.filter(e=>e.type==='session.init').length === 2 &&
        mockMini.old.track.readyState === 'ended' && mockMini.old.socket.readyState === 3""")
    page.evaluate("""() => {
        mockMini.old.context.close()
        mockMini.autoAck = true
        mockMini.receive({type:'session.created'})
    }""")
    page.locator('#voiceHealth').wait_for()
    assert not page.is_checked('#voiceLiveDuck')
    page.check('#voiceLiveDuck')
    page.wait_for_function("() => $('voiceCounts').textContent.includes('回执 1')")
    assert page.is_hidden('#voiceReconnect')
    assert editor.evaluate('el => el.CodeMirror.getLine(2)') == 'Reviewed'
    assert page.is_enabled('#voiceUndo')
    page.click('#voiceStop')
    assert page.is_hidden('#voiceHealth')
    page.wait_for_function("() => mockMini.tracks[0].readyState === 'ended'")
    assert page.evaluate("mockMini.events.some(e=>e.type==='session.close')")
    assert page.evaluate("!mockMini.invalid.length")
    for secret in ['Private', 'demo-FAKE']:
        assert secret not in page.evaluate("JSON.stringify(mockMini.events)")
    page.evaluate('mockMini.context.close()')
    if engine_path().is_file():
        real_compile = True
        page.click('#compile')
        page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=30000)
        page.click('#voiceSettingsOpen')
        page.locator('#voiceSave:enabled').wait_for()
        assert page.input_value('#voiceProvider') == 'modelbest'
        assert page.input_value('#voiceKey') == ''
        page.check('#voiceOmni')
        page.click('#voiceSave')
        page.evaluate('() => { mockMini.events = []; mockMini.ready = false }')
        page.click('#voiceStart')
        page.wait_for_function("() => mockMini.events[0]?.type === 'session.init'")
        assert page.evaluate("new URL(mockMini.socket.url).searchParams.get('mode') === 'omni'")
        page.evaluate("() => {mockMini.ready=true; mockMini.receive({type:'session.created'})}")
        page.click('#voiceInspect')
        page.locator('#voicePageImage').wait_for()
        page.wait_for_function("() => mockMini.frames().length >= 1")
        assert page.evaluate("""() => {
            mockMini.blank = mockMini.frames()[0].input.video_frames[0]
            return mockMini.blank.startsWith('/9j/') &&
                mockMini.frames().every(frame => frame.input.video_frames[0] === mockMini.blank)
        }""")
        page.click('#voiceSendPage')
        page.wait_for_function("() => mockMini.frames().at(-1).input.video_frames[0] !== mockMini.blank")
        page.click('#voiceUnshare')
        page.wait_for_function("() => mockMini.frames().at(-1).input.video_frames[0] === mockMini.blank")
        assert page.evaluate('!mockMini.invalid.length')
        page.click('#voiceStop')
        page.wait_for_function("() => mockMini.tracks[0].readyState === 'ended'")
        page.evaluate('mockMini.context.close()')
        print('MiniCPM omni one JPEG per unit, explicit page sharing and unsharing passed')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest-ai')
    assert 'api.modelbest.ai' in page.inner_text('#voiceMiniHint')
    page.click('#voiceSave')
    page.locator('#voiceDestination', has_text='ModelBest.ai').wait_for()
    assert page.is_disabled('#voiceStart')
    page.click('#voiceSettingsOpen')
    assert page.input_value('#voiceProvider') == 'modelbest-ai'
    page.uncheck('#voiceOmni')
    page.fill('#voiceKey', 'international-FAKE')
    page.click('#voiceSave')
    page.evaluate('() => { mockMini.events = []; mockMini.ready = false }')
    page.click('#voiceStart')
    page.wait_for_function("() => mockMini.events[0]?.type === 'session.init'")
    assert page.evaluate("""() => new URL(mockMini.socket.url).origin === 'wss://api.modelbest.ai'
        && mockMini.protocols.join(' ') === 'map.realtime map-api-key.international-FAKE'
        && !mockMini.socket.url.includes('FAKE') && mockMini.events[0].payload.fc_duplex === true""")
    page.click('#voiceStop')
    page.wait_for_function("() => mockMini.tracks[0].readyState === 'ended'")
    page.evaluate('mockMini.context.close()')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.click('#voiceSave')
    page.locator('#voiceDestination', has_text='ModelBest.cn').wait_for()
    assert page.is_disabled('#voiceStart')
    print('ModelBest international endpoint and two-way credential isolation passed')
    self_hosted(page)
    assert not errors, errors
    browser.close()
    print('MiniCPM synthetic mic, 16 kHz units, selection, approval, isolation and hangup passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\n'
                                       'Original\n\\end{document}\n% Private\n')
        with local_editor(root) as url:
            exercise(driver, url)
