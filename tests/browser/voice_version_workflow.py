"""One simulated MiniCPM call across a real edit, file rollback and second edit."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech
from voice_tasks import BODY, CUBE, MAIN, SQUARE


def exercise(page, url, sample):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, share=True)
    page.evaluate('window.initialSocket = mockMini.socket')
    if page.evaluate('!busy && !preview.numPages'):
        page.click('#compile')
    command('locate_source', query='equations.tex')
    command('file_version', action='save', title='投稿前')
    command('locate_source', query='main.tex')

    def verify(expected, previous=None):
        page.wait_for_function("""id => {
            const pages = $('pages'), canvas = pages.querySelector('canvas[data-state=ready]')
            return !busy && !dirty && !saving && compiled === revision && $('errors').hidden &&
                preview.numPages === 1 && canvas && canvas.dataset.documentId === pages.dataset.documentId &&
                pages.dataset.documentId !== id
        }""", arg=previous, timeout=60000)
        assert page.evaluate('file') == 'equations.tex'
        assert page.evaluate('cm.getValue()') == BODY.replace(SQUARE, expected)
        assert (sample/'equations.tex').read_text(encoding='utf8') == BODY.replace(SQUARE, expected)
        assert (sample/'main.tex').read_text(encoding='utf8') == MAIN
        assert ('f(x)=x2' if expected == SQUARE else 'f(x)=x3') in page.evaluate(PDF_TEXT)
        assert page.evaluate('mockMini.socket === initialSocket && initialSocket.readyState === 1')
        return page.evaluate("$('pages').dataset.documentId")

    def propose_cube():
        command('paper_task', target='公式:eq:power', instruction='把平方改成立方')
        page.locator('#voiceProposal').wait_for(timeout=60000)
        assert page.input_value('#voiceReplacement') == CUBE
        return tool('get_status')['proposal_id']

    first = propose_cube()
    square_pdf = verify(SQUARE)
    command('review_edit', phrase='确认', proposal_id=first)
    cube_pdf = verify(CUBE, square_pdf)
    # Cache the edited include. A later cross-file lookup must not reuse
    # this index once the checkpoint has restored the square.
    assert command('locate_source', query='公式:eq:power')['text'] == CUBE

    restore = command('file_version', action='restore', title='投稿前')['proposal_id']
    assert restore != first
    diff = page.inner_text('#voiceDiff')
    assert 'x^2' in diff and 'x^3' in diff
    assert 'error' in tool('review_edit', phrase='确认', proposal_id=restore)
    assert verify(CUBE) == cube_pdf
    command('review_edit', phrase='确认', proposal_id=restore)
    restored_pdf = verify(SQUARE, cube_pdf)
    assert 'error' in tool('read_selection')
    assert not tool('get_status')['undo']
    assert command('locate_source', query='main.tex')['navigationOnly']

    # Even with fresh microphone activity, an old ticket cannot approve the
    # new proposal, regardless of the fact that its replacement is identical.
    second = propose_cube()
    assert second not in (first, restore)
    for stale in (first, restore):
        speech(page)
        assert 'error' in tool('review_edit', phrase='确认', proposal_id=stale)
        assert tool('get_status')['proposal_id'] == second
        assert verify(SQUARE) == restored_pdf
    command('review_edit', phrase='确认', proposal_id=second)
    verify(CUBE, restored_pdf)
    rows = page.evaluate("api('history')")
    assert [r['origin'] for r in rows[:5]] == [
        'voice', 'voiceRestore', 'beforeRestore', 'voice', 'voiceCheckpoint']
    assert not any(row['canUndo'] for row in rows)
    events = page.evaluate('JSON.stringify(mockMini.events)')
    assert all(text not in events for text in ['PrivateBefore', 'PrivateAfter', 'PrivateMain'])
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('Single duplex session, checkpoint, edit, restore, stale tickets and continued PDF editing passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'equations.tex').write_text(BODY, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url, sample)
