"""Loopback editor test with an in-page fake microphone, peer and Realtime service."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from backend.paths import engine_path
from tools.benchmark_ui import local_editor


RTC = r"""
const mock = window.mockVoice = {tracks: [], sent: [], calls: 0, utterances: 0}
Object.defineProperty(navigator, 'mediaDevices', {value: {getUserMedia: async () => {
  const track = Object.assign(new EventTarget(), {
    kind:'audio', enabled:true, readyState:'live',
    stop() { this.readyState = 'ended' }
  })
  mock.tracks.push(track)
  return {getTracks:() => [track], getAudioTracks:() => [track]}
}}})
class Channel extends EventTarget {
  readyState = 'connecting'
  emit(event) {
    this.dispatchEvent(event)
    this['on'+event.type]?.(event)
  }
  receive(json) {
    this.emit(new MessageEvent('message', {data: JSON.stringify(json)}))
  }
  send(data) {
    const event = JSON.parse(data)
    mock.sent.push(event)
    if (event.type === 'session.update') {
      queueMicrotask(() => this.receive({type:'session.updated', session:event.session}))
    }
  }
  close() { this.readyState = 'closed' }
}
window.RTCPeerConnection = class extends EventTarget {
  connectionState = 'new'
  iceGatheringState = 'complete'
  createDataChannel() { return mock.channel = new Channel() }
  addTrack() {}
  async createOffer() { return {type:'offer', sdp:'v=0\r\ns=mock\r\n'} }
  async setLocalDescription(offer) { this.localDescription = offer }
  async setRemoteDescription(answer) {
    this.remoteDescription = answer
    this.connectionState = 'connected'
    const channel = mock.channel
    channel.readyState = 'open'
    channel.emit(new Event('open'))
    channel.receive({type:'session.created', session:{type:'realtime'}})
  }
  close() { this.connectionState = 'closed' }
}
mock.speak = () => {
  const item_id = 'speech-' + ++mock.utterances
  mock.channel.receive({type:'input_audio_buffer.speech_started', item_id})
  mock.channel.receive({type:'input_audio_buffer.speech_stopped', item_id})
}
mock.respond = (calls, interrupt = false) => {
  const id = 'test-' + ++mock.calls
  const output = calls.map(([name, args], index) => {
    const call_id = id + '-' + index
    return {type:'function_call', name, id:'item-'+call_id, call_id, status:'completed',
            arguments:JSON.stringify(args)}
  })
  mock.channel.receive({type:'response.created', response:{id}})
  if (interrupt) mock.speak()
  mock.channel.receive({type:'response.done', response:{id, status:'completed', output}})
  return output.map(item => item.call_id)
}
mock.tool = (name, args, interrupt) => mock.respond([[name, args]], interrupt)[0]
mock.propose = (replacement, interrupted) => mock.tool('propose_edit', {replacement}, interrupted)
mock.result = id => mock.sent.find(e => e.item?.call_id === id)?.item.output
"""


def open_editor(browser, url, *, real_pdf=False):
    page = browser.new_page(viewport=dict(width=1500 if real_pdf else 1200, height=800))
    page.set_default_timeout(6000)
    errors, offers, saves = [], [], []
    settings = dict(revision='mock', model='gpt-realtime-mini', hasKey=real_pdf)
    page.on('pageerror', lambda e: errors.append(str(e)))

    def route(request_route):
        request = request_route.request
        if not request.url.startswith(url + '/'):
            errors.append('Unexpected external request')
            return request_route.abort()
        if request.method == 'POST' and request.url == url + '/':
            body = request.post_data_json
            if body['op'] == 'voiceSettings':
                if body['command'] == 'save':
                    saves.append(body)
                    settings.update(revision='saved', model=body['model'], hasKey=bool(body.get('apiKey')))
                return request_route.fulfill(json={'value': settings})
            if body['op'] == 'voiceConnect':
                offers.append(body)
                return request_route.fulfill(json={'value': {'sdp': 'v=0\r\ns=answer\r\n'}})
            if body['op'] == 'build' and not real_pdf:
                return request_route.fulfill(status=204)
        request_route.continue_()

    page.route('**/*', route)
    page.add_init_script(RTC)
    page.goto(url)
    page.click('.projectOpen')
    page.locator('#auto').uncheck()
    page.wait_for_function("() => document.querySelector('.CodeMirror').CodeMirror.getLine(2) === 'Original'")

    return page, errors, offers, saves


def tool_result(page, call_id):
    page.wait_for_function('id => !!mockVoice.result(id)', arg=call_id, timeout=30000)
    return page.evaluate('id => JSON.parse(mockVoice.result(id))', call_id)


def tool(page, name, args, *, spoken=False):
    if spoken:
        page.evaluate('mockVoice.speak()')
    call_id = page.evaluate('([name,args]) => mockVoice.tool(name, args)', [name, args])
    return tool_result(page, call_id)


def hands_free(page, editor, start):
    def propose(text):
        result = tool(page, 'propose_edit', dict(replacement=text), spoken=True)
        proposal = result['proposal_id']
        assert type(proposal) is int and proposal > 0
        assert page.input_value('#voiceReplacement') == text
        return proposal

    def review(proposal, phrase='确认', *, spoken=True):
        return tool(page, 'review_edit', dict(proposal_id=proposal, phrase=phrase), spoken=spoken)

    def advertised():
        return page.evaluate("""mockVoice.sent.filter(e => e.type === 'session.update')
            .at(-1).session.tools.map(t => t.name)""")

    editor('setSelection({line:2,ch:0}, {line:2,ch:6})')
    page.click('#voiceOpen')
    page.click('#voiceMode')
    assert page.is_checked('#voiceConfirm') and not page.is_checked('#voiceParagraphs')
    start()
    tools = advertised()
    assert 'review_edit' in tools and 'share_paragraph' not in tools
    assert 'error' in tool(page, 'share_paragraph', dict(line=5), spoken=True)
    first = propose('Earlier')
    assert page.is_visible('#voicePrompt')
    # The model's response to its own proposal has no new microphone turn.
    assert 'error' in review(first, spoken=False)
    current = propose('Later')
    assert current != first and tool(page, 'get_status', {})['proposal_id'] == current
    # A stale ID cannot be retried with a different ID in the same response.
    ids = page.evaluate("""calls => {
        mockVoice.speak()
        return mockVoice.respond(calls)
    }""", [['review_edit', dict(proposal_id=i, phrase='确认')] for i in (first, current)])
    assert len(ids) == 2 and all('error' in tool_result(page, i) for i in ids)
    assert 'error' in review(current, '先不要确认')
    page.click('#voiceMute')
    assert 'error' in review(current)
    page.click('#voiceMute')
    assert page.input_value('#voiceReplacement') == 'Later'
    assert 'error' not in review(current, '放弃')
    assert not page.is_visible('#voiceProposal') and editor('getLine(2)') == 'Manual'

    edited = propose('Suggested')
    page.fill('#voiceReplacement', 'Local correction')
    assert not page.is_visible('#voicePrompt')
    assert 'error' in review(edited)
    assert page.input_value('#voiceReplacement') == 'Local correction'
    assert editor('getLine(2)') == 'Manual'
    assert 'Local correction' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.click('#voiceDiscard')

    approved = propose('By voice')
    assert 'error' not in review(approved)
    assert not page.is_visible('#voiceProposal') and editor('getLine(2)') == 'By voice'
    assert page.inner_text('#voiceExcerpt') == 'By voice'
    page.wait_for_function('() => !busy && compiled === revision')
    # This fixture returns 204 even on the first build. CodeMirror did
    # apply the approved change, but no complete PDF exists to reuse.
    page.locator('#voiceBuild.failed', has_text='未能核对当前版本的完整 PDF').wait_for()
    status = tool(page, 'get_status', {})
    assert status['status'] == '编译出错' and status['pages'] == 0, status
    assert status['execution']['stage'] == 'failed' and status['execution']['sourceVerified']
    assert not status['execution'].get('pdfVerified')
    assert 'error' in review(approved)
    editor('undo()')
    assert editor('getLine(2)') == 'Manual'
    page.click('#voiceStop')

    # Swap permissions for the next call and share only the requested paragraph.
    before = editor('getValue()')
    editor(r"replaceRange('\n\nNext paragraph\ncontinued', {line:2,ch:6})")
    editor('setSelection({line:2,ch:0}, {line:2,ch:6})')
    page.click('#voiceShare')
    page.uncheck('#voiceConfirm')
    page.check('#voiceParagraphs')
    start()
    tools = advertised()
    assert 'review_edit' not in tools and 'share_paragraph' in tools
    assert 'error' in tool(page, 'share_paragraph', dict(line=5))
    assert page.inner_text('#voiceExcerpt') == 'Manual'
    text = 'Next paragraph\ncontinued'
    assert tool(page, 'share_paragraph', dict(line=5), spoken=True) == dict(text=text, mode='replace')
    assert editor('getSelection()') == text and page.inner_text('#voiceExcerpt') == text
    assert tool(page, 'read_selection', {}) == dict(text=text, mode='replace')
    assert tool(page, 'share_adjacent_paragraph', dict(direction='previous'), spoken=True)['text'] == 'Manual'
    assert tool(page, 'share_adjacent_paragraph', dict(direction='next'), spoken=True)['text'] == text
    assert 'error' in tool(page, 'share_adjacent_paragraph', dict(direction='next'), spoken=True)
    assert editor('getSelection()') == text
    editor('setCursor({line:2,ch:1})')
    assert 'error' not in tool(page, 'share_paragraph', dict(line=0), spoken=True)
    assert editor('getSelection()') == 'Manual' and page.inner_text('#voiceExcerpt') == 'Manual'
    draft = tool(page, 'propose_edit', dict(replacement='Click only'), spoken=True)
    assert 'error' not in draft and not page.is_visible('#voicePrompt')
    assert 'error' in review(draft.get('proposal_id', 1))
    assert page.is_visible('#voiceProposal') and editor('getLine(2)') == 'Manual'
    assert 'Private' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.click('#voiceDiscard')
    assert 'error' in tool(page, 'end_call', dict(phrase='结束通话'))
    # A successful hangup closes the channel without sending another response.
    page.evaluate("() => { mockVoice.speak(); mockVoice.tool('end_call', {phrase:'结束通话'}) }")
    page.wait_for_function("() => mockVoice.tracks.at(-1).readyState === 'ended'")
    assert not page.is_checked('#voiceParagraphs')
    page.check('#voiceConfirm')
    page.click('#voiceClose')
    editor('undo()')
    assert editor('getValue()') == before
    print('Voice review, fresh speech, opt-out, manual changes and paragraph sharing passed')


def background_writer(page, editor, start):
    # Hold the reply while real voice commands run. Even a server that ignores
    # cancellation must not be able to publish a stale result.
    page.evaluate("""() => {
        const request = api
        window.tasks = []
        window.api = (op, args, upload, signal) => {
            if (op === 'aiSettings') return Promise.resolve({provider:'ollama',
                revision:'reviewed', model:'test-author', baseUrl:'http://localhost:11434'})
            if (op !== 'ai') return request(op,args,upload,signal)
            return new Promise(resolve => tasks.push({args,resolve,signal}))
        }
    }""")
    editor('setSelection({line:2,ch:0}, {line:2,ch:6})')
    page.click('#voiceOpen')
    assert not page.is_checked('#voiceWriter')
    page.check('#voiceWriter')
    page.locator('#voiceWriterInfo', has_text='test-author').wait_for()
    page.locator('#voiceStart:enabled').wait_for()
    start()

    def rewrite(instruction):
        return tool(page, 'rewrite_selection', dict(instruction=instruction))

    assert '已启动' in rewrite('压缩')['status']
    assert '已在' in rewrite('压缩')['status']
    assert page.evaluate('tasks.length') == 1
    sent = page.evaluate('tasks[0].args')
    assert sent['revision'] == 'reviewed' and 'Manual' in sent['prompt'] and 'Private' not in sent['prompt']
    assert tool(page, 'get_status', {})['writing'] == '改稿中'
    assert tool(page, 'go_to_line', {'line': 1}) == {'line': 1, 'status': '已跳转，改稿位置未变。'}
    rewrite('压缩，保留引用')
    assert page.evaluate('tasks[0].signal.aborted')
    page.evaluate("tasks[0].resolve('Stale')")
    assert not page.is_visible('#voiceProposal')
    page.click('#voiceCancelWrite')
    assert page.evaluate('tasks[1].signal.aborted')
    page.evaluate("tasks[1].resolve('Cancelled')")
    assert not page.is_visible('#voiceProposal')
    proposal = rewrite('精简')['proposal_id']
    # Finish the assistant's follow-up. User speech arrives before the writer
    # finishes, while the tool call for that speech arrives after the draft.
    page.evaluate("""() => {
        mockVoice.respond([])
        mockVoice.speak()
        tasks[2].resolve('Writer draft')
    }""")
    page.locator('#voiceApply:enabled').wait_for()
    assert 'error' in tool(page, 'review_edit', dict(proposal_id=proposal, phrase='确认'))
    assert tool(page, 'get_status', {})['proposal_id'] == proposal
    assert page.input_value('#voiceReplacement') == 'Writer draft'
    assert editor('getLine(2)') == 'Manual'
    page.fill('#voiceReplacement', 'Hand edited')
    assert 'error' in rewrite('不要覆盖手动修改')
    assert page.evaluate('tasks.length') == 3
    page.fill('#voiceReplacement', 'Writer draft')
    page.click('#voiceApply')
    assert editor('getLine(2)') == 'Writer draft'
    assert 'error' in tool(page, 'read_selection', {})
    assert 'Writer draft' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.click('#voiceShare')
    rewrite('保留数字')
    editor("replaceRange('Changed', {line:2,ch:0}, {line:2,ch:12})")
    assert page.evaluate('tasks[3].signal.aborted')
    page.evaluate("tasks[3].resolve('Other version')")
    assert not page.is_visible('#voiceProposal')
    editor('setSelection({line:2,ch:0}, {line:2,ch:7})')
    page.click('#voiceShare')
    rewrite('翻译')
    assert '已取消' in tool(page, 'cancel_rewrite', {})['status']
    rewrite('润色')
    page.evaluate("""() => {
        mockVoice.channel.receive({type:'output_audio_buffer.started'})
        mockVoice.channel.receive({type:'input_audio_buffer.speech_started'})
        mockVoice.channel.receive({type:'input_audio_buffer.speech_stopped'})
    }""")
    assert page.evaluate('tasks[5].signal.aborted')
    page.evaluate("tasks[5].resolve('Interrupted draft')")
    assert not page.is_visible('#voiceProposal')
    rewrite('用新的要求精简')
    page.click('#voiceStop')
    assert page.evaluate('tasks[6].signal.aborted')
    assert not page.is_checked('#voiceWriter')
    start()
    assert 'error' in rewrite('未授权')
    assert page.evaluate('tasks.length') == 7
    page.click('#voiceClose')
    print('Non-blocking writer, consent, replacement, cancellation, stale results and approval passed')


def exercise(driver, url, engine):
    browser = getattr(driver, engine).launch()
    page, errors, offers, saves = open_editor(browser, url)

    def editor(expression):
        return page.locator('.CodeMirror').evaluate('el => el.CodeMirror.' + expression)

    def start():
        page.click('#voiceStart')
        page.wait_for_function("""() => mockVoice.channel?.readyState === 'open' &&
            mockVoice.tracks.at(-1)?.enabled &&
            mockVoice.sent.some(e => e.session?.tools?.some(t => t.name === 'propose_edit'))""")
        assert offers[-1]['revision'] == 'saved' and offers[-1]['sdp'].startswith('v=0')
        assert 'apiKey' not in offers[-1]

    def propose(text):
        page.evaluate('text => mockVoice.propose(text)', text)
        page.locator('#voiceProposal').wait_for()
        page.locator('#voiceApply:enabled').wait_for()
        assert page.input_value('#voiceReplacement') == text
        assert 'Private' not in page.evaluate('JSON.stringify(mockVoice.sent)')

    def released():
        page.wait_for_function("""() => mockVoice.channel.readyState === 'closed' &&
            mockVoice.tracks.every(t => t.readyState === 'ended')""")

    editor('setSelection({line:2,ch:0}, {line:2,ch:8})')
    page.click('#voiceOpen')
    page.locator('#voicePanel').wait_for()
    assert page.inner_text('#voiceExcerpt') == 'Original'
    page.click('#voiceSettingsOpen')
    page.locator('#voiceSave:enabled').wait_for()
    assert page.input_value('#voiceModel') == 'gpt-realtime-mini'
    assert page.input_value('#voiceKey') == ''
    page.fill('#voiceKey', 'discard-on-cancel')
    page.click('#voiceCancel')
    page.wait_for_function("() => !document.querySelector('#voiceKey').value")
    assert not saves and page.is_disabled('#voiceStart')
    page.click('#voiceSettingsOpen')
    page.fill('#voiceModel', 'test-voice')
    page.fill('#voiceKey', 'mock-only-key')
    page.click('#voiceSave')
    page.locator('#voiceDestination', has_text='test-voice').wait_for()
    assert len(saves) == 1 and saves[0]['apiKey'] == 'mock-only-key'
    assert page.input_value('#voiceKey') == ''
    assert not offers and page.evaluate('mockVoice.tracks.length') == 0
    start()
    page.click('#voiceMute')
    assert not page.evaluate('mockVoice.tracks[0].enabled')
    page.click('#voiceMute')
    assert page.evaluate('mockVoice.tracks[0].enabled')
    assert tool(page, 'go_to_line', {'line': 5})['line'] == 5
    assert editor('getCursor().line') == 4
    assert tool(page, 'read_selection', {}) == dict(text='Original', mode='replace')
    assert 'mock-only-key' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.evaluate("mockVoice.propose('Interrupted', true)")
    assert not page.is_visible('#voiceProposal')
    propose('Draft')
    assert editor('getLine(2)') == 'Original'
    page.set_viewport_size(dict(width=640, height=550))
    assert page.locator('#voicePanel').evaluate("""panel => {
        const box = panel.getBoundingClientRect()
        return panel.scrollWidth <= panel.clientWidth + 1 && box.left >= -1 && box.top >= -1 &&
            box.right <= innerWidth + 1 && box.bottom <= innerHeight + 1
    }""")
    page.fill('#voiceReplacement', 'Accepted')
    page.click('#voiceApply')
    assert editor('getLine(2)') == 'Accepted'

    editor('setSelection({line:2,ch:0}, {line:2,ch:8})')
    assert 'error' in tool(page, 'read_selection', {})
    assert 'Accepted' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.click('#voiceShare')
    propose('Rejected')
    page.click('#voiceDiscard')
    assert editor('getLine(2)') == 'Accepted'
    propose('Stale')
    editor("replaceRange('Manual', {line:2,ch:0}, {line:2,ch:8})")
    page.locator('#voiceProposal').wait_for(state='hidden')
    assert editor('getLine(2)') == 'Manual'
    editor('setSelection({line:2,ch:0}, {line:2,ch:6})')
    page.click('#voiceShare')
    assert 'Manual' in page.evaluate('JSON.stringify(mockVoice.sent)')
    assert 'Private' not in page.evaluate('JSON.stringify(mockVoice.sent)')
    page.click('#voiceStop')
    released()
    editor('setCursor({line:2,ch:6})')
    page.click('#voiceShare')
    start()
    assert tool(page, 'read_selection', {}) == dict(text='', mode='insert')
    propose(' $x^2$')
    page.click('#voiceApply')
    assert editor('getLine(2)') == 'Manual $x^2$'
    editor('undo()')
    assert editor('getLine(2)') == 'Manual'
    page.click('#voiceClose')
    released()
    assert len(offers) == 2 and all('Private' not in str(offer) for offer in offers)
    hands_free(page, editor, start)
    released()
    background_writer(page, editor, start)
    assert not errors, errors
    browser.close()
    print(engine, 'voice consent, mute, proposal review, stale edit, small window and disconnect passed')


def exercise_pages(driver, url, engine):
    browser = getattr(driver, engine).launch()
    page, errors, offers, _ = open_editor(browser, url, real_pdf=True)
    page.locator('#pages [data-page-number="1"] canvas[data-state=ready]').wait_for(timeout=30000)
    before = page.locator('#pages').get_attribute('data-document-id')
    page.locator('.CodeMirror').evaluate("el => el.CodeMirror.replaceRange('New ', {line:2,ch:0})")
    page.click('#voiceOpen')
    page.click('#voiceMode')
    page.click('#voiceStart')
    page.locator('#voiceMute').wait_for()
    result = tool(page, 'compile_and_show', {'page': 2})
    assert result == dict(status='编译成功', pages=2, page=2), result
    assert page.locator('#pages').get_attribute('data-document-id') != before
    assert page.evaluate("preview.proofPage()") == 2
    assert tool(page, 'show_page', {'page': 1})['page'] == 1
    assert tool(page, 'compile_and_show', {'page': 2})['page'] == 2
    assert page.evaluate("preview.proofPage()") == 2
    assert 'error' in tool(page, 'compile_and_show', {'page': 3})
    page.locator('#pages [data-page-number="2"] canvas[data-state=ready]').wait_for()
    image = page.locator('img#voicePageImage')
    sent = """() => mockVoice.sent.flatMap(e => e.item?.content || [])
        .filter(c => c.type === 'input_image')"""

    def inspect():
        page.click('#voiceInspect')
        image.wait_for()
        page.wait_for_function("() => document.querySelector('#voicePageImage').naturalWidth > 0")
        # Only the second page has a large solid rectangle.
        assert image.evaluate("""el => {
            const c = document.createElement('canvas')
            c.width = c.height = 64
            const ctx = c.getContext('2d')
            ctx.drawImage(el,0,0,64,64)
            const rgba = ctx.getImageData(0,0,64,64).data
            return rgba.filter((value, i) => i%4 === 0 && value < 32).length > 160
        }""")

    inspect()
    assert not page.evaluate(sent)
    preview = image.get_attribute('src')
    assert preview.startswith('data:image/')
    page.click('#voiceSendPage')
    images = page.evaluate(sent)
    assert len(images) == 1 and images[0]['image_url'] == preview
    inspect()
    page.locator('.CodeMirror').evaluate("el => el.CodeMirror.replaceRange('Changed ', {line:2,ch:0})")
    image.wait_for(state='hidden')
    page.locator('#voiceSendPage').evaluate('button => button.click()')
    assert page.evaluate(sent) == images
    page.click('#voiceStop')
    assert len(offers) == 1 and not errors, errors
    # Let the real build finish after interrupt. Its scheduled page jump must
    # not take the reader away from the current page.
    page.click('#voiceShare')
    page.click('#voiceStart')
    page.locator('#voiceMute').wait_for()
    page.evaluate("""() => {
        mockVoice.tool('compile_and_show', {page:1})
        document.querySelector('#voiceInterrupt').click()
    }""")
    page.wait_for_function('() => !busy && compiled === revision', timeout=30000)
    assert page.evaluate('preview.proofPage()') == 2
    page.evaluate(r"cm.replaceRange('\\UnknownVoiceControl ',{line:2,ch:0})")
    result = tool(page, 'compile_and_show', {'page': 1})
    assert result['status'] == '编译出错' and 'page' not in result, result
    assert page.evaluate('preview.proofPage()') == 2
    page.click('#voiceStop')
    assert not errors, errors
    browser.close()
    print(engine, 'voice compile, second-page preview, explicit sharing and stale image rejection passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\n'
                                       'Original\n\\end{document}\n% Private\n')
        engine = sys.argv[1] if len(sys.argv) > 1 else 'chromium'
        with local_editor(root) as url:
            exercise(driver, url, engine)
        if engine_path().is_file():
            pages = root / 'pages'
            article = pages / 'papers' / 'Two pages'
            article.mkdir(parents=True)
            (article/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\n'
                                            'Original\n\\newpage\n\\rule{9cm}{8cm}\n\\end{document}\n')
            with local_editor(pages) as url:
                exercise_pages(driver, url, engine)
