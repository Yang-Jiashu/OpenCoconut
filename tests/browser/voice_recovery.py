"""Simulated ModelBest tool calls, real mic worklet, CodeMirror, TeX and PDF.js."""
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from voice_review import CONTROLLED, PDF_TEXT, local_editor, speech
from backend import voice_asr


PAPER = r"""\documentclass{article}
\begin{document}
Head $f(x) = x^2$ Tail.
\newpage
Unchanged second page.
\end{document}
"""


def commands(page):
    def tool(name, **args):
        call_id = page.evaluate("""([name,args]) => {
            const id = crypto.randomUUID()
            mockMini.tool(id,name,args)
            return id
        }""", [name, args])
        page.wait_for_function('id => mockMini.results(id).length', arg=call_id)
        return page.evaluate('id => JSON.parse(mockMini.results(id)[0].content)', call_id)

    def command(name, **args):
        speech(page)
        result = tool(name, **args)
        assert 'error' not in result, result
        return result

    return tool, command


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url + '/') else r.abort())
    page.set_default_timeout(10000)
    page.add_init_script(CONTROLLED)
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    page.wait_for_function("() => cm.getLine(2)?.includes('x^2')")
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')

    def verify(source, formula):
        assert page.evaluate('cm.getValue()') == source
        page.wait_for_function("""() => !busy && compiled === revision && preview.numPages === 2 &&
            document.querySelector('#pages [data-page-number="1"] canvas[data-state=ready]')
                ?.dataset.documentId === document.getElementById('pages').dataset.documentId""", timeout=30000)
        assert 'Head' + formula + 'Tail.' in page.evaluate(PDF_TEXT)

    tool, command = commands(page)

    def select(text):
        page.evaluate("""text => {
            const i = cm.getValue().indexOf(text)
            if (i < 0) throw Error('Missing test selection')
            cm.setSelection(cm.posFromIndex(i), cm.posFromIndex(i + text.length))
        }""", text)

    verify(PAPER, 'f(x)=x2')
    old, new = '$f(x) = x^2$', '$f(x) = x^3$'
    revised = PAPER.replace(old, new)
    select(old)
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.fill('#voiceKey', 'offline-FAKE')
    page.click('#voiceSave')
    assert page.is_checked('#voiceConfirm')
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("() => {mockMini.ready = true; mockMini.receive({type:'session.created'})}")
    assert tool('read_selection')['text'] == old
    ticket = tool('propose_edit', replacement=new)['proposal_id']
    command('review_edit', proposal_id=ticket, phrase='确认')
    verify(revised, 'f(x)=x3')
    assert page.is_enabled('#voiceUndo') and page.is_disabled('#voiceRedo')

    # A new tool id, repeated request or reworded refusal cannot reuse a turn.
    assert 'error' in tool('history_edit', phrase='回退')
    speech(page)
    assert 'error' in tool('history_edit', phrase='不要撤销')
    assert 'error' in tool('history_edit', phrase='撤销')
    verify(revised, 'f(x)=x3')

    # Undo while reviewing should only dismiss the proposal.
    tool('propose_edit', replacement='$f(x) = x^4$')
    assert page.is_visible('#voiceProposal')
    command('history_edit', phrase='回退')
    assert not page.is_visible('#voiceProposal')
    assert 'error' in tool('history_edit', phrase='回退')
    verify(revised, 'f(x)=x3')
    command('history_edit', phrase='回退')
    verify(PAPER, 'f(x)=x2')
    assert page.is_disabled('#voiceUndo') and page.is_enabled('#voiceRedo')
    assert 'error' in tool('history_edit', phrase='重做')
    command('history_edit', phrase='重做')
    verify(revised, 'f(x)=x3')

    # Deletion requires a dedicated preview and separate confirmation.
    select(new)
    page.click('#voiceShare')
    assert tool('read_selection')['text'] == new
    assert 'error' in tool('propose_edit', replacement='')
    assert not page.is_visible('#voiceProposal')
    ticket = command('propose_delete', query='选区')['proposal_id']
    assert page.is_visible('#voiceProposal') and new in page.inner_text('#voiceDiff')
    assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
    verify(revised, 'f(x)=x3')
    command('review_edit', proposal_id=ticket, phrase='确认')
    verify(PAPER.replace(old, ''), '')
    command('history_edit', phrase='撤销')
    verify(revised, 'f(x)=x3')
    select('')
    page.click('#voiceShare')
    speech(page)
    assert 'error' in tool('propose_delete', query='选区')
    assert not page.is_visible('#voiceProposal')

    # A manual edit invalidates both stacks, even outside the previous range.
    assert page.is_enabled('#voiceUndo') and page.is_enabled('#voiceRedo')
    page.evaluate('() => { cm.setCursor({line:2,ch:0}); cm.focus() }')
    page.keyboard.type('M')
    manual = revised.replace('Head', 'MHead')
    page.wait_for_function('text => cm.getValue() === text', arg=manual)
    assert page.is_disabled('#voiceUndo') and page.is_disabled('#voiceRedo')
    for phrase in ('撤销', '重做'):
        speech(page)
        assert 'error' in tool('history_edit', phrase=phrase)
        assert page.evaluate('cm.getValue()') == manual
    page.click('#voiceStop')
    assert not errors, errors
    print('Voice undo, redo, reviewed deletion, manual invalidation and real PDF checks passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample / 'main.tex').write_text(PAPER, encoding='utf8')
        # The worklet receives a sine wave. Only the fake provider supplies words.
        with patch.object(voice_asr, 'status', return_value={'available': False}), \
                local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url)
