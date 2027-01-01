"""Offline document agent integration with real source retrieval, TeX and PDF.js.

The microphone, ASR, MiniCPM events and writing model are simulated. Supply
--archive with a trusted Llama 3 ZIP for a cross-file check on the 93-page copy.
"""
import argparse
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from voice_location import local_editor, speech, start
from voice_guard import INIT as PLAYBACK
from voice_page_objects import fixture
from backend import ai_models, modelbest, voice, voice_asr


ABSTRACT = 'The study used 37 samples.'
METHOD = 'We collected 37 samples.'
RESULTS = 'We analyzed 42 samples.'
QUESTION = '对比方法和实验，报告的样本数一致吗？'
FOLLOWUP = '这两个数字分别来自哪里？'
PROVIDER = '实验中一共分析了多少个样本？'
READ_ONLY = '只对比刚才这两处，别修改任何内容。'
REVISION = '请对比方法和实验中的样本数，如果不一致，请以实验为准，分别修改方法和摘要。'
REPORT = '请对比摘要和引言，最大模型的参数量和上下文窗口是否一致？'
REPORT_CHANGE = '请保留刚才对比中的数字，只把摘要里的 called Llama 3 改成 named Llama 3。'
OLD, NEW = 'called Llama 3', 'named Llama 3'


def sample(root):
    folder = root/'papers'/'Sample'
    (folder/'sections').mkdir(parents=True)
    (folder/'main.tex').write_text(r"""\documentclass{article}
\begin{document}
\begin{abstract}
""" + ABSTRACT + r"""
\end{abstract}
\input{sections/method}
\clearpage
\input{sections/results}
\end{document}
""", encoding='utf8')
    (folder/'sections/method.tex').write_text('\\section{Method}\n'+METHOD+'\n', encoding='utf8')
    (folder/'sections/results.tex').write_text('\\section{Results}\n'+RESULTS+'\n', encoding='utf8')
    (folder/'unused.tex').write_text('PRIVATE_UNRELATED_DRAFT\n', encoding='utf8')
    return folder


def writer(payload):
    """Require real retrieved passages and use only their returned IDs."""
    goal, sources = payload['goal'], payload['sources']
    assert goal in (QUESTION, FOLLOWUP, PROVIDER, READ_ONLY, REVISION, REPORT, REPORT_CHANGE), goal
    assert payload['mode'] == ('edit' if goal in (REVISION, REPORT_CHANGE) else 'ask')
    expected = {FOLLOWUP: ['Method', 'Results'], READ_ONLY: ['Method', 'Results'],
                REPORT_CHANGE: ['摘要', 'Introduction']}
    assert payload['memory'] == [dict(kind='section', query=name) for name in expected.get(goal, [])]
    if not sources:
        if goal in (REPORT, REPORT_CHANGE):
            names = ['摘要', 'Introduction']
        elif goal == PROVIDER:
            names = ['Results']
        else:
            names = ['Method', 'Results'] + (['摘要'] if goal == REVISION else [])
        return dict(action='lookup', queries=[dict(kind='section', query=name) for name in names])

    assert all(set(item) == {'id', 'heading', 'text', 'editable'} for item in sources)
    citations, steps = [], []

    def cite(quote, instruction=None, replacement=None):
        source = next((s for s in sources if quote in s['text']), None)
        assert source, (quote, [s['heading'] for s in sources])
        ref = source['id']
        assert all(c['id'] != ref for c in citations)
        citations.append(dict(id=ref, quote=quote))
        if instruction:
            assert source['editable'] is True
            steps.append(dict(id=ref, instruction=instruction, before=quote,
                              after=replacement or quote.replace('37', '42')))
        return f'[{ref}]'

    if goal == REPORT:
        abstract = cite('405B parameters and a context window of up to 128K tokens')
        intro = cite('405B parameters, processing information in a context window of up to 128K tokens')
        answer = f'摘要和引言一致，最大模型均为 405B 参数，上下文窗口为 128K tokens。{abstract}{intro}'
    elif goal == REPORT_CHANGE:
        source = cite(OLD, '只替换摘要中的措辞，保留模型名称。', NEW)
        answer = f'建议调整摘要中的命名用词{source}。'
    elif goal == PROVIDER:
        answer = f'共分析了 42 个样本{cite(RESULTS)}。'
    else:
        method = cite(METHOD, '修正方法的样本数' if goal == REVISION else None)
        results = cite(RESULTS)
        answer = f'方法写了 37 个样本{method}，实验写了 42 个样本{results}。'
        if goal == FOLLOWUP:
            answer = f'37 来自方法{method}，42 来自实验{results}。'
        if goal == REVISION:
            abstract = cite(ABSTRACT, '修正摘要的样本数')
            answer += f'摘要也写了 37 个样本{abstract}，建议按实验统一。'
    return dict(action='finish', answer=answer, citations=citations, steps=steps)


def configure(page):
    page.expose_function('mockWriter', writer)
    page.evaluate(r"""() => {
        const send = api
        window.cues = []
        window.trials = []
        window.requests = []
        window.api = async (op, args, ...rest) => {
            if (op === 'voiceTranscribe') {
                if (!args.audio.length) throw Error('No synthetic audio')
                const text = cues.shift() || ''
                if (window.holdASR) {
                    window.holdASR = false
                    await new Promise(resolve => window.releaseASR = resolve)
                }
                return {text}
            }
            if (op === 'ai') {
                try {
                    if (args.prompt.includes('PRIVATE_UNRELATED_DRAFT')) throw Error('Unrelated source')
                    const payload = JSON.parse(args.prompt.trim().split('\n').at(-1))
                    requests.push(payload)
                    const response = await mockWriter(payload)
                    // Even when the caller aborts, deliver the stale response.
                    if (window.hold && response.action === 'finish') {
                        window.hold = false
                        window.heldSignal = rest[1]
                        await new Promise(resolve => window.release = resolve)
                    }
                    return JSON.stringify(response)
                } catch (e) { window.mockFailure = String(e); throw e }
            }
            const result = await send(op, args, ...rest)
            if (op === 'voiceCheck') trials.push({file,ok:result.ok})
            return result
        }
    }""")
    page.locator('#voiceAgentInfo', has_text='offline-writer').wait_for()
    page.click('#voiceAgentEnable')


def exercise(page, url, folder, count):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(15000)
    page.add_init_script(PLAYBACK)
    tool, _ = start(page, url, configure_writer=configure, quick=True)
    page.evaluate('window.firstSocket = mockMini.socket')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')

    def files():
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob('*.tex')}

    def pdf(previous=None):
        page.wait_for_function("""([count,previous]) => {
            const pages = $('pages'), id = pages.dataset.documentId
            const canvas = pages.querySelector('canvas[data-state=ready]')
            return !busy && !dirty && !saving && !preview.proof && $('errors').hidden &&
                compiled===revision && preview.numPages===count && id && id!==previous &&
                canvas?.dataset.documentId===id
        }""", arg=[count, previous], timeout=100000)
        return page.evaluate("$('pages').dataset.documentId")

    def ask(text):
        page.fill('#voiceQuestion', text)
        page.press('#voiceQuestion', 'Enter')

    def say(text):
        page.evaluate('cue=>cues.push(cue)', text)
        speech(page)
        page.wait_for_function('!cues.length')

    def wait(condition):
        page.wait_for_function('() => window.mockFailure || (' + condition + ')')
        assert not page.evaluate('window.mockFailure'), page.evaluate('window.mockFailure')

    def review(step, path, expected):
        page.locator('#voiceProposal').wait_for(timeout=90000)
        assert page.is_visible('#voicePrompt') and page.is_visible('#voicePlan')
        assert page.evaluate('file') == path
        assert page.input_value('#voiceReplacement') == expected
        status = tool('get_status')
        assert status['plan'] == dict(step=step, total=1 if count == 93 else 2, state='review'), status
        assert page.evaluate('trials.length') == step
        assert page.evaluate('trials.at(-1)') == dict(file=path, ok=True)
        ticket = status['proposal_id']
        assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)
        return ticket

    def confirm(ticket):
        say('确认')
        reply = tool('review_edit', phrase='确认', proposal_id=ticket)
        assert 'error' not in reply, reply

    def undo():
        assert not tool('get_status').get('plan')
        say('回退')
        reply = tool('history_edit', phrase='回退')
        assert 'error' not in reply, reply

    original, first = files(), pdf()
    if count == 2:
        page.evaluate('window.hold=true')
        ask(REVISION)
        wait("typeof window.release==='function'")
        page.click('#voiceAgentCancel')
        assert page.evaluate('heldSignal.aborted')
    ask(REPORT if count == 93 else QUESTION)
    wait("$('voiceAgentResult').textContent.length>0")
    result = page.inner_text('#voiceAgentResult')
    page.click('#voiceAgentSources summary')
    quotes = page.locator('#voiceAgentQuotes p').all_inner_texts()
    assert len(quotes) == 2, quotes
    if count == 93:
        assert '405B' in result and '128K' in result, result
        assert 'paper.tex' in quotes[0] and 'introduction.tex' in quotes[1], quotes
        assert all('405B' in quote and '128K' in quote for quote in quotes)
    else:
        assert '37' in result and '42' in result, result
        assert METHOD in quotes[0] and RESULTS in quotes[1], quotes
        page.evaluate('''async () => {
            release()
            await new Promise(requestAnimationFrame)
        }''')
        assert page.inner_text('#voiceAgentResult') == result
        page.click('#voiceAgentMemory summary')
        page.click('#voiceAgentSave')
        page.locator('#voiceAgentSaved', has_text='已保存').wait_for()
        # Local ASR alone resolves this follow-up. A duplicate cloud request
        # for that turn cannot run a second analysis.
        say(FOLLOWUP)
        wait("$('voiceAgentResult').textContent.includes('37 来自方法')")
        assert 'error' in tool('paper_agent', goal=FOLLOWUP)
        assert page.evaluate('goal=>requests.filter(r=>r.goal===goal).length', FOLLOWUP) == 2
        # With no local transcript, the provider's complete request is enough.
        say('')
        reply = tool('paper_agent', goal=PROVIDER)
        assert 'error' not in reply, reply
        wait("$('voiceAgentResult').textContent.includes('共分析了 42')")
        assert page.inner_text('#voiceAgentHints') == 'Results'
        page.click('#voiceAgentLoad')
        page.locator('#voiceAgentSaved', has_text='已载入').wait_for()
        assert page.inner_text('#voiceAgentHints') == 'Method · Results'

        # A premature provider request dropped the user's negation. Delay
        # the local transcript so it reaches the agent after the wrong call.
        page.evaluate('window.holdASR = true')
        say(READ_ONLY)
        wait("typeof window.releaseASR==='function'")
        start_at = page.evaluate('requests.length')
        page.evaluate("""goal => {
            mockMini.tool('wrong-edit', 'paper_agent', {goal})
            setTimeout(() => releaseASR(), 80)
        }""", REVISION)
        wait("mockMini.results('wrong-edit').length && $('voiceAgentResult').textContent.includes('方法写了')")
        assert page.evaluate('n=>requests.slice(n).map(r=>r.goal)', start_at) == [READ_ONLY, READ_ONLY]
        page.click('#voiceAgentClear')
        page.locator('#voiceAgentSaved', has_text='已清除').wait_for()
        page.click('#voiceAgentLoad')
        page.locator('#voiceAgentSaved', has_text='还没有保存').wait_for()
        assert not page.inner_text('#voiceAgentHints') and page.is_disabled('#voiceAgentSave')
        print('PASS ASR, provider fallback, delayed refusal and local hint save/load/clear', flush=True)
    assert not tool('get_status').get('proposal_id') and page.is_hidden('#voiceProposal')
    assert page.evaluate('!trials.length') and files() == original and pdf() == first
    print('PASS', count, 'pages, cross-file answer with real retrieved quotes and no edits', flush=True)

    if count == 93:
        def pages():
            return page.evaluate(r"""async () => {
                const doc = preview.doc, texts = []
                for (let i=1; i<=doc.numPages; i++) {
                    const pg = await doc.getPage(i)
                    const content = await pg.getTextContent()
                    texts.push(content.items.map(item=>item.str).join('').replace(/\s+/g,''))
                }
                if (doc !== preview.doc) throw Error('PDF changed during verification')
                return texts
            }""")

        initial = pages()
        assert OLD.replace(' ', '') in initial[0]
        say(REPORT_CHANGE)
        wait("$('voiceAgentResult').textContent.includes('调整摘要')")
        ticket = review(1, 'paper.tex', NEW)
        assert files() == original and pdf() == first
        confirm(ticket)
        updated = pdf(first)
        expected = original.copy()
        expected['paper.tex'] = expected['paper.tex'].replace(OLD.encode(), NEW.encode(), 1)
        assert files() == expected
        changed = pages()
        assert changed[0] == initial[0].replace(OLD.replace(' ', ''), NEW.replace(' ', ''), 1)
        assert changed[1:] == initial[1:]
        undo()
        pdf(updated)
        assert files() == original and pages() == initial
        print('PASS ASR follow-up, approved abstract edit, all 93 pages checked and source restored')
    else:
        def verify(method, abstract, previous):
            document = pdf(previous)
            expected = original.copy()
            for name, value in [('sections/method.tex', method), ('main.tex', abstract)]:
                expected[name] = original[name].replace(b'37 samples', f'{value} samples'.encode())
            assert files() == expected
            text = page.evaluate(r"""async () => Promise.all([1,2].map(async n => {
                const pg = await preview.doc.getPage(n)
                return (await pg.getTextContent()).items.map(i=>i.str).join('').replace(/\s+/g,'')
            }))""")
            assert f'We collected {method} samples.'.replace(' ', '') in text[0], text
            assert f'The study used {abstract} samples.'.replace(' ', '') in text[0], text
            assert RESULTS.replace(' ', '') in text[1], text
            return document

        # An external change to Results invalidates even an otherwise
        # correct Method patch. Restore the fixture, then plan afresh.
        ask(REVISION)
        invalid = review(1, 'sections/method.tex', METHOD.replace('37', '42'))
        evidence = folder/'sections/results.tex'
        try:
            evidence.write_bytes(original['sections/results.tex'].replace(b'42 samples', b'54 samples'))
            say('确认')
            rejected = tool('review_edit', phrase='确认', proposal_id=invalid)
            assert 'error' in rejected and tool('get_status')['plan']['state'] == 'paused'
            assert page.is_hidden('#voiceProposal')
            page.click('#voicePlanCancel')
        finally:
            evidence.write_bytes(original['sections/results.tex'])
        assert files() == original and pdf() == first
        page.evaluate('trials.length = 0')
        print('PASS changed dependency blocked a stale cross-file approval', flush=True)

        ask(REVISION)
        one = review(1, 'sections/method.tex', METHOD.replace('37', '42'))
        assert one != invalid
        assert verify('37', '37', None) == first
        confirm(one)
        two = review(2, 'main.tex', ABSTRACT.replace('37', '42'))
        assert one != two
        partial = verify('42', '37', first)
        confirm(two)
        complete = verify('42', '42', partial)
        undo()
        verify('42', '37', complete)
        print('PASS cancelled stale draft, two real trials, separate approvals, full PDFs and last-edit undo')

    assert page.evaluate('mockMini.socket===firstSocket && firstSocket.readyState===1')
    assert not page.evaluate('window.mockFailure'), page.evaluate('window.mockFailure')
    page.click('#voiceStop')
    page.wait_for_function("mockMini.tracks[0].readyState==='ended' && firstSocket.readyState===3")
    assert not errors, errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            patch.object(voice_asr, 'status', return_value={'available': True}), \
            patch.object(modelbest, 'settings', return_value=dict(
                active='', saved=[], revision='test', canRemember=False)), \
            patch.object(voice, 'settings', return_value=dict(
                model='offline', revision='test', hasKey=False, canRemember=False)), \
            patch.object(ai_models, 'settings', return_value=dict(
                provider='ollama', revision='offline', model='offline-writer', baseUrl='http://localhost:11434')), \
            patch.object(ai_models, 'ask', side_effect=AssertionError('Unexpected writer call')) as unexpected:
        root = Path(folder).resolve()
        with local_editor(root) as url, driver.chromium.launch(
                executable_path=os.getenv('OPENCOCONUT_TEST_CHROMIUM'),
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            if args.archive:
                template, _, count, *_ = fixture(root, args.archive)
                project = template.parent
            else:
                project, count = sample(root), 2
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url, project, count)
            unexpected.assert_not_called()
