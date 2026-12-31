"""Real PDF pixels and guard state, simulated audio and vision assistant."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_guard import INIT, local_editor, start
from backend import ai_models


# Page one has a blue mark in the same place. On page two the red square
# shares a row with a green distractor and a column with another blue one.
PAPER = r"""\documentclass{article}
\pagestyle{empty}
\newcommand{\markbox}[1]{\special{color push rgb #1}\rule{50pt}{50pt}\special{color pop}}
\begin{document}
\noindent PrivateFirstPage\hfill\markbox{0 0 1}
\newpage
\noindent\markbox{0 1 0}\hfill\markbox{1 0 0}
\vfill
\noindent PrivateBottomText\hfill\markbox{0 0 1}
\end{document}
"""
QUESTION = '第2页右上角的标志是什么？'


def prepare(page):
    # Simulate a voice service that does not provide local ASR. It cannot
    # authorize a transmission by emitting a tool call of its own.
    page.evaluate("""() => {
        const original = api
        window.vis = {calls:[],mode:'ok'}
        window.api = async (op,args,...rest) => {
            if (op==='voiceAsrStatus') return {available:false}
            if (op==='aiSettings') return {provider:'compatible',revision:'vision-config',
                model:'test-vision',baseUrl:'https://test.invalid/v1',hasKey:false}
            if (op!=='ai') return original(op,args,...rest)
            const mode = vis.mode
            vis.calls.push(args)
            if (args.prompt.includes('"supported"')) {
                if (mode==='hold') {
                    vis.signal = rest[1]
                    await new Promise(resolve => { vis.release = resolve })
                }
                return JSON.stringify({supported:mode!=='reject'})
            }
            return JSON.stringify({certain:true, observation:mode==='ok' ? '红色正方形。' : '错误的蓝色商标。',
                evidence:mode==='ok' ? '红色块的四边长度相同' : '不可信的蓝色标签'})
        }
    }""")
    page.check('#voiceGrounding')
    assert page.input_value('#voiceVision') == 'local'
    page.select_option('#voiceVision', 'assistant')
    page.locator('#voiceStart:enabled').wait_for()
    assert not page.is_checked('#voiceLocalASR')


def check_crop(page):
    # Include the server's JPEG validation in this browser-level check.
    assert ai_models._image(page.evaluate('vis.calls[0].image'))
    # Decode the actual JPEG passed to the assistant. Neither a whole page
    # nor a thumbnail of the wrong page can satisfy these pixel checks.
    pixels = page.evaluate("""async () => {
        const img = new Image()
        img.src = vis.calls[0].image
        await img.decode()
        const canvas = document.createElement('canvas')
        canvas.width = canvas.height = 160
        const ctx = canvas.getContext('2d')
        ctx.drawImage(img,0,0,160,160)
        const data = ctx.getImageData(0,0,160,160).data
        let red=0, green=0, blue=0
        for (let i=0; i<data.length; i+=4) {
            const [r,g,b] = [data[i],data[i+1],data[i+2]]
            if (r>180 && g<80 && b<80) red++
            if (g>180 && r<80 && b<80) green++
            if (b>180 && r<80 && g<80) blue++
        }
        return {red,green,blue}
    }""")
    assert pixels['red'] > 100 and pixels['green'] == pixels['blue'] == 0, pixels


def exercise(page, url):
    page.set_default_timeout(18000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    tool, command = start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2', timeout=60000)

    def ask(mode='ok'):
        page.evaluate('mode => { vis.mode=mode; vis.release=null }', mode)
        page.fill('#voiceQuestion', QUESTION)
        page.locator('#voiceQuestion').press('Enter')

    command('explain_paper',target='第2页',question='右上角的标志是什么？')
    page.locator('#voiceVisualSend').wait_for()
    assert '第 2 页 · 右上角' in page.inner_text('#voiceVisualTitle')
    assert page.evaluate('!vis.calls.length && !spoken.length')
    assert 'error' in tool('propose_edit',replacement='Unexpected')
    assert not page.is_visible('#voiceProposal')
    ask()
    page.wait_for_function('spoken.length===1')
    assert page.evaluate("""question => {
        const [first,check] = vis.calls
        return vis.calls.length===2 && vis.calls.every(args =>
            Object.keys(args).sort().join(',')==='image,prompt,revision' &&
            args.revision==='vision-config' && args.prompt.includes(question) &&
            !/PrivateFirstPage|PrivateBottomText|documentclass/.test(args.prompt)) &&
            first.image.startsWith('data:image/jpeg;base64,') &&
            first.image===check.image && first.image===document.querySelector('#voiceVisualImage').src &&
            check.prompt.includes('红色正方形')
    }""", QUESTION)
    check_crop(page)
    answer = page.inner_text('#voiceAnswer')
    assert '第 2 页' in answer and '右上角' in answer and '红色正方形' in answer, answer
    assert '红色块' in page.inner_text('#voiceVisualText')
    assert page.locator('#pages [data-page-number="2"]').evaluate("el=>el.classList.contains('voice-region')")

    ask('reject')
    page.wait_for_function('spoken.length===2')
    assert page.evaluate('vis.calls.length===4')
    assert '没能核实' in page.inner_text('#voiceAnswer')
    assert '蓝色' not in page.inner_text('#voiceVisualText') + page.inner_text('#voiceAnswer')
    assert page.evaluate('cm.getValue()') == PAPER

    # A late affirmative review must not speak after either user action,
    # even if the transport ignores cancellation and returns its answer.
    for expected in (6, 8):
        ask('hold')
        page.wait_for_function("() => !!vis.release")
        if expected == 6:
            page.click('#voiceInterrupt')
        else:
            page.evaluate("cm.replaceRange('% edited', {line:0,ch:0})")
        page.evaluate("""async () => {
            vis.release()
            injectReply('错误的蓝色商标。')
            await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))
        }""")
        assert page.evaluate('vis.signal.aborted && spoken.length===2 && played===0')
        assert page.evaluate('vis.calls.length') == expected
        assert not page.is_visible('#voiceAnswer') and not page.is_visible('#voiceVisual')
    ask()
    page.wait_for_function("spoken.length===3")
    assert '编译成功' in page.inner_text('#voiceAnswer')
    assert page.evaluate("""() => vis.calls.length===8 && !spoken.some(t=>t.includes('蓝色')) &&
        !/PrivateFirstPage|PrivateBottomText|data:image/.test(JSON.stringify(mockMini.events))""")
    assert not errors, errors
    page.click('#voiceStop')
    print('PDF quadrant pixels, assistant review, scope isolation and stale visual rejection passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Visual'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(PAPER, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1380,height=870)),url)
