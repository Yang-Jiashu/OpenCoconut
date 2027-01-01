"""A page corner and the same corner of a floating image have different pixels."""
from pathlib import Path
import tempfile
import zlib

from playwright.sync_api import sync_playwright

from voice_visual_ai import INIT, local_editor, prepare, start
from tests.python.test_raster import _png


# The first page has a red square in its upper right. Figure 7 sits entirely
# below the page midpoint and has green and blue squares across its top.
PAPER = r"""\documentclass{article}
\usepackage{graphicx}
\pagestyle{empty}
\setcounter{figure}{6}
\begin{document}
\noindent Page marker\hfill\special{color push rgb 1 0 0}\rule{54pt}{54pt}\special{color pop}
\begin{figure}[!b]
\centering\includegraphics[width=240pt]{chart.png}
\caption{A single chart.}
\end{figure}
\clearpage
\begin{figure}[!h]
\centering\includegraphics[width=180pt]{other.png}
\caption{First result.}
\end{figure}
\begin{figure}[!h]
\centering\includegraphics[width=180pt]{chart.png}
\caption{Second result.}
\end{figure}
\end{document}
"""


def chart(swap=False):
    white, green, blue = b'\xff\xff\xff', b'\x00\xff\x00', b'\x00\x00\xff'
    left, right = (blue, green) if swap else (green, blue)
    blank = b'\0' + white*120
    row = b'\0' + white*6 + left*20 + white*68 + right*20 + white*6
    return _png(zlib.compress(blank*6 + row*20 + blank*38), w=120, h=64, color=2)


def pixels(page, voice=False):
    # Decode the outgoing JPEG directly. The mock's observation and the
    # displayed page/figure label cannot make an incorrect crop pass.
    return page.evaluate("""async voice => {
        const image = new Image()
        if (voice) {
            const prompt = prompts().at(-1)
            const frame = mockMini.events[mockMini.events.indexOf(prompt)-1]
            if (frame.type!=='input.append') throw Error('Missing voice image')
            image.src = 'data:image/jpeg;base64,' + frame.input.video_frames[0]
        } else {
            const [first, check] = vis.calls.slice(-2)
            if (!first.image.startsWith('data:image/jpeg;base64,') || first.image!==check.image)
                throw Error('Expected a single JPEG and a review of that same crop')
            image.src = first.image
        }
        await image.decode()
        const canvas = document.createElement('canvas')
        canvas.width = canvas.height = 160
        const ctx = canvas.getContext('2d')
        ctx.drawImage(image,0,0,160,160)
        const data = ctx.getImageData(0,0,160,160).data
        const counts = {red:0,green:0,blue:0}
        for (let i=0;i<data.length;i+=4) {
            const [r,g,b] = [data[i],data[i+1],data[i+2]]
            if (r>180 && g<80 && b<80) counts.red++
            if (g>180 && r<80 && b<80) counts.green++
            if (b>180 && r<80 && g<80) counts.blue++
        }
        return counts
    }""", voice)


def automatic(page, url):
    # The model can supply a guessed tool target. Verify the final frame
    # handed to MiniCPM, including its resize and padding.
    page.add_init_script(INIT)
    page.set_default_timeout(15000)

    def enable(p):
        p.check('#voiceAutoContext')
        p.evaluate("""window.prompts = () => mockMini.events.filter(e =>
          e.type==='input.standalone_event' && e.content.includes('看图任务 request='))""")

    tool, command = start(page, url, configure_writer=enable)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2', timeout=60000)

    def frame(question, color):
        count = page.evaluate('prompts().length')
        command('explain_paper', target='图1', question=question)
        page.wait_for_function('n=>prompts().length===n+1', arg=count)
        counts = pixels(page, voice=True)
        assert counts[color] > 100 and sum(counts.values()) == counts[color], (question, counts)
        token = page.evaluate("prompts().at(-1).content.match(/request=([0-9a-f]+)/)[1]")
        assert 'error' not in tool('report_visual', request=token, certain=True,
                                   observation='方块。', evidence='有一个实心方块。')

    frame('第一页右上角是什么？', 'red')
    frame('第一页图上的右上角是什么？', 'blue')
    frame('那它左上角呢？', 'green')
    result = command('explain_paper', target='第二页', question='第二页图上的右上角是什么？')
    assert '图号' in result.get('status', '') and page.evaluate('prompts().length') == 3, result
    frame('第一张', 'green')
    page.click('#voiceStop')
    print('Automatic voice frame, misleading hint and page-local clarification passed')


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.add_init_script(INIT)
    page.set_default_timeout(15000)
    start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2', timeout=60000)

    def ask(text, color=None, local=False):
        before = page.evaluate('vis.calls.length')
        count = page.evaluate('spoken.length')
        page.fill('#voiceQuestion', text)
        page.locator('#voiceQuestion').press('Enter')
        page.wait_for_function('n=>spoken.length>n', arg=count)
        answer = page.inner_text('#voiceAnswer')
        sent = page.evaluate('vis.calls.length') - before
        if color is None:
            assert sent == 0 and not page.is_visible('#voiceVisualSend'), (text, answer, sent)
            if local:
                assert '未发送图片' in answer, answer
                return
            assert '图' in answer and ('图号' in answer or '第几' in answer), answer
            return
        assert sent == 2, (text, answer, sent)
        counts = pixels(page)
        assert counts[color] > 100 and sum(counts.values()) == counts[color], (text, counts)

    ask('第一页右上角有什么标志？', 'red')
    assert '页内区域' in page.inner_text('#voiceVisualBasis')
    ask('第一页图上的右上角有什么标志？', 'blue')
    assert '图内区域' in page.inner_text('#voiceVisualBasis')
    ask('那它左上角呢？', 'green')
    ask('第二页图上的右上角有什么标志？不要发图')
    ask('第二张', local=True)
    ask('第二页图上的右上角有什么标志？')
    ask('第二张', 'blue')
    ask('第二页第一张图的右上角有什么标志？', 'green')
    ask('第二页第二张图的右上角有什么标志？', 'blue')
    # Remember the verified geometry, never the image or a generated answer.
    before = page.evaluate('vis.calls.length')
    page.get_by_role('button', name='保存这个 PDF 区域', exact=True).click()
    page.locator('#memoryBody textarea').fill('Check second chart')
    page.locator('#memoryBody').get_by_role('button', name='保存到本机').click()
    page.locator('#memoryBody').get_by_role('button', name='定位 PDF').wait_for()
    record, = page.evaluate("api('documentMemory',{command:'list'})")
    assert record['quote'] == '' and record['note'] == 'Check second chart'
    anchor, = record['anchors']
    assert anchor['page'] == 2 and anchor['kind'] == 'pdf' and len(anchor['edition']) == 64
    assert page.evaluate('vis.calls.length') == before
    page.click('#memoryClose')
    assert page.evaluate('cm.getValue()') == PAPER
    assert not errors, errors
    page.click('#voiceStop')
    print('Page and figure JPEGs, follow-up, ambiguity and page-local figure order passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        project = root/'papers'/'Regions'
        project.mkdir(parents=True)
        (project/'main.tex').write_text(PAPER, encoding='utf8')
        (project/'chart.png').write_bytes(chart())
        (project/'other.png').write_bytes(chart(swap=True))
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1380, height=870)), url)
            automatic(browser.new_page(viewport=dict(width=1380, height=870)), url)
