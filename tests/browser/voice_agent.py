"""Offline speech and MiniCPM tools, genuine cross-file TeX errors and PDF builds."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech


MAIN = r"""\documentclass{article}
\begin{document}
\input{body}
\end{document}
"""
BODY = 'Report data_set here.\n'
FIXED = BODY.replace('_', r'\_')
REQUEST = dict(target='编译报错', instruction='修复第一个报错')


def exercise(browser, url, sample, *, share):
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
        # The model can request a location, but cannot grant itself access.
        speech(page)
        tool('paper_task', **REQUEST)
        selection = tool('read_selection')
        assert not selection.get('text'), selection
        assert 'data_set' not in page.evaluate("""JSON.stringify(mockMini.events.filter(
            e => ['input.standalone','input.tool_result'].includes(e.type)))""")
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
            exercise(browser, url, sample, share=True)
        print('Cross-file voice repair, consent, reviewed write and real PDF passed')
