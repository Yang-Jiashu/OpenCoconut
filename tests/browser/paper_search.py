"""Offline keyboard navigation, actual LaTeX, SyncTeX and a multi-file paper."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


MAIN = r"""\documentclass{article}
\begin{document}
\section{Introduction}
Our calibration measurements appear in Figure~\ref{fig:curve}.
\input{intro}
\newpage
\input{study}
\end{document}
"""
STUDY = r"""\section{Methods}
The sentinel cohort used 37 sensors.

The control cohort used 91 sensors.
\begin{figure}[h]
\centering
\rule{72pt}{30pt}
\caption{Calibration curve.}\label{fig:curve}
\end{figure}
"""


def exercise(page, url, sample):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    page.set_default_timeout(10000)
    page.goto(url)
    page.locator('.projectOpen').click()
    page.wait_for_function("file==='main.tex'")
    page.uncheck('#auto')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2', timeout=60000)
    page.evaluate("""() => {
        const original = api
        window.calls = []
        window.api = (op,args,...rest) => {
            calls.push([op,args?.files || [args?.file]])
            if (/^(ai|voiceAsr|voiceStart)/.test(op)) throw Error('unexpected provider')
            return original(op,args,...rest)
        }
        cm.focus()
        cm.setCursor({line:3,ch:9})
    }""")
    query = page.locator('#paperQuery')
    options = page.locator('#paperResults button')

    def search(q):
        if not query.is_visible():
            page.keyboard.press('Control+Shift+f')
        query.fill(q)
        page.wait_for_function("!$('paperFeedback').textContent.includes('正在检索')")
        assert options.count(), (q, page.inner_text('#paperFeedback'))
        return options.all_text_contents()

    page.click('#paperSearchOpen')
    page.evaluate("""() => {
        const original = window.sourceMapForBuild
        window.sourceMapForBuild = async token => {
            window.sourceMapForBuild = original
            await new Promise(resolve=>{window.releaseMap=resolve})
            return original(token)
        }
    }""")
    rows = search('图 1')
    assert 'Calibration curve.' in rows[0] and 'study.tex' in rows[0], rows
    assert len(rows)==2 and 'main.tex' in rows[1] and 'Figure 1' in rows[1], rows
    page.wait_for_function('!!window.releaseMap')
    page.evaluate('releaseMap()')
    options.nth(2).wait_for()
    assert 'PDF 第 2 页' in options.nth(2).inner_text()
    assert page.evaluate("calls.filter(([op])=>op==='voiceSourceBatch').length===1")
    assert page.evaluate("file==='main.tex' && cm.getCursor().ch===9")
    query.press('ArrowUp')
    query.press('Enter')
    page.wait_for_function("!$('paperSearch').open && $('pages').scrollTop>100")
    assert 'Calibration curve.' in search('本页第一张图')[1]
    assert 'Calibration curve.' in search('第 2 页第一张图')[1]
    assert 'sentinel' in search('sentinel')[0]
    query.press('Enter')
    page.wait_for_function("file==='study.tex' && cm.getCursor().ch===4 && document.querySelector('.paper-hit')")
    assert not page.evaluate('cm.somethingSelected()')
    page.keyboard.type('new ')
    assert 'The new sentinel cohort used 37 sensors.' in page.evaluate('cm.getValue()')
    page.evaluate('cm.undo()')
    page.click('#paperBack')
    page.wait_for_function("file==='main.tex' && cm.getCursor().line===3 && cm.getCursor().ch===9")
    assert '91 sensors' in search('第 2 节第 2 段')[0]
    assert '第 4 行' in search('study.tex:4')[0]
    assert 'PDF 第 2 页' in search('#2')[0]
    assert 'study.tex' in search('fig:curve')[0]
    # An old response arriving after a fresh query must not redraw the list
    # or jump to a file, even when transport cancellation is ignored.
    page.evaluate("""() => {
        const original=api
        window.api = async (op,args,...rest) => {
            if (op !== 'voiceSourceStamps') return original(op,args,...rest)
            window.api = original
            const response = await original(op,args,...rest)
            await new Promise(resolve=>{window.releaseSearch=resolve})
            return response
        }
    }""")
    query.fill('sentinel')
    query.press('Enter')
    page.wait_for_function('!!window.releaseSearch')
    assert 'PDF 第 1 页' in search('#1')[0]
    page.evaluate('releaseSearch()')
    page.wait_for_function("() => new Promise(resolve=>requestAnimationFrame(()=>resolve(true)))")
    assert query.is_visible() and 'PDF 第 1 页' in options.first.inner_text()
    assert page.evaluate("file==='main.tex'")
    query.fill('impossiblexyz')
    page.wait_for_function("$('paperFeedback').textContent.includes('没有匹配')")
    assert not options.count()
    query.press('Escape')
    page.wait_for_function("!$('paperSearch').open")
    assert page.evaluate("!calls.some(([op,files])=>['read','voiceSourceBatch'].includes(op) && files.includes('orphan.tex'))")
    assert page.evaluate("!calls.some(([op])=>/^(ai|voiceAsr|voiceStart)/.test(op)) && $('voicePanel').hidden")

    # Reject an outdated result before switching files. Returning after a
    # successful second jump keeps the original cursor and undo history.
    assert '37 sensors' in search('sentinel')[0]
    (sample/'study.tex').write_text(STUDY.replace('37','842'), encoding='utf8')
    query.press('Enter')
    page.wait_for_function("$('paperFeedback').textContent.includes('变化')")
    assert page.evaluate("file==='main.tex'")
    query.press('Escape')
    page.wait_for_function("!$('paperSearch').open")
    page.evaluate("cm.replaceRange('unsavedword ',{line:3,ch:0}); cm.setCursor({line:3,ch:4}); cm.focus()")
    assert 'unsavedword' in search('unsavedword')[0]
    query.fill('sentinel')
    query.press('Enter')
    page.wait_for_function("file==='study.tex' && cm.getLine(cm.getCursor().line).includes('842')")
    page.click('#paperBack')
    page.wait_for_function("file==='main.tex' && cm.getCursor().ch===4")
    assert 'unsavedword' in page.evaluate('cm.getValue()')
    page.evaluate("cm.undo()")
    assert page.evaluate('cm.getValue()') == MAIN
    page.keyboard.press('Control+f')
    page.locator('#findBar').wait_for()
    page.click('#closeFind')
    page.set_viewport_size(dict(width=640,height=550))
    for _ in range(4):
        page.click('#uiPlus')
    search('cohort')
    assert page.evaluate("""() => {
        const d=$('paperSearch'), b=d.getBoundingClientRect()
        return b.left>=0 && b.top>=0 && b.right<=innerWidth+1 && b.bottom<=innerHeight+1 &&
            d.scrollWidth<=d.clientWidth+1 && $('paperResults').clientHeight>40
    }""")
    assert not errors, errors
    print('Local paper search, figure, reference, PDF, stale result, return, undo and layout passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Paper'
        sample.mkdir(parents=True)
        for name, body in [('main', MAIN), ('study', STUDY), ('intro', 'All trials were blinded.'),
                           ('orphan', 'The sentinel cohort used private data.')]:
            (sample/(name+'.tex')).write_text(body, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser.new_page(viewport=dict(width=1340,height=850)), url, sample)
