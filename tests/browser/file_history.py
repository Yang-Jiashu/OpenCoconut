"""Real file history, TeX, PDF and conflict checks. No paid model calls."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor
from voice_review import PDF_TEXT


PAPER = r"""\documentclass{article}
\begin{document}
Original
\end{document}
"""


def open_paper(browser, url, errors):
    page = browser.new_page(viewport=dict(width=1200, height=840))
    page.set_default_timeout(12000)
    page.on('pageerror', lambda error: errors.append(str(error)))

    def local_only(route):
        request = route.request
        if not request.url.startswith(url + '/'):
            return route.abort()
        if request.method == 'POST' and request.post_data_json.get('op') == 'ai':
            return route.fulfill(json={'value': 'Polished'})
        return route.continue_()

    page.route('**/*', local_only)
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    page.wait_for_function("() => file === 'main.tex' && !cm.getOption('readOnly')")
    if page.evaluate('!busy && compiled !== revision'):
        page.click('#compile')
    verify_pdf(page, 'Original')
    return page


def verify_pdf(page, marker):
    page.wait_for_function("""() => !busy && !dirty && !saving && compiled === revision &&
        $('errors').hidden && preview.numPages === 1""", timeout=60000)
    assert not page.is_checked('#auto')
    assert page.evaluate('cm.getValue()') == PAPER.replace('Original', marker)
    assert marker in page.evaluate(PDF_TEXT)


def history(page):
    page.click('#projectTools')
    page.click('#toolList [data-tool=history]')
    page.locator('#ocVersionCount:not(:empty)').wait_for()


def rename(page, title):
    page.click('#ocPinVersion')
    page.fill('#ocVersionTitle', title)
    page.click('#ocRename .primary')
    page.locator('#ocVersions [aria-current] b', has_text=title).wait_for()


def save_and_restore(page, source):
    history(page)
    page.fill('#ocAuthor', 'Alice')
    page.fill('#ocName', 'First draft')
    page.get_by_text('保存版本', exact=True).click()
    page.locator('#ocVersions b', has_text='First draft').wait_for()
    rename(page, 'Submission')
    page.click('#ocUnpinVersion')
    page.locator('#ocPinVersion', has_text='命名保留').wait_for()
    page.select_option('#ocVersionFilter', 'named')
    assert page.locator('#ocVersions button').count() == 0
    assert page.is_disabled('#ocRestore')
    page.select_option('#ocVersionFilter', 'all')
    rename(page, 'Baseline')
    page.click('#ocClose')

    # Exercise the normal editor and the actual AI review/apply path. Only
    # the response text is stubbed. Voice uses its normal edit origin.
    page.evaluate("cm.replaceRange('Manual',{line:2,ch:0},{line:2,ch:8})")
    page.wait_for_function("() => !dirty && !saving && old.includes('Manual')")
    page.evaluate("cm.setSelection({line:2,ch:0},{line:2,ch:6})")
    page.click('#ai')
    assert page.input_value('#source') == 'Manual'
    page.select_option('#task', 'edit')
    page.fill('#instruction', 'Rewrite')
    page.click('#ask')
    page.click('#apply')
    page.wait_for_function("() => !dirty && !saving && old.includes('Polished')")
    page.evaluate("cm.replaceRange('Spoken',{line:2,ch:0},{line:2,ch:8},'voice-edit')")
    page.click('#compile')
    verify_pdf(page, 'Spoken')
    history(page)
    rows = page.evaluate("api('history')")
    assert [v['origin'] for v in rows] == ['voice', 'ai', 'manual', 'checkpoint'], rows
    assert rows[0]['current'] and rows[-1]['named']
    for kind, row in zip(('voice', 'ai', 'manual', 'named'), rows):
        page.select_option('#ocVersionFilter', kind)
        page.locator(f'#ocVersions [data-key="{row["key"]}"]').wait_for()
        if kind != 'manual':
            assert page.locator('#ocVersions button').count() == 1
    page.fill('#ocVersionSearch', 'alice')
    assert page.locator('#ocVersions button').count() == 1
    page.fill('#ocVersionSearch', 'base')
    page.locator('#ocDiff .oc-delete', has_text='Original').wait_for()
    page.locator('#ocDiff .oc-insert', has_text='Spoken').wait_for()
    page.select_option('#ocCompare', rows[1]['key'])
    page.locator('#ocDiff .oc-insert', has_text='Polished').wait_for()
    page.click('#ocPreviewToggle')
    page.wait_for_function("() => $('ocSourcePreview').value.length > 0")
    assert page.input_value('#ocSourcePreview') == PAPER
    assert page.locator('#ocSourcePreview').evaluate('node => node.readOnly')
    page.click('#ocPreviewToggle')
    page.select_option('#ocCompare', '')
    page.locator('#ocDiff .oc-insert', has_text='Spoken').wait_for()
    assert source.read_text() == PAPER.replace('Original', 'Spoken')
    page.click('#ocRestore')
    page.locator('#ocRecovery').wait_for()
    verify_pdf(page, 'Original')
    assert source.read_text() == PAPER
    page.close()


def undo_and_conflict(page, source):
    history(page)
    page.click('#ocUndoRestore')
    page.locator('#ocRecovery').wait_for()
    verify_pdf(page, 'Spoken')
    saved = PAPER.replace('Original', 'Spoken')
    assert source.read_text() == saved
    history(page)
    assert page.locator('#ocUndoRestore').count() == 0
    page.select_option('#ocVersionFilter', 'named')
    page.locator('#ocDiff .oc-insert', has_text='Spoken').wait_for()
    # Simulate an uncoordinated disk change after preview. A stale restore
    # must neither overwrite that content nor displace the open editor.
    external = PAPER.replace('Original', 'External')
    before = page.evaluate("api('history').then(rows => rows.map(row => row.key))")
    source.write_text(external)
    page.click('#ocRestore')
    page.locator('#ocMessage', has_text='磁盘文件已变化').wait_for()
    assert source.read_text() == external
    assert page.evaluate('cm.getValue()') == saved
    after = page.evaluate("api('history')")
    assert [row['key'] for row in after] == before
    assert page.evaluate("key => api('version',{key})", before[0]) == saved
    page.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        source = root/'papers'/'Draft'/'main.tex'
        source.parent.mkdir(parents=True)
        source.write_text(PAPER)
        errors = []
        with driver.chromium.launch() as browser:
            with local_editor(root) as url:
                save_and_restore(open_paper(browser, url, errors), source)
            # Reopen with a fresh page, browser context and local HTTP server.
            with local_editor(root) as url:
                undo_and_conflict(open_paper(browser, url, errors), source)
        assert not errors, errors
        print('File version filters, reviewed edits, PDF rollback, durable undo and conflicts passed')
