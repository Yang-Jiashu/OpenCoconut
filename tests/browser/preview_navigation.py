"""Exercise real divider drags, rapid jumps and PDF.js text in a temporary paper."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url) else r.abort())
    page.goto(url)
    page.locator('.projectOpen').click()
    page.wait_for_function("file==='main.tex'")
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && preview.numPages===64', timeout=60000)
    page.evaluate("""() => {
        const p = preview, paint = p.paint, root = p.root
        window.paints = []
        p.paint = function(slot, pdfPage, ...args) {
            paints.push(pdfPage.pageNumber)
            return paint.call(this,slot,pdfPage,...args)
        }
        window.jump = n => {
            const sheet = root.children[n-1]
            root.scrollTop = sheet.offsetTop + Math.round(sheet.offsetHeight * .06)
        }
        window.ready = n => {
            const sheet = root.children[n-1]
            return sheet.dataset.state === 'ready' && sheet.querySelector('.textLayer span') &&
                !p.fallback.size && [...p.active.values()].every(s => s.ready)
        }
        jump(18)
    }""")
    page.wait_for_function('ready(18)')
    page.evaluate("""() => {
        window.startAnchor = preview.anchor()
        window.originalCanvas = preview.root.children[17].querySelector('canvas')
        paints.length = 0
    }""")
    bounds = page.locator('.pane-divider').last.bounding_box()
    x = bounds['x'] + bounds['width']/2
    y = bounds['y'] + bounds['height']/2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 140, y, steps=24)
    page.wait_for_function("preview.root.children[17].dataset.state==='resizing'")
    assert page.evaluate("""() => {
        const sheet = preview.root.children[17]
        return !paints.length && originalCanvas.width && sheet.firstChild === originalCanvas &&
            !sheet.querySelector('.textLayer') && !preview.active.size
    }""")
    page.mouse.up()
    page.wait_for_function('ready(18)')
    assert page.evaluate("""() => {
        const anchor = preview.anchor()
        return anchor.index===17 && Math.abs(anchor.offset-startAnchor.offset)<.003 &&
            paints.filter(n=>n===18).length===1 && originalCanvas.width===0 &&
            preview.root.children[17].querySelector('canvas').dataset.renderId===preview.root.dataset.renderId
    }""")

    # Two long jumps before a stationary frame must prioritize the destination.
    # No timer is required to test the queue. Record the actual getPage calls.
    fetched = page.evaluate("""() => {
        const p = preview, get = p.doc.getPage, fetched = []
        p.doc.getPage = function(n) { fetched.push(n); return get.call(this,n) }
        jump(31)
        p.layout()
        fetched.length = 0
        jump(49)
        p.layout()
        p.doc.getPage = get
        return fetched
    }""")
    assert fetched == [49], fetched
    page.wait_for_function("ready(49) && preview.root.children[49].dataset.state==='ready'")
    assert page.evaluate("preview.proofPage() === 49 && !preview.root.children[17].childElementCount")
    assert not errors, errors
    print('Divider bitmap reuse, exact scroll anchor, jump prioritization and resumed prefetch passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Preview'
        sample.mkdir(parents=True)
        (sample / 'main.tex').write_text(
            '\\documentclass{article}\n\\begin{document}\n' +
            '\n\\newpage\n'.join('A different page %d.' % n for n in range(1, 65)) +
            '\n\\end{document}\n', encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser.new_page(viewport=dict(width=1500, height=760)), url)
