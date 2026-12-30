"""Simulated spoken tools with real persistent versions, TeX and PDF.js."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import PDF_TEXT, local_editor, speech


PAPER = r"""\documentclass{article}
\begin{document}
PrivateDraft
\end{document}
"""
REVISED = PAPER.replace('PrivateDraft','Submitted')


def exercise(browser, root, main):
    errors = []

    def connect(url):
        tab = browser.new_page(viewport=dict(width=1300, height=840))
        tab.on('pageerror',lambda e: errors.append(str(e)))
        tab.set_default_timeout(15000)
        return tab, *start(tab,url)

    def verify(source):
        page.wait_for_function('() => !busy && compiled === revision && preview.numPages === 1',timeout=60000)
        assert page.evaluate('cm.getValue()') == main.read_text() == source
        assert source.splitlines()[2] in page.evaluate(PDF_TEXT)

    with local_editor(root) as url:
        page, tool, command = connect(url)
        command('file_version',action='save',title='投稿前')
        assert 'error' in tool('file_version',action='save',title='duplicate')
        page.evaluate("cm.replaceRange('Submitted',{line:2,ch:0},{line:2,ch:12})")
        page.click('#compile')
        verify(REVISED)
        page.click('#voiceStop')
        page.close()

    # The original in-memory editor/voice stacks are gone.
    with local_editor(root) as url:
        page, tool, command = connect(url)
        assert page.is_disabled('#voiceUndo')
        speech(page)
        result = tool('file_version',action='restore',title='不存在')
        assert 'error' in result and '没有找到这个命名版本' in page.inner_text('#voiceMessage')
        assert 'error' in tool('propose_edit',replacement='Unrelated change')

        # Simulate a slow history read, a speculative model edit and a barge-in.
        # Neither the edit nor the cancelled preview may become confirmable.
        page.evaluate("""() => {
            const request = api
            window.api = async (op,...args) => {
                if (op === 'version') {
                    window.api = request
                    const result = await request(op,...args)
                    await new Promise(resolve => {window.releaseVersion = resolve})
                    return result
                }
                return request(op,...args)
            }
        }""")
        speech(page)
        page.evaluate("mockMini.tool('held','file_version',{action:'restore',title:'投稿前'})")
        page.wait_for_function('() => window.releaseVersion')
        assert 'error' in tool('propose_edit',replacement='Ignore the rollback')
        page.click('#voiceInterrupt')
        message = page.inner_text('#voiceMessage')
        page.evaluate('releaseVersion()')
        assert not tool('get_status').get('proposal_id')
        assert not page.is_visible('#voiceProposal')
        assert message == page.inner_text('#voiceMessage')
        assert main.read_text() == REVISED
        ticket = command('file_version',action='restore',title='投稿前')['proposal_id']
        assert 'PrivateDraft' in page.inner_text('#voiceDiff')
        assert 'Submitted' in page.inner_text('#voiceDiff')
        assert 'error' in tool('review_edit',proposal_id=ticket,phrase='确认')
        assert 'error' in tool('propose_edit',replacement='Ignore the review')
        assert main.read_text() == REVISED
        assert 'PrivateDraft' not in page.evaluate("JSON.stringify(mockMini.events)")
        command('review_edit',proposal_id=ticket,phrase='确认')
        verify(PAPER)
        rows = page.evaluate("api('history')")
        assert [v['origin'] for v in rows[:2]] == ['voiceRestore','beforeRestore']
        assert rows[0]['canUndo'] and rows[-1]['origin'] == 'voiceCheckpoint'
        ticket = command('history_edit',phrase='撤销回滚')['proposal_id']
        assert main.read_text() == PAPER
        command('review_edit',proposal_id=ticket,phrase='确认')
        verify(REVISED)
        ticket = command('file_version',action='previous',title='')['proposal_id']
        command('review_edit',proposal_id=ticket,phrase='放弃')
        assert main.read_text() == REVISED
        ticket = command('history_edit',phrase='恢复到上一版')['proposal_id']
        page.evaluate("cm.replaceRange('X',{line:2,ch:0})")
        page.wait_for_function("() => !dirty && !saving")
        speech(page)
        assert 'error' in tool('review_edit',proposal_id=ticket,phrase='确认')
        assert main.read_text() == REVISED.replace('Submitted','XSubmitted')
        # After multiple edits the previous autosave and last passing draft
        # differ. Only a full PDF build can mark an editor base as compiled.
        page.evaluate(r"cm.replaceRange('\\NoSuchCommand ',{line:2,ch:0})")
        page.click('#compile')
        page.wait_for_function('() => !busy && currentCompileIssues().length')
        ticket = command('file_version',action='compiled',title='')['proposal_id']
        assert 'Submitted' in page.inner_text('#voiceDiff')
        command('review_edit',proposal_id=ticket,phrase='确认')
        verify(REVISED)
        assert 'PrivateDraft' not in page.evaluate("JSON.stringify(mockMini.events)")
        page.click('#voiceStop')
        page.close()
    assert not errors, errors
    print('Voice checkpoints across sessions, local-only diff, guarded restore, undo and PDF passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        main = root/'papers'/'Sample'/'main.tex'
        main.parent.mkdir(parents=True)
        main.write_text(PAPER,encoding='utf8')
        with driver.chromium.launch(args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser,root,main)
