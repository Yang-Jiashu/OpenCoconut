"""Optional Chromium/WebKit regression for CodeMirror writing tools in an isolated project."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(driver, url, engine='chromium'):
    browser = getattr(driver, engine).launch()
    page = browser.new_page(viewport={'width': 1240, 'height': 820})
    page.set_default_timeout(6000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.goto(url)
    page.locator('.projectOpen').click()
    page.wait_for_function("() => document.querySelector('.CodeMirror')?.CodeMirror.getLine(2) === 'Intro'")
    page.locator('#auto').uncheck()
    editor = page.locator('.CodeMirror')
    popup = page.locator('#writingHints')
    selected = popup.locator('[aria-selected=true] b')

    def end_of_line(n):
        editor.evaluate("""(el, n) => {
          const cm = el.CodeMirror
          cm.focus()
          cm.setCursor({line:n, ch:cm.getLine(n).length})
          cm.scrollIntoView(cm.getCursor(), 10)
        }""", n)

    def line(n):
        return editor.evaluate('(el, n) => el.CodeMirror.getLine(n)', n)

    def resize(width, height):
        page.set_viewport_size(dict(width=width, height=height))
        page.evaluate('() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))')

    def check_popup():
        popup.wait_for(state='visible')
        box = popup.bounding_box()
        size = page.viewport_size
        assert box['x'] >= 0 and box['x'] + box['width'] <= size['width'] + 1, box
        assert box['y'] >= 0 and box['y'] + box['height'] <= size['height'] + 1, box
        assert popup.evaluate('el => el.scrollWidth <= el.clientWidth + 1'), 'overflowing hints'

    end_of_line(2)
    page.keyboard.insert_text(r' \cite{demo')
    check_popup()
    assert selected.inner_text() == 'demoA'
    page.keyboard.press('ArrowDown')
    assert selected.inner_text() == 'demoB'
    page.keyboard.press('Enter')
    assert line(2) == r'Intro \cite{demoB}'
    popup.wait_for(state='hidden')

    # Cross-file reference in a wrapped paragraph on a small display.
    resize(640, 540)
    end_of_line(3)
    page.keyboard.insert_text(r' \ref{fig:')
    check_popup()
    assert selected.inner_text() == 'fig:architecture'
    page.keyboard.press('Escape')
    popup.wait_for(state='hidden')
    page.keyboard.press('Control+Space')
    check_popup()
    page.keyboard.press('Tab')
    assert line(3).endswith(r'\ref{fig:architecture}')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')

    # Long bibliography titles must wrap in the search dialog and truncate
    # in the small autocomplete window without causing horizontal overflow.
    page.keyboard.insert_text(r' \cite{demo')
    check_popup()
    popup.locator('[role=option]').first.click()
    assert line(3).endswith(r'\cite{demoA}')
    page.locator('#citations').click()
    page.locator('#citationQuery').fill('Short title')
    page.locator('#citationList [role=option]').first.wait_for()
    assert 'demoB' in page.locator('#citationList').inner_text()
    page.keyboard.press('Enter')
    assert line(3).endswith(r'\cite{demoB}')

    # Unmatched closing brace: move away, jump to the error, and correct it.
    resize(1240, 820)
    end_of_line(2)
    page.keyboard.insert_text('}')
    issue = page.locator('#writingIssues')
    issue.wait_for(state='visible')
    mark = editor.locator('.writing-error-line').first
    mark.wait_for(state='attached')
    color = mark.evaluate('el => getComputedStyle(el).backgroundColor.match(/[0-9]+/g).map(Number)')
    assert color[0] > color[1] and color[0] > color[2], color
    end_of_line(4)
    issue.click()
    pos = editor.evaluate('el => el.CodeMirror.getCursor()')
    assert pos['line'] == 2 and pos['ch'] == len(line(2)) - 1, pos
    page.keyboard.press('Delete')
    issue.wait_for(state='hidden')
    editor.locator('.writing-error-line').first.wait_for(state='detached')
    assert line(2) == r'Intro \cite{demoB}'

    page.locator('#projectTools').click()
    page.locator('[data-tool=stats]').click()
    stats = page.locator('#writingStats')
    stats.locator('.writing-files>div').first.wait_for()
    assert stats.locator('.writing-files>div').count() == 2
    assert 'chapters/body.tex' in stats.inner_text()
    assert 'backup.tex' not in stats.inner_text()
    assert '365 字词' in stats.inner_text(), stats.inner_text()
    pages = stats.locator('.writing-pages')
    if page.locator('#download').is_visible():
        number = page.locator('#pages .pdf-sheet').count()
        assert pages.inner_text() == f'上次成功编译的 PDF · {number} 页'
    else:
        assert pages.is_hidden()
    page.keyboard.press('Escape')
    stats.wait_for(state='hidden')
    # Search a freshly edited .bib without ever inserting TeX in that file.
    page.locator('#files').select_option('refs.bib')
    page.wait_for_function("() => document.querySelector('.CodeMirror').CodeMirror.getLine(0).startsWith('@article')")
    end_of_line(1)
    page.keyboard.insert_text('\n@book{draft,title={New draft}}')
    page.locator('#citations').click()
    page.locator('#citationQuery').fill('New draft')
    page.locator('#citationList [role=option]').first.wait_for()
    assert page.locator('#citationInsert').is_disabled()
    page.locator('#citationList [role=option]').first.click()
    assert line(2) == '@book{draft,title={New draft}}'
    page.locator('#citationClose').click()
    assert not errors, errors
    print(engine, 'cite/ref, wrapped lines, error navigation and project totals passed')
    browser.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Writing'
        (sample / 'chapters').mkdir(parents=True)
        (sample / 'main.tex').write_text('\\documentclass{article}\n\\begin{document}\nIntro\n'
            + 'sample words ' * 180 + '\n\\input{chapters/body}\n\\end{document}\n', encoding='utf-8')
        (sample / 'chapters' / 'body.tex').write_text(
            'Second chapter 细节 \\label{fig:architecture}\n', encoding='utf-8')
        (sample / 'chapters' / 'backup.tex').write_text('Not included.', encoding='utf-8')
        (sample / 'refs.bib').write_text(
            '@article{demoA,title={' + 'Long title ' * 60 + '}}\n@book{demoB,title={Short title}}',
            encoding='utf-8')
        with local_editor(root) as url:
            exercise(driver, url, sys.argv[1] if len(sys.argv) > 1 else 'chromium')
