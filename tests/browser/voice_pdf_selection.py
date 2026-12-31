"""Real PDF.js selection, source mapping and compilation. Offline voice tools."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import local_editor, PDF_TEXT, speech


MAIN = r"""\documentclass{article}
\begin{document}
We tested seven sensors in a cold room.

Repeat this sentence.
\newpage
\input{results}
\end{document}
"""
RESULTS = """The three sensors had precise readings.

Repeat this sentence.
"""


def highlight(page, text):
    page.wait_for_function("""text => {
        const slot = preview.active.get($('pages').children[0])
        return slot?.layer && [...slot.layer.querySelectorAll('span')].some(s=>s.textContent.includes(text))
    }""", arg=text)
    page.evaluate("""text => {
        const layer = preview.active.get($('pages').children[0]).layer
        const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT)
        while (walker.nextNode()) {
            const node = walker.currentNode, index = node.textContent.indexOf(text)
            if (index<0) continue
            const range = document.createRange()
            range.setStart(node,index)
            range.setEnd(node,index+text.length)
            window.getSelection().removeAllRanges()
            window.getSelection().addRange(range)
            return
        }
        throw Error('text not found')
    }""", text)
    page.locator('#voicePDFTarget').wait_for()
    assert page.inner_text('#voicePDFText') == text


def exercise(browser, url):
    page = browser.new_page(viewport=dict(width=1520, height=890))
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, configure_writer=lambda p: p.check('#voiceAutoContext'))
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2', timeout=60000)
    highlight(page, 'seven sensors')
    assert 'error' in tool('read_selection')
    reply = command('explain_paper', target='选区', question='我选中这段是什么意思？')
    assert [s['text'] for s in reply['evidence']] == ['seven sensors'], reply
    assert 'PDF 第 1 页' in reply['scope']
    assert 'error' in tool('propose_edit', replacement='unrequested')
    assert page.is_visible('#voicePDFTarget')
    # The same selection can be used as text and then as a tight image crop.
    command('explain_paper', target='PDF选区', question='选中这句的文字是什么颜色？')
    page.wait_for_function("""() => {
        const img = $('voiceVisualImage')
        return img.naturalHeight && img.naturalWidth>img.naturalHeight &&
            mockMini.events.some(e=>e.type==='input.standalone_event' && e.content.includes('看图任务 request='))
    }""")
    assert page.is_visible('#voicePDFTarget')
    page.click('#voicePDFJump')
    page.wait_for_function("cm.getSelection()==='seven sensors'")
    assert not page.is_visible('#voicePDFTarget')

    highlight(page, 'Repeat this sentence.')
    speech(page)
    refused = tool('propose_delete', query='PDF选区')
    assert '多次' in refused['error'], refused
    assert not page.is_visible('#voiceProposal')
    highlight(page, 'seven sensors')
    ticket = command('propose_delete', query='选区')['proposal_id']
    assert page.evaluate('cm.getSelection()') == 'seven sensors'
    assert page.evaluate('cm.getValue()') == MAIN
    command('review_edit', proposal_id=ticket, phrase='确认')
    page.wait_for_function("!busy && compiled===revision && !cm.getValue().includes('seven sensors')", timeout=60000)
    assert 'sevensensors' not in page.evaluate(PDF_TEXT)
    command('history_edit', phrase='回退')
    page.wait_for_function("!busy && compiled===revision && cm.getValue().includes('seven sensors')", timeout=60000)
    assert page.evaluate('cm.getValue()') == MAIN
    assert 'sevensensors' in page.evaluate(PDF_TEXT)
    # Leaving an earlier PDF selection must not abort the new page request.
    highlight(page, 'seven sensors')
    reply = command('explain_paper', target='第二页', question='第二页讲了什么？')
    assert 'precise readings' in str(reply.get('evidence')), reply
    page.locator('#voicePDFTarget').wait_for(state='hidden')
    assert 'PDF 第 2 页' in page.inner_text('#voiceVisualTitle')
    # Address the other page without selecting text or opening its source.
    reply = command('paper_task', target='第二页第一段', instruction='删除')
    assert page.evaluate('file') == 'results.tex', reply
    assert page.evaluate('cm.getSelection()') == RESULTS.splitlines()[0], reply
    command('review_edit', proposal_id=reply['proposal_id'], phrase='放弃')
    assert page.evaluate('cm.getValue()') == RESULTS
    page.click('#voiceStop')
    assert not errors, errors
    page.close()
    print('PDF selection, repeated text, confirmation, undo and cross-file page paragraph passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        project = root/'papers'/'PDF'
        project.mkdir(parents=True)
        (project/'main.tex').write_text(MAIN, encoding='utf8')
        (project/'results.tex').write_text(RESULTS, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser, url)
