"""One simulated duplex call, sequential cross-file TeX trials and real PDFs."""
import json
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech
from voice_tasks import BODY, CUBE, MAIN, SQUARE


OTHER = SQUARE.replace('f(x)', 'g(x)').replace('eq:power', 'eq:second')
PAPER = MAIN.replace('PrivateMain', 'PrivateMain\n' + OTHER)
TARGETS = ('公式:eq:power', 'main.tex 的第一个公式')


def wait_pdf(page, previous=None):
    page.wait_for_function("""id => {
        const pages = $('pages'), canvas = pages.querySelector('canvas[data-state=ready]')
        return !busy && !dirty && !saving && compiled === revision && $('errors').hidden &&
            preview.numPages === 1 && canvas && canvas.dataset.documentId === pages.dataset.documentId &&
            pages.dataset.documentId !== id
    }""", arg=previous, timeout=60000)
    return page.evaluate("$('pages').dataset.documentId")


def exercise(page, url, sample):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, share=True)
    if page.evaluate('!busy && !preview.numPages'):
        page.click('#compile')

    def verify(first, second, previous=None):
        document = wait_pdf(page, previous)
        assert (sample/'equations.tex').read_text(encoding='utf8') == BODY.replace('x^2', 'x^'+first)
        assert (sample/'main.tex').read_text(encoding='utf8') == PAPER.replace('x^2', 'x^'+second)
        text = page.evaluate(PDF_TEXT)
        assert 'f(x)=x'+first in text and 'g(x)=x'+second in text, text
        return document

    def suggest(step, expected):
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.evaluate('file') == ('equations.tex' if step == 1 else 'main.tex')
        assert page.input_value('#voiceReplacement') == expected
        status = tool('get_status')
        assert status['plan']['step'] == step and status['plan']['total'] == 2, status
        return status['proposal_id']

    def reject(ticket):
        speech(page)
        assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)

    original = verify('2', '2')
    # Block the first full build, leaving the real trial and PDF logic intact.
    # The next step must wait for the successful full build, not just the save.
    page.evaluate("""() => {
        const request = api
        window.initialSocket = mockMini.socket
        window.planTrials = []
        window.api = async (op,...args) => {
            if (op === 'build' && !window.releaseBuild)
                await new Promise(resolve => {window.releaseBuild = resolve})
            if (op === 'voiceCheck') {
                planTrials.push({file, ready:!busy && compiled === revision})
                if (window.failPlanTrial) {
                    window.failPlanTrial = false
                    return {ok:false, sameFile:true, issue:{line:3, message:'Undefined control sequence'}}
                }
            }
            return request(op,...args)
        }
    }""")
    command('paper_plan', steps=[dict(target=t, instruction='把平方改成立方') for t in TARGETS])
    first = suggest(1, CUBE)
    assert page.is_visible('#voicePlan') and page.is_visible('#voicePlanState')
    assert verify('2', '2') == original
    assert 'error' in tool('review_edit', phrase='确认', proposal_id=first)
    command('review_edit', phrase='确认', proposal_id=first)
    page.wait_for_function('() => window.releaseBuild && busy && compiled !== revision')
    assert page.evaluate('planTrials') == [dict(file='equations.tex', ready=True)]
    assert not page.is_visible('#voiceProposal')
    page.evaluate('releaseBuild()')
    other_cube = OTHER.replace('x^2', 'x^3')
    second = suggest(2, other_cube)
    assert page.evaluate('planTrials[1]') == dict(file='main.tex', ready=True)
    partial = verify('3', '2', original)
    reject(first)
    assert tool('get_status')['proposal_id'] == second

    # Pausing invalidates a pending review. Resuming must bind a new ticket.
    command('plan_control', action='pause')
    status = tool('get_status')
    assert status['plan']['state'] == 'paused' and not status.get('proposal_id'), status
    assert not page.is_visible('#voiceProposal')
    command('plan_control', action='resume')
    resumed = suggest(2, other_cube)
    assert resumed not in (first, second)
    reject(second)
    assert verify('3', '2') == partial
    command('review_edit', phrase='确认', proposal_id=resumed)
    completed = verify('3', '3', partial)
    assert not tool('get_status').get('plan')

    # Inject a trial failure once. No proposal or automatic advancement is
    # possible until the user explicitly retries the failed first step.
    page.evaluate('window.failPlanTrial = true')
    command('paper_plan', steps=[dict(target=t, instruction='把立方改成平方') for t in TARGETS])
    page.wait_for_function("() => !window.failPlanTrial && $('voiceWriting').hidden")
    status = tool('get_status')
    assert status['plan']['state'] == 'paused' and status['plan']['step'] == 1, status
    assert not status.get('proposal_id') and not page.is_visible('#voiceProposal')
    assert verify('3', '3') == completed
    command('plan_control', action='retry')
    command('review_edit', phrase='确认', proposal_id=suggest(1, SQUARE))

    # Cancelling the rest leaves the already approved work in place.
    cancelled = suggest(2, OTHER)
    kept = verify('2', '3', completed)
    command('plan_control', action='cancel')
    assert not page.is_visible('#voiceProposal')
    reject(cancelled)
    status = tool('get_status')
    assert not status.get('plan') and not status.get('proposal_id'), status
    assert verify('2', '3') == kept
    assert page.evaluate('mockMini.socket === initialSocket && initialSocket.readyState === 1')
    events = page.evaluate('JSON.stringify(mockMini.events)')
    assert all(s not in events for s in ('PrivateBefore', 'PrivateAfter', 'PrivateMain'))

    # A partial tool call for the old target must not become a valid draft
    # for a correction with the same instruction and a different source file.
    command('paper_plan', steps=[dict(target=t, instruction='把函数名称改成 h') for t in TARGETS])
    assert tool('get_status')['plan']['state'] == 'draft'
    page.evaluate("mockMini.receive({type:'response.tool_call.begin',tool_call_id:'before-pause'})")
    page.click('#voicePlanToggle')
    assert tool('get_status')['plan']['state'] == 'paused'
    command('paper_task', target=TARGETS[1], instruction='把函数名称改成 h')
    assert tool('get_status')['plan'] == dict(step=1, total=2, state='draft')
    assert tool('read_selection')['text'] == other_cube
    count = page.evaluate('planTrials.length')
    page.evaluate("text => mockMini.tool('before-pause','propose_edit',{replacement:text})", SQUARE)
    page.wait_for_function("() => mockMini.results('before-pause').length")
    assert page.evaluate("JSON.parse(mockMini.results('before-pause')[0].content).error")
    assert page.evaluate('planTrials.length') == count
    proposed = other_cube.replace('g(x)', 'h(x)')
    assert 'error' not in tool('propose_edit', replacement=proposed)
    page.locator('#voiceProposal').wait_for(timeout=60000)
    assert page.input_value('#voiceReplacement') == proposed
    page.click('#voicePlanCancel')
    assert not tool('get_status').get('plan') and verify('2', '3') == kept
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('Duplex cross-file plans, build ordering, fresh reviews, pause, resume, retry and cancellation passed')


ABSTRACT = 'In this study, we evaluated the penalty on 24 tasks using 3 seeds.'
SHORT = 'We tested the cubic penalty on 24 tasks using 3 seeds.'
EXPLANATION = r'The quadratic penalty in Eq.~\ref{eq:power} follows \cite{baseline}.'
REVISED = EXPLANATION.replace('quadratic', 'cubic')
DEMO = Path(__file__).resolve().parents[2] / 'tools' / 'demo' / 'plan'
ARTICLE = (DEMO/'main.tex').read_text(encoding='utf8')
METHODS = (DEMO/'equations.tex').read_text(encoding='utf8')


def revise(page, url, sample):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(15000)

    def configure_writer(tab):
        # Replace only the external model. All three trials and full builds
        # use the editor's HTTP service and the temporary project's TeX files.
        tab.evaluate("""replies => {
            const request = api
            window.writerCalls = []
            window.trials = []
            window.api = async (op,args,...rest) => {
                if (op === 'aiSettings') return {provider:'ollama', revision:'offline',
                    model:'test-writer', baseUrl:'http://localhost:11434'}
                if (op === 'ai') {
                    writerCalls.push(args)
                    if (!replies.length) throw Error('Unexpected writer request')
                    return replies.shift()
                }
                const result = await request(op,args,...rest)
                if (op === 'voiceCheck') trials.push(result.ok)
                return result
            }
        }""", [REVISED, SHORT])
        tab.check('#voiceWriter')
        tab.locator('#voiceWriterInfo', has_text='test-writer').wait_for()

    tool, command = start(page, url, share=True, configure_writer=configure_writer)
    if page.evaluate('!busy && !preview.numPages'):
        page.click('#compile')
    document = wait_pdf(page)
    page.evaluate('window.initialSocket = mockMini.socket')
    steps = [
        dict(target='公式:eq:power', instruction='把平方改成立方'),
        dict(target='包含 quadratic penalty 的段落', instruction='把二次惩罚改为三次惩罚，保留公式引用和文献键'),
        dict(target='摘要内容', instruction='精简摘要，说明使用三次惩罚并保留所有实验数字'),
    ]
    command('paper_plan', steps=steps)
    main, methods = ARTICLE, METHODS
    for step, expected in enumerate((CUBE, REVISED, SHORT), start=1):
        page.locator('#voiceProposal').wait_for(timeout=60000)
        status = tool('get_status')
        assert status['plan'] == dict(step=step, total=3, state='review'), status
        assert page.input_value('#voiceReplacement') == expected
        assert page.evaluate('trials') == [True]*step
        assert page.evaluate('writerCalls.length') == step-1
        assert (sample/'main.tex').read_text(encoding='utf8') == main
        assert (sample/'equations.tex').read_text(encoding='utf8') == methods
        command('review_edit', phrase='确认', proposal_id=status['proposal_id'])
        document = wait_pdf(page, document)
        methods = methods.replace(SQUARE, CUBE)
        if step >= 2:
            methods = methods.replace(EXPLANATION, REVISED)
        if step == 3:
            main = main.replace(ABSTRACT, SHORT)
        assert (sample/'main.tex').read_text(encoding='utf8') == main
        assert (sample/'equations.tex').read_text(encoding='utf8') == methods
        pdf = page.evaluate(PDF_TEXT)
        assert 'f(x)=x3' in pdf and '24tasksusing3seeds' in pdf, pdf
        assert ('Thequadraticpenalty' if step == 1 else 'Thecubicpenalty') in pdf, pdf
        assert ('Inthisstudy' if step < 3 else 'Wetestedthecubicpenalty') in pdf, pdf
        assert 'Eq.1follows[1]' in pdf, pdf

    assert not tool('get_status').get('plan')
    assert page.evaluate('mockMini.socket === initialSocket && initialSocket.readyState === 1')
    calls = page.evaluate('writerCalls')
    for call, step, source in zip(calls, steps[1:], (EXPLANATION, ABSTRACT)):
        assert json.loads(call['prompt'].splitlines()[-1]) == dict(selection=source, instruction=step['instruction'])
    assert ABSTRACT not in calls[0]['prompt'] and 'quadratic penalty' not in calls[1]['prompt']
    assert 'f(x)' not in json.dumps(calls)
    for private in ('The target response time', 'These numbers illustrate', 'Fictional reference'):
        assert private not in json.dumps(calls) and private not in page.evaluate('JSON.stringify(mockMini.events)')
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('One three-step plan updated the formula, cited explanation and abstract with scoped writer inputs and real PDFs')


if __name__ == '__main__':
    with sync_playwright() as driver, driver.chromium.launch(
            args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
        for check, main, body in [(exercise, PAPER, BODY), (revise, ARTICLE, METHODS)]:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                sample = root/'papers'/'Sample'
                sample.mkdir(parents=True)
                (sample/'main.tex').write_text(main, encoding='utf8')
                (sample/'equations.tex').write_text(body, encoding='utf8')
                with local_editor(root) as url:
                    check(browser.new_page(viewport=dict(width=1440,height=900)), url, sample)
