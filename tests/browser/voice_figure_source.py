"""Cross-file floats. Actual LaTeX and SyncTeX, no real microphone or provider."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from voice_guard import INIT, local_editor, start
from backend import compiler


MAIN = r"""\documentclass{article}
\usepackage{graphicx,caption}
\begin{document}
Cover
\newpage
\pagenumbering{roman}
\setcounter{figure}{6}
As shown in Figure~\ref{fig:result}, accuracy improved by 37 percent.
\newpage
\input{study}
\clearpage
\setcounter{figure}{0}
\begin{figure}[h]
\rule{72pt}{32pt}
\caption{First experiment.}\label{fig:main}
\end{figure}
\clearpage
\setcounter{figure}{0}
\begin{figure}[h]
\rule{72pt}{32pt}
\caption{Appendix experiment.}\label{fig:extra}
\end{figure}
\clearpage
\begin{figure}[h]
\caption[]{Excluded from the list.}\label{fig:unlisted}
\end{figure}
\begin{figure}[h]
\caption{Last listed figure.}\label{fig:last}
\end{figure}
\end{document}
"""
CHILD = r"""\begin{figure}[h]
\centering
\includegraphics[width=60pt]{plots/curve.pdf}
\caption[Overview]{Calibration for the \textbf{test} set.}
\label{fig:result}
\end{figure}
"""


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(14000)
    page.add_init_script(INIT)

    def prepare(page):
        page.evaluate("""() => {
            const original = api
            window.ops = []
            window.api = async (op,args,...rest) => {
                ops.push(op)
                if (op === 'voiceAsrStatus') return {available:true}
                if (op === 'ai') throw Error('unexpected model')
                return original(op,args,...rest)
            }
        }""")
        page.check('#voiceGrounding')
        page.select_option('#voiceVision', 'voice')
        page.locator('#voiceStart:enabled').wait_for()

    start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===6', timeout=60000)
    page.evaluate("""() => {
        ops.length=0
        window.resolvedPages=[]
        for (const [obj,key] of [[VoicePDF,'resolve'],[VoicePDF,'passage'],[VoiceTools,'pageImage']]) {
            const original = obj[key]
            obj[key] = (...args) => {
                ops.push(key)
                if (key==='resolve') resolvedPages.push(args[0].target.page)
                return original(...args)
            }
        }
    }""")

    def ask(text):
        page.fill('#voiceQuestion', text)
        count = page.evaluate('spoken.length')
        page.locator('#voiceQuestion').press('Enter')
        page.wait_for_function('n=>spoken.length>n', arg=count)
        answer = page.inner_text('#voiceAnswer')
        print(text, answer[:150])
        return answer

    assert '多处' in ask('图1的代码在哪里？')
    assert page.evaluate("resolvedPages") == []
    assert 'First experiment.' in ask('第4页图1的图注是什么？')
    assert 'Appendix experiment.' in ask('第5页图1的图注是什么？')
    assert page.evaluate("resolvedPages") == [4, 5]
    assert 'main.tex' in ask('第三张图的代码在哪里？')
    assert 'Appendix experiment.' in ask('它的图注呢？')
    assert 'Excluded from the list.' in ask('第四张图的图注是什么？')
    assert 'Last listed figure.' in ask('第五张图的图注是什么？')
    assert '第 3 页 · 图 7' in ask('第一张图在哪一页？')
    assert 'Calibration for the test set.' in ask('它的图注写了什么？')
    assert 'plots/curve.pdf' in ask('请问它用的图片文件是哪个？')
    assert 'Calibration for the test set.' in ask('图7的图注里有没有提到 Logo？')
    assert 'study.tex 第 1 行' in ask('图七的代码在哪里？')
    assert 'main.tex 第 8 行' in ask('正文哪里引用了图7？')
    assert '37 percent' in ask('图七显示了哪些结果？')
    assert 'fig:result' in page.inner_text('#voiceVisualText')
    assert page.locator('#voicePassages button').count() == 2
    assert page.evaluate("ops.filter(op=>op==='read').length===1 && ops.filter(op=>op==='sync').length===1"), page.evaluate('ops')
    page.locator('#voicePassages button').last.click()
    page.wait_for_function("file==='main.tex' && cm.getSelection().includes('37 percent')")
    assert '已定位' in ask('定位到图7的源码')
    page.wait_for_function("file==='study.tex' && cm.getSelection().includes('fig:result')")
    assert page.evaluate('cm.getSelection()') == CHILD.strip()
    assert 'Calibration for the test set.' in ask('它的图注呢？')
    assert page.evaluate("resolvedPages.slice(2).every(n=>n===3)"), page.evaluate('resolvedPages')
    assert page.evaluate("!ops.some(op=>['ai','pageImage','passage'].includes(op))"), page.evaluate('ops')
    assert page.evaluate("!mockMini.events.some(e=>e.type==='input.standalone_event')")
    assert not page.is_visible('#voiceVisualImage')
    # Uncompiled drafts may use source order but not obsolete printed numbers.
    page.evaluate("""() => {
        const at = cm.getValue().indexOf('Calibration')
        cm.replaceRange('Revised',cm.posFromIndex(at),cm.posFromIndex(at+11))
    }""")
    assert page.evaluate("compiled !== revision")
    assert 'Revised' in ask('第一张图的图注是什么？')
    assert '编译成功' in ask('图7在哪一页？')
    page.evaluate("cm.setCursor(0,0)")
    page.fill('#voiceQuery', '第一张图')
    page.locator('#voiceQuery').press('Enter')
    page.wait_for_function("cm.getSelection().includes('Revised')")
    page.click('#voiceStop')
    assert not errors, errors
    print('Source-only paths, citations, physical page and draft guards passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Figures'
        (sample/'plots').mkdir(parents=True)
        drawing = root/'curve.tex'
        drawing.write_text(r'\documentclass{article}\begin{document}Curve\end{document}', encoding='utf8')
        pdf = compiler.build(drawing, strict=True).path
        try:
            (sample/'plots'/'curve.pdf').write_bytes(pdf.read_bytes())
        finally:
            pdf.unlink()
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'study.tex').write_text(CHILD, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1400,height=850)), url)
