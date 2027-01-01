"""Local document navigation against a compiled PDF, no voice session or network.

Pass --archive with a trusted 93-page Llama 3 ZIP to exercise the real report.
"""
import argparse
import os
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor
from backend import package, server

MAIN = r"""\documentclass{article}
\usepackage{hyperref}
\begin{document}
\section{Overview}
Contact: \url{https://example.org/contact}\par
Website: \url{https://example.org/paper}\par
See \ref{sec:methods} for details. Source \cite{alpha}.
\clearpage
\section{Methods}\label{sec:methods}
References are discussed here.
\clearpage
\begin{thebibliography}{9}
\bibitem{alpha} Alpha et al. A short introduction to document navigation. 2025.
\end{thebibliography}
\end{document}
"""


def exercise(page, url, report):
    errors, external = [], []

    def local(route):
        if route.request.url.startswith(url + '/'):
            route.continue_()
        else:
            external.append(route.request.url)
            route.abort()

    page.route('**/*', local)
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_default_timeout(15000)
    page.goto(url)
    page.click('.projectOpen')
    page.wait_for_function("project && file && !cm.getOption('readOnly')")
    page.uncheck('#auto')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('n=>!busy && compiled===revision && preview.numPages===n',
                           arg=93 if report else 3, timeout=90000)
    page.evaluate("""() => {
        const before = api
        window.lookups = []
        window.api = (op,...args) => {
            if (/^(ai|voice|read)/.test(op)) lookups.push(op)
            return before(op,...args)
        }
        window.before = [file,revision,cm.getValue()]
    }""")
    query = page.locator('#paperQuery')
    rows = page.locator('#paperResults button')

    def search(phrase, number, evidence=''):
        if not query.is_visible():
            page.click('#paperSearchOpen')
        query.fill(phrase)
        page.wait_for_function("!$('paperFeedback').textContent.includes('正在检索')")
        choices = rows.all_text_contents()
        assert len(choices) == 1, (phrase, choices, page.inner_text('#paperFeedback'))
        assert f'PDF 第 {number} 页' in choices[0] and evidence in choices[0], (phrase, choices)
        assert not rows.locator('a').count()

    def jump(phrase, number, evidence=''):
        search(phrase, number, evidence)
        query.press('Enter')
        page.wait_for_function("""n => !$('paperSearch').open && preview.proofPage()===n &&
            $('pages').children[n-1].matches('.voice-region[data-state=ready]')""", arg=number)
        return page.evaluate("""() => document.querySelector('.voice-region').style
            .getPropertyValue('--voice-region').trim().split(/\s+/).map(parseFloat)""")

    start = 76 if report else 3
    link = 'https://llama.meta.com/' if report else 'https://example.org/paper'
    ref = jump('跳转到引用的第一页', start)
    website = jump('定位第一页里边的 Website 那个链接', 1, link)
    cite = jump('正文第一处引用', 1)
    assert website != cite and ref != cite
    if report:
        # The report has a table cross-reference above the first citation.
        assert 43 < website[0] < 47 and 76 < cite[0] < 80, (website, cite)
        assert 8 < ref[0] < 11, ref
        jump('参考文献的第二页', 77)
        entry = jump('正文第一处引用对应的文献条目', 90, 'Touvron')
        assert 40 < entry[0] < 45, entry
        print('Confirmed second bibliography page 77 and first reference destination 90', flush=True)
    jump('第一页查找“Website”', 1, 'Website')
    page.click('#paperSearchOpen')
    query.fill('第1页不存在的链接')
    page.wait_for_function("!$('paperFeedback').textContent.includes('正在检索')")
    assert not rows.count() and '链接' in page.inner_text('#paperFeedback')
    assert page.evaluate('!lookups.length && $("voicePanel").hidden'), page.evaluate('lookups')
    print('Matched bibliography, website and citation', start, ref, website, cite, flush=True)

    # A current-page match cannot jump after the user scrolls away.
    search('本页的 Website 链接', 1, link)
    page.evaluate("$('pages').scrollTop = $('pages').children[1].offsetTop")
    page.wait_for_function('preview.proofPage()===2')
    query.press('Enter')
    page.wait_for_function("$('paperFeedback').textContent.includes('变化')")
    assert query.is_visible() and not rows.count() and page.evaluate('preview.proofPage()===2')
    # A new edition invalidates a result even if PDF.js reuses sheet nodes.
    search('第一页的 Website 链接', 1, link)
    page.evaluate("$('pages').dataset.documentId += '-new'")
    query.press('Enter')
    page.wait_for_function("$('paperFeedback').textContent.includes('变化')")
    assert query.is_visible() and not rows.count() and page.evaluate('preview.proofPage()===2')
    jump('第一页的 Website 链接', 1, link)
    page.evaluate("$('pages').scrollTop = $('pages').children[1].offsetTop")
    page.wait_for_function("!document.querySelector('.voice-region')", timeout=2500)
    search('#1', 1)
    query.press('Enter')
    page.wait_for_function("!$('paperSearch').open && preview.proofPage()===1")
    assert page.evaluate('file===before[0] && revision===before[1] && cm.getValue()===before[2]')
    assert not errors and not external, (errors, external)
    print('Offline result, stale-page/edition rejection and plain page jump passed')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        with local_editor(root) as url, driver.chromium.launch(
                executable_path=os.getenv('OPENCOCONUT_TEST_CHROMIUM')) as browser:
            if args.archive:
                with args.archive.open('rb') as stream:
                    main = package.import_zip(args.archive.name, stream, args.archive.stat().st_size)
                assert main.is_relative_to(root/'papers') and main.name == 'paper.tex'
                server.project(main)
            else:
                project = root/'papers'/'Sample'
                project.mkdir(parents=True)
                (project/'main.tex').write_text(MAIN, encoding='utf8')
            exercise(browser.new_page(viewport=dict(width=1340, height=850)), url, bool(args.archive))
