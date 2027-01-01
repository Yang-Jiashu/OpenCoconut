"""PDF questions and edits in ordinary, grounded and private voice sessions."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_guard import INIT
from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech


PAPER = r"""\documentclass{article}
\title{Winter Sensors}
\author{Sample Lab}
\date{}
\begin{document}
\maketitle
Field measurements remain unchanged.
\end{document}
"""
REVISED = PAPER.replace('Winter Sensors', 'Coastal Drift')


def setup(p, *, automatic=True, guarded=False):
    # Use a controlled audio track for VAD. Keep local recognition
    # silent unless a test explicitly provides a transcript.
    p.evaluate("""() => {
        const original = api
        window.trials = []
        window.cues = []
        window.api = async (op,args,...rest) => {
            if (op === 'voiceAsrStatus') return {available:true}
            if (op === 'voiceTranscribe') {
                if (!args.audio.length) throw Error('empty mic input')
                return {text:cues.shift() || ''}
            }
            if (op === 'ai') throw Error('unexpected writer')
            const value = await original(op,args,...rest)
            if (op === 'voiceCheck') trials.push({text:args.text,ok:value.ok})
            return value
        }
    }""")
    if automatic:
        p.check('#voiceAutoContext')
    if guarded:
        p.check('#voiceGrounding')
        p.wait_for_function("() => !$('voiceStart').disabled")
        assert p.is_checked('#voiceLocalASR') and not p.is_checked('#voiceReason')
    assert p.is_checked('#voiceConfirm')
    assert p.is_checked('#voiceAutoContext') == automatic
    assert p.is_checked('#voiceGrounding') == guarded
    assert not p.is_checked('#voiceParagraphs') and not p.is_checked('#voiceWriter')


def handoff(page, url, main):
    tool, command = start(page, url, configure_writer=setup)
    page.evaluate('window.startSocket = mockMini.socket')
    if page.evaluate('!busy && !preview.numPages'):
        page.click('#compile')

    def verify(expected, previous=None):
        page.wait_for_function("""previous => {
            const root = $('pages'), id = root.dataset.documentId
            const canvas = root.querySelector('canvas[data-state=ready]')
            return !busy && !dirty && !saving && compiled === revision && $('errors').hidden &&
                preview.numPages === 1 && canvas?.dataset.documentId === id && id && id !== previous
        }""", arg=previous, timeout=60000)
        assert page.evaluate('cm.getValue()') == expected
        assert main.read_text(encoding='utf8') == expected
        visible = page.evaluate(PDF_TEXT)
        assert ('WinterSensors' in visible) == (expected == PAPER), visible
        assert ('CoastalDrift' in visible) == (expected == REVISED), visible
        assert 'Fieldmeasurementsremainunchanged.' in visible
        assert page.evaluate('mockMini.socket === startSocket && startSocket.readyState === 1')
        return page.evaluate("$('pages').dataset.documentId")

    def review(number):
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.evaluate('trials') == [dict(text=REVISED, ok=True)] * number
        ticket = tool('get_status')['proposal_id']
        assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)
        assert verify(PAPER) == before
        return ticket

    before = verify(PAPER)
    command('explain_paper', target='第一页', question='给第一页截图')
    page.wait_for_function("""() => window.shot = mockMini.events.find(
        e => e.type === 'input.standalone_event' && e.content.includes('看图任务 request='))""")
    token = page.evaluate('shot.content.match(/request=([0-9a-f]+)/)[1]')
    assert 'error' not in tool('report_visual', request=token, certain=True,
                               observation='标题是 Winter Sensors。', evidence='上方可见 Winter Sensors。')

    # A smaller voice model may carry the previous tool into an edit turn.
    # The question mark is politeness, not a request for an explanation.
    command('explain_paper', target='论文标题', question='能帮我把论文标题改成 Coastal Drift 吗？')
    ticket = review(1)
    command('review_edit', phrase='确认', proposal_id=ticket)
    after = verify(REVISED, before)
    command('history_edit', phrase='回退')
    before = verify(PAPER, after)
    for question in ('这个标题是什么意思？', '不要把论文标题改成 Coastal Drift。'):
        speech(page)
        tool('explain_paper', target='论文标题', question=question)
        assert not page.is_visible('#voiceProposal') and not page.is_visible('#voiceWriting')
        assert not tool('get_status').get('proposal_id')
        assert verify(PAPER) == before
    assert page.evaluate('trials.length') == 1

    # Enter in the panel and a local transcript with no remote tool call
    # both need the same trial, review and separate approval boundary.
    request = '把论文标题改成 Coastal Drift'
    page.evaluate("cues.push('帮我认识一下摘要')")
    speech(page)
    page.click('#voiceCorrect')
    assert page.input_value('#voiceQuestion') == '帮我认识一下摘要'
    assert page.evaluate('trials.length') == 1
    page.fill('#voiceQuestion', request)
    page.locator('#voiceQuestion').press('Enter')
    command('review_edit', phrase='放弃', proposal_id=review(2))
    assert verify(PAPER) == before
    page.evaluate('request => cues.push(request)', request)
    speech(page)
    ticket = review(3)
    assert page.evaluate('!cues.length')
    duplicate = tool('paper_task', target='论文标题', instruction='改成 Coastal Drift')
    assert 'error' not in duplicate and page.evaluate('trials.length') == 3, duplicate
    assert tool('get_status')['proposal_id'] == ticket
    command('review_edit', phrase='确认', proposal_id=ticket)
    verify(REVISED, before)
    print('PDF inspection, misrouted, typed and local title edits, recompile and undo passed')


def guarded(page, url, main):
    page.add_init_script(INIT)
    original = main.read_text(encoding='utf8')
    tool, _ = start(page, url, configure_writer=lambda p: setup(p, guarded=True))

    def discard(title):
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.input_value('#voiceReplacement') == title
        assert page.evaluate('cm.getValue()') == main.read_text(encoding='utf8') == original
        page.click('#voiceDiscard')
        assert not page.is_visible('#voiceProposal')
        assert page.evaluate('cm.getValue()') == main.read_text(encoding='utf8') == original

    # A typed rewrite has no microphone turn. Pass the exact authorized
    # passage to the call and accept a single model draft for local checking.
    page.fill('#voiceQuestion', '帮我润色一下标题')
    page.click('#voiceAsk button')
    page.wait_for_function("""() => window.draft = mockMini.events.find(
        e => e.type === 'input.standalone_event' && e.content.includes('propose_edit'))""")
    data = page.evaluate("JSON.parse(draft.content.slice(draft.content.indexOf('{')))")
    assert data['selection'] == 'Wind Pressure' and '润色' in data['instruction'], data
    prompt = page.evaluate('draft.content')
    assert 'Sample Lab' not in prompt and 'Field measurements' not in prompt
    assert 'error' not in tool('propose_edit', replacement='Wind Pressure Analysis')
    discard('Wind Pressure Analysis')
    assert 'error' in tool('propose_edit', replacement='An unsolicited second draft')

    # ASR and a lagging model tool refer to one microphone turn. They
    # must produce only one additional trial and one review proposal.
    page.evaluate("cues.push('把论文标题改成 Coastal Drift')")
    speech(page)
    result = tool('paper_task', target='论文标题', instruction='改成 Coastal Drift')
    assert 'error' not in result, result
    assert page.evaluate('!cues.length')
    assert '把论文标题改成 Coastal Drift' in page.text_content('#voiceHeard')
    discard('Coastal Drift')
    assert page.evaluate('trials') == [
        dict(text=original.replace('Wind Pressure', title), ok=True)
        for title in ('Wind Pressure Analysis', 'Coastal Drift')]
    print('Guarded draft handoff, discard and duplicate tool suppression passed')


def private(page, url, main):
    original = main.read_text(encoding='utf8')
    tool, command = start(page, url, configure_writer=lambda p: setup(p, automatic=False))
    result = command('paper_task', target='论文标题', instruction='改成 Coastal Drift')
    assert 'text' not in result and 'Private Estuary' not in str(result)
    page.locator('#voiceProposal').wait_for(timeout=60000)
    assert page.input_value('#voiceReplacement') == 'Coastal Drift'
    expected = original.replace('Private Estuary', 'Coastal Drift')
    assert page.evaluate('trials') == [dict(text=expected, ok=True)]
    assert 'error' in tool('read_selection')
    ticket = tool('get_status')['proposal_id']
    command('review_edit', phrase='放弃', proposal_id=ticket)
    assert not page.is_visible('#voiceProposal')
    assert 'error' in tool('read_selection')
    assert page.evaluate("!JSON.stringify(mockMini.events).includes('Private Estuary')")
    assert page.evaluate('cm.getValue()') == main.read_text(encoding='utf8') == original
    print('Private local edit with sharing off passed')


def run(browser, scenario, title):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        main = root/'papers'/'Handoff'/'main.tex'
        main.parent.mkdir(parents=True)
        main.write_text(PAPER.replace('Winter Sensors', title), encoding='utf8')
        with local_editor(root) as url:
            page = browser.new_page(viewport=dict(width=1400, height=900))
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.set_default_timeout(15000)
            try:
                scenario(page, url, main)
                page.click('#voiceStop')
                assert not errors, errors
            finally:
                page.close()


if __name__ == '__main__':
    with sync_playwright() as driver, driver.chromium.launch(
            args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
        run(browser, handoff, 'Winter Sensors')
        run(browser, guarded, 'Wind Pressure')
        run(browser, private, 'Private Estuary')
