"""Real TeX trial builds with offline speech, tool calls and writer responses."""
import json
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech


MAIN = r"""\documentclass{article}
\begin{document}
PrivateMain
\input{equations}
\end{document}
"""
SQUARE = r"""\begin{equation}
f(x) = x^2
\label{eq:power}
\end{equation}"""
CUBE = SQUARE.replace('x^2', 'x^3')
BODY = 'PrivateBefore\n' + SQUARE + '\nPrivateAfter\n'
INVALID = CUBE.replace('f(x)', r'\UnknownWriterCommand(x)')
VALID = CUBE.replace('f(x)', 'g(x)')


def configure_writer(page):
    # Keep the real voiceCheck endpoint and record its results. The model
    # responses are fixed and no prompt can leave this isolated browser.
    page.evaluate("""replies => {
        const request = api
        window.writerCalls = []
        window.trials = []
        window.previews = []
        window.writerSawPreview = []
        window.api = async (op, args, upload, signal) => {
            if (op === 'aiSettings') return {provider:'ollama',revision:'offline',
                model:'test-writer',baseUrl:'http://localhost:11434'}
            if (op === 'ai') {
                writerSawPreview.push($('voiceTask').hasAttribute('data-preview'))
                writerCalls.push(args)
                if (!replies.length) throw Error('More than one retry')
                return replies.shift()
            }
            if (op === 'voiceCheck') previews.push({
                before:$('voiceTask').querySelector('.removed mark')?.textContent,
                after:$('voiceTask').querySelector('.added mark')?.textContent,
                label:$('voicePhase').textContent,review:!$('voiceProposal').hidden
            })
            const result = await request(op,args,upload,signal)
            if (op === 'voiceCheck') trials.push(result)
            return result
        }
    }""", [INVALID, VALID])
    assert not page.is_checked('#voiceWriter')
    page.check('#voiceWriter')
    page.locator('#voiceWriterInfo', has_text='test-writer').wait_for()
    assert not page.is_checked('#voiceRetry')
    page.check('#voiceRetry')


def exercise(page, url, sample):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, share=True, configure_writer=configure_writer)
    if page.evaluate('!busy && !preview.numPages'):
        page.click('#compile')
    compiled = '() => !busy && compiled === revision && preview.numPages === 1'
    page.wait_for_function(compiled, timeout=60000)
    assert page.evaluate('file') == 'main.tex'
    equations = sample/'equations.tex'

    # Two tool messages may arrive in the same turn. The second must never
    # see the previously shared cursor while a cross-file search is running.
    speech(page)
    page.evaluate("""() => {
        mockMini.tool('loc','locate_source',{query:'公式:eq:power'})
        mockMini.tool('dependent','read_selection',{})
    }""")
    page.wait_for_function("() => mockMini.results('dependent').length")
    assert page.evaluate("JSON.parse(mockMini.results('dependent')[0].content).text") == SQUARE
    assert command('locate_source',query='第三行')['text'] == 'f(x) = x^2'
    assert command('locate_source',query='main.tex')['navigationOnly']
    assert 'error' in tool('read_selection')

    def propose(instruction, previous, replacement, formula, target='eq:power'):
        command('paper_task', target=target, instruction=instruction)
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert not page.locator('#voiceTask[data-preview]').count()
        assert not page.text_content('#voiceTask')
        assert page.evaluate('file') == 'equations.tex'
        assert page.input_value('#voiceReplacement') == replacement
        original = BODY.replace(SQUARE,previous)
        assert page.evaluate('cm.getValue()') == original
        assert equations.read_text(encoding='utf8') == original
        assert formula in page.evaluate(PDF_TEXT)
        assert 'error' in tool('propose_edit', replacement='Bypass trial')
        assert page.input_value('#voiceReplacement') == replacement
        return tool('get_status')['proposal_id']

    def approve(ticket, replacement, formula):
        command('review_edit', phrase='确认', proposal_id=ticket)
        page.wait_for_function(compiled, timeout=60000)
        expected = BODY.replace(SQUARE,replacement)
        assert page.evaluate('cm.getValue()') == expected
        assert equations.read_text(encoding='utf8') == expected
        assert formula in page.evaluate(PDF_TEXT)
        assert (sample/'main.tex').read_text(encoding='utf8') == MAIN

    # A deterministic change must not require the opt-in external writer.
    ticket = propose('把平方改成立方', SQUARE, CUBE, 'f(x)=x2', 'equations.tex 的第一个公式')
    assert page.evaluate('writerCalls.length') == 0
    assert page.evaluate('trials.map(t => t.ok)') == [True]
    approve(ticket, CUBE, 'f(x)=x3')

    instruction = '把函数名从 f 改成 g，保留指数和标签'
    ticket = propose(instruction, CUBE, VALID, 'f(x)=x3')
    assert page.evaluate('trials.map(t => t.ok)') == [True, False, True]
    previews = page.evaluate('previews')
    assert len(previews) == 3
    assert all(t['label'] == '待核验 · 全文试编译中' and not t['review'] for t in previews)
    assert previews[0]['before'] == '2' and previews[0]['after'] == '3'
    assert 'UnknownWriterCommand' in previews[1]['after']
    assert previews[2]['before'] == 'f' and previews[2]['after'] == 'g'
    assert page.evaluate('writerSawPreview') == [False, False]
    calls = page.evaluate('writerCalls')
    assert len(calls) == 2
    for name in ('PrivateMain','PrivateBefore','PrivateAfter','equations.tex'):
        assert name not in json.dumps(calls)
    first, retry = [json.loads(c['prompt'].splitlines()[-1]) for c in calls]
    for request in (first, retry):
        assert request['selection'] == CUBE and request['instruction'] == instruction
    assert 'previous' not in first
    assert retry['previous'] == dict(suggestion=INVALID,error='Undefined control sequence',relativeLine=2)
    approve(ticket, VALID, 'g(x)=x3')
    # A successful build must not leave a stale repair target.
    speech(page)
    assert 'error' in tool('paper_task',target='编译报错',instruction='修复')
    assert 'error' in tool('read_selection')
    assert not page.is_visible('#voiceProposal')
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('Cross-file formula, local edit, scoped writer retry, trial and confirmed PDF passed')


def disambiguate(page, url, sample):
    source = BODY.replace('PrivateAfter', r'\[z^2\]')
    (sample/'equations.tex').write_text(source,encoding='utf8')
    tool, command = start(page, url, share=True)
    assert command('paper_task',target='公式',instruction='把平方改成立方')['candidates'] == 2
    assert 'error' in tool('read_selection')
    assert not page.is_visible('#voiceProposal')
    command('locate_source',query='第二个')
    page.locator('#voiceProposal').wait_for(timeout=60000)
    assert page.input_value('#voiceReplacement') == r'\[z^3\]'
    command('review_edit',phrase='放弃',proposal_id=tool('get_status')['proposal_id'])
    # Without a writer the realtime model may supply a draft, but it cannot
    # publish a broken one or bypass the local check by using propose_edit.
    reply = command('paper_task',target='选区',instruction='将函数名改成 q')
    assert reply['text'] == r'\[z^2\]' and 'propose_edit' in reply['status']
    tool('propose_edit',replacement=r'\[\UnknownDemoCommand^2\]')
    page.wait_for_function("() => $('voiceWork').classList.contains('failed')", timeout=60000)
    assert 'Undefined control sequence' in tool('get_status')['task']
    assert not page.text_content('#voiceTask') and not page.is_visible('#voiceWriting')
    assert not page.is_visible('#voiceProposal')
    assert 'proposal_id' not in tool('get_status')

    # A late successful reply may arrive after a local interruption. Verify
    # the exact trial is cancelled and this response creates no approval.
    page.evaluate("""() => {
        const request = api
        window.api = async (op,args,...rest) => {
            if (op === 'voiceCheck') {
                window.held = args.trial
                await new Promise(resolve => {window.releaseTrial = resolve})
                return {ok:true}
            }
            if (op === 'cancelVoiceCheck') window.cancelled = args.trial
            return request(op,args,...rest)
        }
    }""")
    command('paper_task',target='选区',instruction='把平方改成立方')
    page.wait_for_function('() => window.held && window.releaseTrial')
    assert page.is_visible('#voiceTask[data-preview]')
    assert page.inner_text('#voiceTask .removed mark') == '2'
    assert page.inner_text('#voiceTask .added mark') == '3'
    assert not page.locator('#voiceTask input, #voiceTask button, #voiceTask textarea').count()
    assert not page.is_visible('#voiceApply') and 'proposal_id' not in tool('get_status')
    speech(page)
    assert 'error' in tool('review_edit',phrase='确认',proposal_id=1)
    assert page.evaluate('cm.getValue()') == source
    page.click('#voiceInterrupt')
    page.wait_for_function('() => window.cancelled === window.held')
    page.evaluate('releaseTrial()')
    assert not page.is_visible('#voiceWriting') and not page.is_visible('#voiceProposal')
    assert not page.text_content('#voiceTask')
    assert (sample/'equations.tex').read_text(encoding='utf8') == source
    # An edit while the same target is being checked invalidates the preview.
    page.evaluate('window.held = window.releaseTrial = null')
    command('paper_task',target='选区',instruction='把平方改成立方')
    page.wait_for_function('() => window.held && window.releaseTrial')
    assert page.is_visible('#voiceTask[data-preview]')
    page.evaluate(r"cm.replaceRange('% Updated\n',{line:0,ch:0})")
    page.wait_for_function('() => window.cancelled === window.held')
    page.evaluate('releaseTrial()')
    assert not page.text_content('#voiceTask') and not page.is_visible('#voiceProposal')
    assert page.evaluate('cm.getValue()') == '% Updated\n' + source
    page.click('#voiceStop')
    page.close()
    print('Ambiguous formula, resume, discard, failed Omni draft and interruption passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'equations.tex').write_text(BODY, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440,height=900)), url, sample)
            disambiguate(browser.new_page(viewport=dict(width=1440,height=900)), url, sample)
