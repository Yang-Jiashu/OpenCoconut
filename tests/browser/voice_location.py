"""Real project and PDF, isolated browser, controlled microphone and model tools."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_recovery import CONTROLLED, PDF_TEXT, commands, local_editor
from voice_review import speech


def start(page, url, *, share=False, configure_writer=None, quick=False):
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url + '/') else r.abort())
    page.add_init_script(CONTROLLED)
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    page.wait_for_function("() => project && file && !cm.getOption('readOnly')")
    page.evaluate('cm.setCursor(0,0)')
    page.click('#voiceOpen')
    page.click('#voiceSettingsOpen')
    page.select_option('#voiceProvider', 'modelbest')
    page.fill('#voiceKey', 'offline-FAKE')
    page.click('#voiceSave')
    page.locator('#voiceDestination',has_text='ModelBest').wait_for()
    if not quick:
        # These tests explicitly exercise individual sharing grants.
        page.click('#voiceMode')
    if share:
        page.check('#voiceParagraphs')
    if configure_writer is not None:
        configure_writer(page)
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("() => {mockMini.ready = true; mockMini.receive({type:'session.created'})}")
    return commands(page)


def exercise(browser, url):
    errors = []
    def new_page():
        page = browser.new_page(viewport=dict(width=1400, height=900))
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.set_default_timeout(14000)
        return page

    page = new_page()
    tool, command = start(page, url)
    before = page.evaluate('cm.getValue()')
    assert 'error' in tool('propose_edit', replacement=r'\section{Example}')
    assert not page.is_visible('#voiceProposal')
    result = command('locate_source', query='标题定义')
    assert 'text' not in result and 'Private' not in str(result)
    assert page.evaluate('cm.getSelection()') == r'\title{Private Title}'
    assert 'error' in tool('read_selection')
    assert page.evaluate('cm.getValue()') == before
    page.click('#voiceStop')
    page.close()

    page = new_page()
    # No individual sharing or confirmation checkboxes in automatic mode.
    tool, command = start(page, url, quick=True)
    assert command('locate_source', query='论文标题')['text'] == r'\title{Private Title}'
    assert command('locate_source', query='标题内容')['text'] == 'Private Title'
    assert 'error' in tool('locate_source', query='Methods')  # same speech
    ticket = command('propose_delete', query='去掉论文标题')['proposal_id']
    assert page.inner_text('#voiceDiff') == '− Private Title'
    assert page.evaluate('cm.getValue()') == before
    command('review_edit', phrase='确认', proposal_id=ticket)
    page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    assert page.evaluate('cm.getValue()') == before.replace('Private Title','')
    assert 'PrivateTitle' not in page.evaluate(PDF_TEXT)
    page.click('#voiceUndo')
    page.wait_for_function('() => !busy && compiled === revision', timeout=60000)
    assert page.evaluate('cm.getValue()') == before
    assert 'PrivateTitle' in page.evaluate(PDF_TEXT)
    result = command('propose_delete', query='Methods')
    assert result.get('candidates') == 2, result
    assert not page.is_visible('#voiceProposal') and 'error' in tool('read_selection')
    assert page.locator('#voiceMatches button').count() == 2
    assert command('locate_source',query='第2个')['text'] == r'\section{Methods}'
    assert page.evaluate("file === 'body.tex' && cm.getSelection() === '\\\\section{Methods}'")
    assert page.is_visible('#voiceStop') and page.is_disabled('#voiceUndo')
    assert command('locate_source',query='Body text')['text'] == 'Body text'
    assert command('locate_source',query='标题定义')['text'] == r'\title{Private Title}'
    assert page.evaluate("file === 'main.tex'")
    command('propose_delete',query='标题定义')
    assert page.inner_text('#voiceDiff') == '− ' + r'\title{Private Title}'
    ticket = tool('get_status')['proposal_id']
    command('review_edit',phrase='放弃',proposal_id=ticket)
    assert page.evaluate('cm.getValue()') == before
    # Unmatched requests must not leave a previous target editable.
    speech(page)
    assert 'error' in tool('locate_source', query='no such label')
    assert 'error' in tool('read_selection')
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('Named TeX navigation, consent, disambiguation, guarded deletion and PDF undo passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(r"""\documentclass{article}
\title{Private Title}
\author{Example}
\begin{document}
\maketitle
\section{Methods}
\input{body}
\end{document}
""", encoding='utf8')
        (sample/'body.tex').write_text('\\section{Methods}\nBody text.\n',encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser,url)
