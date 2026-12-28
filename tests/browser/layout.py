"""Optional Chromium/WebKit regression for wrapped lines, splitters and small windows."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(driver, url, engine='chromium'):
    browser = getattr(driver, engine).launch()
    page = browser.new_page(viewport={'width': 978, 'height': 904})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(url)
    page.locator('.projectOpen').click()
    page.wait_for_function("() => document.querySelector('.CodeMirror')?.CodeMirror.getLine(0).length")
    page.locator('#auto').uncheck()
    for width, height, zoom in [(978,904,100), (1280,720,150), (850,640,90), (640,550,100), (1500,870,120)]:
        page.set_viewport_size(dict(width=width, height=height))
        page.locator('#uiReset').click()
        for _ in range(abs(zoom - 100)//10):
            page.locator('#uiPlus' if zoom > 100 else '#uiMinus').click()
        page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))))')
        metrics = page.evaluate("""() => {
          const box = el => el.getBoundingClientRect()
          const root = document.querySelector('.CodeMirror')
          const cm = root.CodeMirror
          const line = root.querySelectorAll('.CodeMirror-code pre.CodeMirror-line')
          const range = document.createRange()
          range.selectNodeContents(line[1])
          const bottom = Math.max(...Array.from(range.getClientRects(), rect => rect.bottom))
          const buttons = [...document.querySelectorAll('header button:not([hidden]), #tools button')]
              .map(box).filter(b => b.width && b.height)
          const intersects = (a,b) => Math.min(a.right,b.right) - Math.max(a.left,b.left) > 1 &&
                                          Math.min(a.bottom,b.bottom) - Math.max(a.top,b.top) > 1
          return {overlap:Math.round(bottom-box(line[2]).top), lineCount:cm.lineCount(),
            collisions:buttons.filter((a,i)=>buttons.slice(i+1).some(b=>intersects(a,b))).length,
            overshoot:document.documentElement.scrollWidth-innerWidth}
        }""")
        print(engine, width, height, zoom, metrics, flush=True)
        assert metrics['lineCount'] >= 4 and metrics['overlap'] <= 1, 'wrapped paragraph overlaps the next line'
        assert metrics['collisions'] == 0 and metrics['overshoot'] <= 1
    browser.close()
    assert not errors, errors


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'An example with a very long project name to test the toolbar'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text('\\documentclass{article}\\begin{document}\\begin{abstract}\n'
            + 'Each sample is independent. ' * 45 + '\n\\end{abstract}\n\\end{document}\n')
        with local_editor(root) as url:
            exercise(driver, url, sys.argv[1] if len(sys.argv)>1 else 'chromium')
