"""Named project rollback and recovery on a disposable, genuinely compiled paper."""
import base64
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


MAIN = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
FirstDraft
\input{body}
\includegraphics[width=32pt]{chart.png}
\end{document}
"""
NAME = 'Submission-' + 'x' * 58


def image(page, color):
    # A flat color makes the actual PDF canvas verifiable without screenshot matching.
    data = page.evaluate("""color => {
        const c = document.createElement('canvas')
        c.width = c.height = 24
        const ctx = c.getContext('2d')
        ctx.fillStyle = color
        ctx.fillRect(0,0,24,24)
        return c.toDataURL().split(',')[1]
    }""", color)
    return base64.b64decode(data)


def pdf(page, words, color, previous=None):
    page.wait_for_function("""id => {
        const root = $('pages'), c = root.querySelector('canvas[data-state="ready"]')
        return !busy && compiled === revision && preview.numPages === 1 &&
            c && c.dataset.documentId === root.dataset.documentId && root.dataset.documentId !== id
    }""", arg=previous, timeout=60000)
    content = page.evaluate(r"""async () => {
        const sheet = await preview.doc.getPage(1)
        const text = (await sheet.getTextContent()).items.map(i => i.str).join('').replace(/\s+/g,'')
        const c = $('pages').querySelector('canvas[data-state="ready"]')
        const pixels = c.getContext('2d').getImageData(0,0,c.width,c.height).data
        // Look for a solid 8x8 part of the 32pt test figure. Single colored
        // pixels elsewhere on a Chromium canvas are not evidence of a stale image.
        function hasBlock(channel) {
            const heights = new Uint32Array(c.width)
            for (let y=0; y<c.height; y++) {
                let run = 0
                for (let x=0; x<c.width; x++) {
                    const i = (y*c.width+x)*4
                    const match = pixels[i+channel]>190 && pixels[i+1]<50 && pixels[i+2-channel]<50
                    heights[x] = match ? heights[x]+1 : 0
                    run = heights[x] >= 8 ? run+1 : 0
                    if (run >= 8) return true
                }
            }
            return false
        }
        return {id:c.dataset.documentId,text,red:hasBlock(0),blue:hasBlock(2)}
    }""")
    assert all(word in content['text'] for word in words), content
    assert content[color] and not content['blue' if color == 'red' else 'red'], content
    return content['id']


def layout(page):
    for width, height in [(680, 550), (390, 650), (1440, 900)]:
        page.set_viewport_size(dict(width=width, height=height))
        overflow = page.evaluate("""async () => {
            await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
            const nodes = ['#ocHistory','#ocBody','.oc-project-history','#ocSnapshots',
                '#ocSnapshotDetail','.oc-snapshot-files','.oc-snapshot-confirm']
            return nodes.filter(s => {
                const n = document.querySelector(s), b = n.getBoundingClientRect()
                return n.scrollWidth > n.clientWidth+1 || b.left < -1 || b.right > innerWidth+1 ||
                    (s === '#ocHistory' && (b.top < -1 || b.bottom > innerHeight+1))
            })
        }""")
        assert not overflow, (width, height, overflow)


def exercise(page, url, folder):
    page.set_default_timeout(12000)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url + '/') else r.abort())
    main, body, chart = (folder/name for name in ['main.tex','body.tex','chart.png'])
    refs = folder/'refs.bib'
    extra = folder/('later-' + 'y'*74 + '.tex')
    blue, red = image(page, 'blue'), image(page, 'red')
    main.write_text(MAIN, encoding='utf8')
    body.write_bytes(b'OriginalSection.\r\n')
    chart.write_bytes(blue)
    refs.write_bytes(b'Bibliography')
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    doc = pdf(page, ['FirstDraft', 'OriginalSection'], 'blue')

    def history():
        page.click('#projectTools')
        page.click('#toolList [data-tool=history]')
        page.click('#ocProjectTab')
        page.wait_for_selector('#ocSnapshotName')

    def preview():
        page.locator('#ocSnapshotDetail', has_text='找回 1').wait_for()
        assert page.locator('.oc-snapshot-files .modify').count() == 3
        assert page.locator('.oc-snapshot-files .restore + code').inner_text() == 'refs.bib'
        assert page.locator('.oc-snapshot-files .extra + code').inner_text() == extra.name
        assert not page.is_checked('#ocPrune')
        page.click('#ocRestoreSnapshot')
        assert '保留后来新增' in page.inner_text('.oc-snapshot-confirm')

    history()
    page.fill('#ocSnapshotName', NAME)
    page.click('#ocSaveSnapshot')
    page.locator('#ocSnapshotDetail', has_text='项目文件与快照一致').wait_for()
    assert page.is_disabled('#ocRestoreSnapshot')
    key = page.locator('#ocSnapshots button').get_attribute('data-key')
    page.click('#ocClose')
    # Change a source in the editor and a sibling on disk. The figure is
    # replaced, the reference file removed and a new source added separately.
    page.evaluate("cm.replaceRange('SecondDraft',{line:3,ch:0},{line:3,ch:10})")
    body.write_bytes(b'RevisedSection.\n')
    chart.write_bytes(red)
    refs.unlink()
    extra.write_bytes(b'Keep this')
    page.click('#compile')
    doc = pdf(page, ['SecondDraft','RevisedSection'], 'red', doc)
    revised = main.read_bytes()
    history()
    preview()
    layout(page)
    # Editing a sibling after preview must invalidate the entire operation.
    body.write_bytes(b'LatestSection.\n')
    page.click('#ocCommitSnapshot')
    page.locator('#ocMessage', has_text='变化').wait_for()
    assert main.read_bytes() == revised and body.read_bytes() == b'LatestSection.\n'
    assert chart.read_bytes() == red and not refs.exists()
    page.click('#ocClose')

    history()
    preview()
    page.click('#ocCommitSnapshot')
    recover = page.locator('#ocRecovery button', has_text='查看回滚前快照')
    recover.wait_for()
    doc = pdf(page, ['FirstDraft','OriginalSection'], 'blue', doc)
    assert main.read_text(encoding='utf8') == MAIN and page.evaluate('cm.getValue()') == MAIN
    assert body.read_bytes() == b'OriginalSection.\r\n' and chart.read_bytes() == blue
    assert refs.read_bytes() == b'Bibliography' and extra.read_bytes() == b'Keep this'
    assert page.evaluate("project.files.includes('refs.bib')")
    assert not page.is_checked('#auto')

    # The pre-restore backup contains the concurrent edit captured by the
    # refreshed preview. An explicit prune must be confirmed in its own turn.
    recover.click()
    page.locator('#ocSnapshots button[aria-current]', has_text='自动备份').wait_for()
    page.locator('#ocPrune').wait_for()
    assert page.locator('.oc-snapshot-files .extra + code').inner_text() == 'refs.bib'
    page.click('#ocRestoreSnapshot')
    page.check('#ocPrune')
    assert not page.is_visible('#ocCommitSnapshot')
    assert page.locator('.oc-snapshot-files .remove + code').inner_text() == 'refs.bib'
    page.click('#ocRestoreSnapshot')
    assert '将移除' in page.inner_text('.oc-snapshot-confirm')
    page.click('#ocCommitSnapshot')
    page.locator('#ocHistory').wait_for(state='hidden')
    pdf(page, ['SecondDraft','LatestSection'], 'red', doc)
    assert main.read_bytes() == revised and body.read_bytes() == b'LatestSection.\n'
    assert chart.read_bytes() == red and not refs.exists()
    assert not page.evaluate("project.files.includes('refs.bib')")
    assert extra.read_bytes() == b'Keep this'

    history()
    named = page.locator(f'#ocSnapshots button[data-key="{key}"]')
    named.click()
    page.locator('#ocSnapshotDetail strong', has_text=NAME).wait_for()
    page.click('#ocDeleteSnapshot')
    page.locator('.oc-snapshot-confirm button', has_text='取消').click()
    assert named.count() == 1
    page.click('#ocDeleteSnapshot')
    page.click('#ocCommitSnapshot')
    named.wait_for(state='detached')
    assert page.locator('#ocSnapshots button', has_text='自动备份').count() == 2
    assert main.read_bytes() == revised and chart.read_bytes() == red
    page.click('#ocClose')
    page.close()
    assert not errors, errors
    print('Project snapshot, stale rejection, cross-file rollback, plotted PDF, backup, prune and deletion passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as driver:
        root = Path(temp).resolve()
        paper = root/'papers'/'Sample'
        paper.mkdir(parents=True)
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser.new_page(viewport=dict(width=1440,height=900)), url, paper)
