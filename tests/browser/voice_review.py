"""Hands-free editing with a real worklet and TeX, synthetic audio and tool calls."""
from pathlib import Path
import shutil
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from minicpm import MOCK, local_editor
from backend import voice_asr


ROOT = Path(__file__).resolve().parents[2]
# A controlled tone exercises microphone onset detection, never a real mic.
CONTROLLED = MOCK.replace('node.connect(output)', '''
  mock.gain = ctx.createGain()
  mock.gain.gain.value = 0
  node.connect(mock.gain)
  mock.gain.connect(output)
''')
PDF_TEXT = r"""async () => {
    const pg = await preview.doc.getPage(1)
    return (await pg.getTextContent()).items.map(i => i.str).join('').replace(/\s+/g,'')
}"""


def speech(page):
    # Only the worklet and transport can supply the speech marker.
    page.evaluate("""() => {
        const m = mockMini
        m.start = m.frames().length
        m.gain.gain.setValueAtTime(.15, m.context.currentTime)
        // Allow for the 180 ms VAD onset during narration and a reset at the echo tail.
        m.gain.gain.setValueAtTime(0, m.context.currentTime + .35)
    }""")
    page.wait_for_function('() => mockMini.frames().slice(mockMini.start).some(e => !e.silent)')
    page.wait_for_function('() => mockMini.frames().at(-1).silent')


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('request', lambda r: None if r.url.startswith(url + '/') else errors.append('external request'))
    page.set_default_timeout(10000)
    page.add_init_script(CONTROLLED)
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    page.wait_for_function("() => cm.getLine(10)?.includes('x^2')")
    if not page.evaluate('() => busy || preview.numPages > 0'):
        page.click('#compile')
    page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=60000)
    page.wait_for_function('() => !busy && compiled === revision')
    before = page.evaluate('cm.getValue()')
    assert 'f(x)=x2' in page.evaluate(PDF_TEXT)
    page.evaluate('cm.setSelection({line:10,ch:2},{line:10,ch:12})')
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.fill('#voiceKey', 'offline-FAKE')
    page.click('#voiceSave')
    assert page.is_checked('#voiceConfirm') and not page.is_checked('#voiceParagraphs')
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("""() => {
        const m = mockMini, original = api
        m.ready = true
        m.receive({type:'session.created'})
        m.builds = 0
        // Pause the first compile so we can prove voice operations return
        // even on a slow machine. No changes to TeX, PDF.js or editor logic.
        window.api = async (op, ...args) => {
            if (op === 'build' && ++m.builds === 1)
                await new Promise(resolve => { m.release = resolve })
            return original(op, ...args)
        }
    }""")

    def tool(name, **args):
        return page.evaluate("""async ([name, args]) => {
            const m = mockMini, id = crypto.randomUUID()
            const start = performance.now()
            m.tool(id, name, args)
            // Approval can include asynchronous transcript and source checks.
            // Wait for this call's receipt, independently of the blocked build.
            while (!m.results(id).length && performance.now() - start < 4000)
                await new Promise(resolve => setTimeout(resolve, 5))
            if (!m.results(id).length) throw Error('No tool receipt for '+name)
            const result = m.results(id)[0]
            if (name === 'review_edit') m.elapsed = performance.now() - start
            return JSON.parse(result.content)
        }""", [name, args])

    def approve(ticket, phrase='确认'):
        return tool('review_edit', proposal_id=ticket, phrase=phrase)

    assert tool('read_selection')['text'] == 'f(x) = x^2'
    old = tool('propose_edit', replacement='f(x) = x^3')['proposal_id']
    ticket = tool('propose_edit', replacement='f(x) = x^4')['proposal_id']
    assert old != ticket and page.is_visible('#voicePrompt')
    assert 'error' in approve(ticket)  # no input
    page.evaluate("mockMini.receive({type:'response.spoken.delta',steps:[{kind:'text',text:'确认'}]})")
    assert 'error' in approve(ticket)  # assistant transcript
    page.evaluate("mockMini.receive({type:'response.spoken.end',reason:'listen'})")
    speech(page)
    assert 'error' in approve(old) and 'error' in approve(ticket)  # stale then retry without new speech
    speech(page)
    assert 'error' in approve(ticket, '先不要确认')
    assert 'error' in approve(ticket)
    speech(page)
    page.click('#voiceInterrupt')
    assert 'error' in approve(ticket)
    assert page.evaluate('cm.getValue()') == before
    assert page.evaluate('mockMini.builds') == 0
    speech(page)
    assert '已应用' in approve(ticket)['status']
    print('Synthetic tool receipt to local apply and reply (ms)', page.evaluate('mockMini.elapsed'))
    assert page.evaluate('cm.getValue()') == before.replace('x^2', 'x^4')
    assert not page.is_visible('#voiceProposal')
    page.wait_for_function('() => !!mockMini.release')
    assert 'error' in approve(ticket)
    assert tool('get_status')['status'] == '编译中'
    assert tool('show_page', page=2)['page'] == 2
    assert page.evaluate('mockMini.tracks[0].enabled')
    page.evaluate('mockMini.release()')
    page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    page.locator('#voiceBuild', has_text='编译成功').wait_for()
    assert 'f(x)=x4' in page.evaluate(PDF_TEXT)
    assert page.evaluate('mockMini.builds') == 1
    assert tool('read_selection')['text'] == 'f(x) = x^4'

    page.check('#auto')
    page.wait_for_function('() => !busy')
    baseline = page.evaluate('mockMini.builds')
    ticket = tool('propose_edit', replacement='f(x) = x^5')['proposal_id']
    speech(page)
    assert '已应用' in approve(ticket)['status']
    page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    assert 'f(x)=x5' in page.evaluate(PDF_TEXT)
    assert page.evaluate('mockMini.builds') == baseline + 1

    # Keep the last good PDF and the editable target if TeX fails, then fix
    # that exact range during the same call.
    ticket = tool('propose_edit', replacement=r'f(x) = \UnknownVoiceCommand')['proposal_id']
    speech(page)
    assert '已应用' in approve(ticket)['status']
    page.wait_for_function('() => !busy && !$("errors").hidden', timeout=60000)
    page.locator('#voiceBuild.failed').wait_for()
    assert tool('get_status')['status'] == '编译出错'
    assert 'f(x)=x5' in page.evaluate(PDF_TEXT)
    ticket = tool('propose_edit', replacement='f(x) = x^6')['proposal_id']
    speech(page)
    assert '已应用' in approve(ticket)['status']
    page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    assert 'f(x)=x6' in page.evaluate(PDF_TEXT)
    assert not page.is_visible('#voiceBuild.failed')

    # A pending diff survives disconnect for manual review only.
    ticket = tool('propose_edit', replacement='f(x) = x^7')['proposal_id']
    page.click('#voiceStop')
    assert page.is_visible('#voiceProposal') and not page.is_visible('#voicePrompt')
    page.evaluate("() => { mockMini.context.close(); mockMini.ready=false; mockMini.events=[] }")
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("() => { mockMini.ready=true; mockMini.receive({type:'session.created'}) }")
    speech(page)
    assert 'error' in approve(ticket)
    assert tool('read_selection')['text'] == 'f(x) = x^6'
    assert 'error' in tool('end_call',phrase='结束')  # no new speech after the stale approval
    speech(page)
    page.evaluate("mockMini.tool('hangup', 'end_call', {phrase:'结束'})")
    page.wait_for_function("() => mockMini.tracks[0].readyState === 'ended' && mockMini.socket.readyState === 3")
    assert not errors, errors
    print('MiniCPM hands-free review, stale rejection, TeX failure/recovery, PDF and hangup passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        shutil.copyfile(ROOT / 'tools/demo/sample.tex', sample / 'main.tex')
        shutil.copyfile(ROOT / 'tools/demo/note.sty', sample / 'note.sty')
        # These controlled sine bursts carry no words. Exercise the provider
        # approval path without running a locally installed Whisper on tones.
        # voice_harness.py covers contradictory local transcripts separately.
        with patch.object(voice_asr, 'status', return_value={'available': False}), \
                local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url)
