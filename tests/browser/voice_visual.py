"""PDF navigation and one-frame MiniCPM turns. Real editor and PDF, synthetic speech."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from voice_guard import INIT, local_editor, speech, start


PAPER = r"""\documentclass{article}
\begin{document}
\noindent Figure 1 appears below. This is only a reference.
\newpage
\begin{figure}[h]
\centering
{\large Calibration Pipeline\par}
\medskip
\rule{200pt}{120pt}
\caption{Our instrument during calibration.}
\end{figure}
\newpage
\begin{figure}[h]
\centering
\rule{160pt}{100pt}
\caption{Temperature measurements.}
\end{figure}
\end{document}
"""


def exercise(browser, url, mode):
    page = browser.new_page(viewport=dict(width=1380, height=780))
    page.set_default_timeout(15000)
    page.add_init_script(INIT)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))

    def prepare(page):
        page.evaluate("""() => {
            const original = api
            window.texts = []
            window.api = async (op,args,...rest) => {
                if (op==='voiceAsrStatus') return {available:true}
                if (op==='voiceTranscribe') return {text:texts.shift()}
                if (op==='ai') throw Error('unexpected image provider')
                return original(op,args,...rest)
            }
            window.notices = () => mockMini.events.filter(e=>e.type==='input.standalone_event')
        }""")
        page.check('#voiceGrounding')
        assert page.input_value('#voiceVision') == 'local'
        if mode == 'voice':
            page.select_option('#voiceVision', mode)
        page.locator('#voiceStart:enabled').wait_for()
        assert page.is_checked('#voiceLocalASR')

    tool, _ = start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===3', timeout=60000)

    def ask(text):
        page.fill('#voiceQuestion', text)
        page.locator('#voiceQuestion').press('Enter')

    def say(text):
        page.evaluate('text=>texts.push(text)', text)
        speech(page)

    def answer(token):
        return tool('report_visual', request=token, certain=True, observation='黑色矩形。',
                    evidence='矩形的右上角为黑色')

    def task(count):
        page.wait_for_function('n=>notices().length===n', arg=count)
        return page.evaluate("""() => {
            const e = notices().at(-1), i = mockMini.events.indexOf(e)
            const shot = mockMini.events[i-1]
            if (shot.type!=='input.append' || shot.input.video_frames[0]===window.blank)
                throw Error('question was not preceded by the crop')
            return e.content.match(/看图任务 request=([0-9a-f]+)/)[1]
        }""")

    if mode == 'local':
        ask('第二张图右上角是什么图标？')
        page.locator('#voiceVisualLocate').wait_for()
        assert '第 3 页 · 图 2' in page.inner_text('#voiceAnswer')
        assert '未发送图像' in page.inner_text('#voiceAnswer')
        assert 'Temperature' in page.inner_text('#voiceVisualText')
        assert page.evaluate("!notices().length && !JSON.stringify(mockMini.events).includes('video_frames')")
        ask('图一和图二分别是什么？')
        assert '一次指定' in page.inner_text('#voiceAnswer')
        assert not page.is_visible('#voiceVisual')
    else:
        say('请问第一张图在哪一夜？')
        page.locator('#voicePassages button').first.wait_for()
        assert '第 2 页 · 图 1' in page.inner_text('#voiceAnswer')
        assert 'main.tex' in page.inner_text('#voicePassages')
        assert not page.is_visible('#voiceVisualLocate')
        assert page.locator('#pages .voice-region').get_attribute('data-page-number') == '2'
        page.locator('#pages .voice-region[data-state=ready]').wait_for()
        assert page.locator('#pages .voice-region').evaluate(
            "el=>getComputedStyle(el,'::before').borderTopStyle==='solid'")
        ask('图一的图注是什么？')
        page.wait_for_function("()=>$('voiceAnswer').textContent.includes('Our instrument')")
        assert page.evaluate("""() => {
            window.blank = mockMini.frames()[0].input.video_frames[0]
            return !notices().length && mockMini.frames().every(e=>e.input.video_frames[0]===blank)
        }""")
        say('图一右上角的图标是什么？不要发图')
        page.wait_for_function("()=>$('voiceAnswer').textContent.includes('本次未发送图片')")
        assert not page.is_visible('#voiceVisualLocate') and not page.is_visible('#voiceVisualSend')
        assert page.evaluate("!notices().length && mockMini.frames().every(e=>e.input.video_frames[0]===blank)")
        say('那它右上角的图标是什么？')
        first = task(1)
        assert '图 1 · 右上角' in page.inner_text('#voiceVisualTitle')
        assert page.evaluate("""async () => {
            const img = new Image(), c = document.createElement('canvas')
            img.src = 'data:image/jpeg;base64,'+mockMini.frames().find(e=>e.input.video_frames[0]!==blank).input.video_frames[0]
            await img.decode()
            const ctx = c.getContext('2d')
            ctx.drawImage(img,0,0,100,100)
            const pixels = ctx.getImageData(0,0,100,100).data
            return pixels.filter((v,i)=>i%4===0 && v<60).length>250
        }"""), 'expected the black rectangle in the transmitted crop'
        assert 'error' in answer('wrong')
        assert 'error' in tool('propose_edit', replacement='unrequested')
        assert 'status' in answer(first)
        page.wait_for_function("()=>$('voiceAnswer').textContent.includes('黑色矩形')")
        page.evaluate("injectReply('错误品牌')")
        page.wait_for_function("() => mockMini.frames().at(-1).input.video_frames[0]===blank")
        assert page.evaluate("""mockMini.frames().filter(e=>e.input.video_frames[0]!==blank).length===1 &&
            !played && !spoken.some(t=>t.includes('错误品牌'))""")
        ask('图二的图标是什么？')
        second = task(2)
        assert 'error' in answer(first)
        page.click('#voiceInterrupt')
        assert 'error' in answer(second)
        assert not page.is_visible('#voiceVisual') and not page.is_visible('#voiceAnswer')
        ask('图一的图标是什么？')
        third = task(3)
        page.evaluate("$('pages').scrollTop=0")
        page.locator('#voiceVisual').wait_for(state='hidden')
        assert 'error' in answer(third)
        ask('那它右上角的标志呢？')
        assert '指定图号或页码' in page.inner_text('#voiceAnswer')
        assert page.evaluate('notices().length===3')
        assert page.evaluate('!mockMini.invalid.length && cm.getValue()') == PAPER
    page.click('#voiceStop')
    assert not errors, errors
    page.close()
    print(mode, 'PDF figure scope and guarded MiniCPM image flow passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Visual'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(PAPER, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            for mode in ('voice', 'local'):
                exercise(browser, url, mode)
