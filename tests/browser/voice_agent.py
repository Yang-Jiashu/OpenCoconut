"""Offline speech and MiniCPM tools, genuine cross-file TeX errors and PDF builds."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech
from voice_tasks import configure_writer


MAIN = r"""\documentclass{article}
\begin{document}
\input{body}
\end{document}
"""
BODY = 'Report data_set here.\n'
FIXED = BODY.replace('_', r'\_')
REQUEST = dict(target='编译报错', instruction='修复第一个报错')


def exercise(browser, url, sample, *, share, button=False):
    page = browser.new_page(viewport=dict(width=1440, height=900))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, share=share)
    if page.evaluate('!busy && !currentCompileIssues().length'):
        page.click('#compile')
    page.wait_for_function('() => !busy && currentCompileIssues().length > 0', timeout=60000)
    issue = page.evaluate('currentCompileIssues()[0]')
    assert issue['name'] == 'body.tex' and issue['line'] == 1, issue
    assert 'Missing $ inserted' in issue['message'], issue

    body = sample / 'body.tex'
    if not share:
        # A local trial can run across files, even without a text grant.
        assert 'error' in tool('fix_compile_error')
        if button:
            page.click('#voiceFix')
        else:
            speech(page)
            assert 'error' not in tool('fix_compile_error')
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.evaluate('file') == 'body.tex'
        assert page.input_value('#voiceReplacement').strip() == FIXED.strip()
        ticket = tool('get_status')['proposal_id']
        assert command('paper_task', **REQUEST)['proposal_id'] == ticket
        selection = tool('read_selection')
        assert not selection.get('text'), selection
        command('review_edit', proposal_id=ticket, phrase='放弃')
        assert 'error' in tool('read_selection')
        assert 'data_set' not in page.evaluate('JSON.stringify(mockMini.events)')
        assert not tool('get_status').get('proposal_id')
        assert not page.is_visible('#voiceProposal')
        assert body.read_text(encoding='utf8') == BODY
    else:
        report = tool('compile')['issue']
        assert report['line'] == 1 and report['category'] == 'Missing $ inserted', report
        assert 'data_set' not in str(report) and 'body.tex' not in str(report)
        inspected = command('paper_task',target='编译报错',instruction='先别改，解释报错')
        assert inspected['text'] == BODY.strip()
        assert not page.is_visible('#voiceProposal')
        command('paper_task', **REQUEST)
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.evaluate('file') == 'body.tex'
        assert page.input_value('#voiceReplacement').strip() == FIXED.strip()
        ticket = tool('get_status')['proposal_id']
        # A model follow-up alone cannot authorize writing the tested change.
        assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
        assert page.evaluate('cm.getValue()') == BODY
        assert body.read_text(encoding='utf8') == BODY
        command('review_edit', proposal_id=ticket, phrase='确认')
        page.wait_for_function("""() => !busy && compiled === revision &&
            preview.numPages === 1 && !currentCompileIssues().length""", timeout=60000)
        assert page.evaluate('cm.getValue()') == FIXED
        assert 'issue' not in tool('get_status')
        assert body.read_text(encoding='utf8') == FIXED
        text = page.evaluate(PDF_TEXT)
        assert 'Reportdata' in text and 'sethere.' in text, text
    assert (sample/'main.tex').read_text(encoding='utf8') == MAIN
    page.click('#voiceStop')
    page.close()
    assert not errors, errors


PREFIX = "\\section{Your Section Title}\nYour section text here."
PRIVATE = PREFIX + r"""\documentclass{article}
\title{Original Report}
\author{Original Author}
\begin{document}
\maketitle
Original body.
\end{document}
"""
COMMENTED = '% ' + PREFIX.replace('\n', '\n% ') + '\n'


def local_trial(browser, url, sample, *, before_call):
    """No model tool is required to reach review, even with sharing off."""
    page = browser.new_page(viewport=dict(width=1382, height=764))
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    paper = sample/'main.tex'
    paper.write_text(PRIVATE, encoding='utf8')

    def prepare(page):
        assert page.is_checked('#voiceAutoRepair')
        assert not page.is_checked('#voiceParagraphs')
        if not before_call:
            page.wait_for_function('() => !busy')
            # A fresh revision will first fail after session.created.
            page.evaluate("""() => {
                cm.replaceRange(' ',cm.posFromIndex(cm.getValue().length))
                cm.setCursor(0,0)
            }""")
            page.click('#voiceShare')
            return
        if page.evaluate('!busy && !currentCompileIssues().length'):
            page.click('#compile')
        page.wait_for_function('() => !busy && currentCompileIssues().length', timeout=60000)
        assert page.evaluate('currentCompileIssues()[0].line') == 1
        page.evaluate('n => cm.setSelection(cm.posFromIndex(0),cm.posFromIndex(n))', len(PREFIX))

    tool, command = start(page, url, configure_writer=prepare)
    if not before_call:
        page.click('#compile')
    page.evaluate("""() => {
        mockMini.receive({type:'response.spoken.delta',steps:[{kind:'text',
            text:'我没法直接替你操作编辑器，需要你手动选中报错位置并共享选区。'}]})
        mockMini.receive({type:'response.spoken.end',reason:'listen'})
    }""")
    page.locator('#voiceProposal').wait_for(timeout=60000)
    assert '本机修复' in page.inner_text('#voiceReviewLabel')
    assert page.input_value('#voiceReplacement') == COMMENTED
    original = PRIVATE if before_call else PRIVATE + ' '
    assert page.evaluate('cm.getValue()') == paper.read_text(encoding='utf8') == original
    assert 'error' in tool('read_selection')
    assert 'error' in tool('propose_edit', replacement='unverified')
    ticket = tool('get_status')['proposal_id']
    assert page.evaluate("""id => mockMini.events.some(e => e.type === 'input.standalone_event' &&
        e.content.includes('建议编号 ' + id))""", ticket)
    assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)
    assert command('fix_compile_error')['proposal_id'] == ticket
    assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)
    if before_call:
        command('review_edit', phrase='确认', proposal_id=ticket)
        page.wait_for_function('() => !busy && compiled === revision && preview.numPages === 1', timeout=60000)
        assert paper.read_text(encoding='utf8') == COMMENTED + original[len(PREFIX):]
        assert 'OriginalReport' in page.evaluate(PDF_TEXT)
        assert page.evaluate('!cm.somethingSelected()')
        assert 'error' in tool('read_selection')
        command('history_edit', phrase='回退')
        page.wait_for_function('() => !busy && currentCompileIssues().length', timeout=60000)
        assert not page.is_visible('#voiceProposal') and page.is_enabled('#voiceRedo')
        assert page.evaluate('cm.getValue()') == original
        command('history_edit', phrase='重做')
        page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
        assert 'error' in tool('read_selection')
    else:
        page.evaluate("cm.replaceRange('% manual change\\n', {line:0,ch:0})")
        assert not page.is_visible('#voiceProposal')
        speech(page)
        assert 'error' in tool('review_edit', phrase='确认', proposal_id=ticket)
        assert page.evaluate('cm.getValue()') == '% manual change\n' + original
    assert 'Your Section Title' not in page.evaluate('JSON.stringify(mockMini.events)')
    page.click('#voiceStop')
    page.close()
    assert not errors, errors


def manual_trial(browser, url, sample):
    """Local-only retry cannot delegate to an enabled writer or survive stop."""
    paper = sample/'main.tex'
    paper.write_text(PRIVATE, encoding='utf8')
    page = browser.new_page(viewport=dict(width=1382, height=764))
    page.set_default_timeout(15000)

    def prepare(page):
        page.uncheck('#voiceAutoRepair')
        configure_writer(page)
        page.evaluate("""() => {
            const send = api
            window.api = async (op,args,...rest) => {
                if (op === 'voiceCheck') {
                    window.held = args.trial
                    if (!window.releaseTrial) {
                        await new Promise(resolve => {window.releaseTrial = resolve})
                        return {ok:true}
                    }
                    return {ok:false, sameFile:true,
                        issue:{line:1,message:'Undefined control sequence'}}
                }
                if (op === 'cancelVoiceCheck') window.cancelled = args.trial
                return send(op,args,...rest)
            }
        }""")

    tool, command = start(page, url, configure_writer=prepare)
    if page.evaluate('!busy && !currentCompileIssues().length'):
        page.click('#compile')
    page.locator('#voiceFix').wait_for(timeout=60000)
    assert not page.evaluate('!!window.held')
    page.click('#voiceFix')
    page.wait_for_function('() => window.held && window.releaseTrial')
    assert 'error' in tool('cancel_rewrite')
    page.click('#voiceInterrupt')
    page.wait_for_function('() => window.cancelled === window.held')
    page.evaluate('releaseTrial()')
    assert not page.is_visible('#voiceProposal')
    command('paper_task', target='当前的报错', instruction='帮我修一下编译问题')
    page.wait_for_function("() => $('voiceWork').classList.contains('failed')")
    assert not page.is_visible('#voiceProposal')
    assert page.evaluate('writerCalls.length') == 0
    assert not tool('read_selection').get('text')
    assert paper.read_text(encoding='utf8') == PRIVATE
    page.click('#voiceStop')
    assert page.is_enabled('#voiceStart')
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'body.tex').write_text(BODY, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser, url, sample, share=False)
            exercise(browser, url, sample, share=False, button=True)
            exercise(browser, url, sample, share=True)
            local_trial(browser, url, sample, before_call=True)
            local_trial(browser, url, sample, before_call=False)
            manual_trial(browser, url, sample)
        print('Cross-file voice repair, consent, reviewed write and real PDF passed')
