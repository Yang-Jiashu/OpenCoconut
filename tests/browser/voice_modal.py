"""Ordinary MiniCPM call, real TeX and PDF.js, in-memory mic and model transport."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_guard import INIT
from voice_location import local_editor, speech, start


PAPER = r"""\documentclass{article}
\begin{document}
\noindent\special{color push rgb 1 0 0}\rule{36pt}{36pt}\special{color pop}\par
\begin{abstract}
We measure sensor drift in cold climates.
\end{abstract}
\input{study}
\par\vfill\hfill\special{color push rgb 1 0 0}\rule{36pt}{36pt}\special{color pop}
\newpage
\noindent\special{color push rgb 0 0 1}\rule{36pt}{36pt}\special{color pop}\par
\noindent The reference station recorded \number\numexpr600+37\relax\ samples during the winter.
\par\vfill\hfill\special{color push rgb 0 0 1}\rule{36pt}{36pt}\special{color pop}
\newpage
\begin{figure}[h]
\centering
\rule{200pt}{120pt}
\caption{Calibration apparatus.}
\end{figure}
\newpage
\thispagestyle{empty}\rule{10cm}{12cm}
\end{document}
"""
STUDY = r"""\section{Results}
We observed minimal drift after calibration.
% PrivateNote: not a finding
"""


def exercise(browser, url, automatic):
    page = browser.new_page(viewport=dict(width=1400, height=900))
    page.set_default_timeout(15000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.add_init_script(INIT)

    def prepare(p):
        assert not p.is_checked('#voiceAutoContext')
        if automatic:
            p.evaluate("""() => {
                const original = api
                window.cues = []
                window.api = async (op,args,...rest) => {
                    if (op === 'voiceAsrStatus') return {available:true}
                    if (op === 'voiceTranscribe') {
                        if (!args.audio.length) throw Error('empty audio')
                        return {text:cues.shift() || ''}
                    }
                    return original(op,args,...rest)
                }
            }""")
            p.check('#voiceAutoContext')
            p.locator('#voiceLocalPage').wait_for()
        assert not p.is_checked('#voiceGrounding') and not p.is_checked('#voiceParagraphs')
        p.evaluate("""() => {
            window.prompts = () => mockMini.events.filter(e => e.type === 'input.standalone_event' &&
                e.content.includes('看图任务 request='))
            window.snapshots = () => mockMini.frames().filter(e =>
                e.input.video_frames?.[0] !== mockMini.frames()[0].input.video_frames?.[0])
        }""")

    tool, command = start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===4', timeout=60000)

    paper = dict(target='全文', question='整篇论文讲了什么？')
    prose = dict(target='第二页', question='第二页提到了什么？')
    caption = dict(target='图一', question='图一的图注是什么？')
    picture = dict(target='图一', question='图一右上角的图标是什么？')

    def excerpts(query):
        result = command('explain_paper', **query)
        assert result.get('evidence'), result
        assert all(key not in str(result) for key in ('study.tex', 'main.tex', 'PrivateNote'))
        text = ''.join(item['text'] for item in result['evidence'])
        assert len(text) <= 6000
        return text

    def frame_token(count):
        page.wait_for_function('n=>prompts().length>=n', arg=count)
        assert page.evaluate('[prompts().length,snapshots().length]') == [count, count]
        return page.evaluate("""() => {
            const prompt = prompts().at(-1)
            if (mockMini.events[mockMini.events.indexOf(prompt)-1] !== snapshots().at(-1))
                throw Error('missing single frame before prompt')
            return prompt.content.match(/request=([0-9a-f]+)/)[1]
        }""")

    def request(count):
        result = command('explain_paper', **picture)
        assert 'status' in result and 'evidence' not in result, result
        return frame_token(count)

    def report(token):
        return tool('report_visual', request=token, certain=True,
                    observation='黑色矩形。', evidence='图中右上方是黑色块。')

    def check_page(number, outgoing):
        # Page 1 has two red marks, page 2 two blue ones, in opposite corners.
        # Decode the actual outgoing frame (or the local preview without consent).
        # A correct page number next to an empty, cropped or stale JPEG must fail.
        if outgoing:
            assert not page.is_visible('#voiceVisualSend')
            assert not page.is_visible('#voiceVisualImage')
            assert not page.evaluate("$('voiceVisualEvidence').open")
        else:
            page.locator('#voiceVisualImage').wait_for()
        marks = page.evaluate("""async outgoing => {
            const img = new Image()
            img.src = outgoing ? 'data:image/jpeg;base64,'+snapshots().at(-1).input.video_frames[0]
                               : document.querySelector('#voiceVisualImage').src
            await img.decode()
            const canvas = document.createElement('canvas')
            canvas.width = canvas.height = 160
            const ctx = canvas.getContext('2d')
            ctx.drawImage(img,0,0,160,160)
            return [0,80].map(offset => {
                const data = ctx.getImageData(offset,offset,80,80).data
                let red = 0, blue = 0
                for (let i=0; i<data.length; i+=4) {
                    if (data[i]>180 && data[i+2]<80) red++
                    if (data[i+2]>180 && data[i]<80) blue++
                }
                return red>12 && !blue ? 1 : blue>12 && !red ? 2 : 0
            })
        }""", outgoing)
        assert marks == [number, number], (number, marks)
        assert page.locator('#pages .voice-region').get_attribute('data-page-number') == str(number)

    def no_more_images(count):
        # MiniCPM attaches a queued JPEG to the next audio unit. Observe a
        # subsequent unit, including after a refusal or an ordinary page jump.
        n = page.evaluate('mockMini.frames().length')
        page.wait_for_function('n=>mockMini.frames().length>n', arg=n)
        assert page.evaluate('[prompts().length,snapshots().length]') == [count, count]

    def check_sent(number, count):
        token = frame_token(count)
        check_page(number, outgoing=True)
        assert 'error' not in report(token)
        no_more_images(count)

    if not automatic:
        for query in (paper, prose, caption, picture):
            speech(page)
            result = tool('explain_paper', **query)
            assert 'evidence' not in result, result
            if query == paper:
                assert page.is_visible('#voiceExplain')
                assert 'climates' in page.text_content('#voiceSources')
        command('explain_paper', target='第一页', question='看第一页')
        check_page(1, outgoing=False)
        no_more_images(0)
        assert page.evaluate("""() => !prompts().length && !snapshots().length &&
            !/climates|minimal drift|reference station|Calibration apparatus|PrivateNote/i
                .test(JSON.stringify(mockMini.events))""")
    else:
        summary = excerpts(paper)
        assert 'climates' in summary and 'minimal drift' in summary, summary
        assert 'error' in tool('explain_paper', **prose)  # no second request on the same utterance
        text = excerpts(prose)
        # 637 occurs only in the rendered PDF, not in either TeX file.
        assert '637' in text and 'climates' not in text, text
        # A smaller model may pick an adjacent tool for a read-only request.
        other = command('paper_task',target='第二页',instruction='这页提到了什么？')
        assert '637' in str(other.get('evidence')), other
        other = command('locate_source',query='第二页提到了什么？')
        assert '637' in str(other.get('evidence')), other
        assert page.locator('#pages .voice-region').get_attribute('data-page-number') == '2'
        assert 'Calibration apparatus' in excerpts(caption)
        command('explain_paper', target='图一', question=picture['question']+'不要发图')
        assert page.evaluate('!prompts().length && !snapshots().length')
        assert not page.is_visible('#voiceVisualSend')

        first = request(1)
        assert 'error' in report('bad-ticket')
        assert 'error' in tool('propose_edit', replacement='unrequested')
        assert report(first)['observation'] == '黑色矩形。'
        assert 'error' in report(first)
        page.evaluate("injectReply('黑色矩形。')")
        page.wait_for_function("played>0 && mockMini.frames().at(-1)!==snapshots().at(-1)")
        assert page.evaluate('!spoken.length && snapshots().length===1')
        second = request(2)
        page.click('#voiceInterrupt')
        assert 'error' in report(second)
        assert not page.is_visible('#voiceVisual')
        assert page.evaluate('snapshots().length===2 && prompts().length===2')
        # A narrow lookup on a scan must not silently share the full page.
        command('explain_paper',target='第四页',question='第四页提到多少个样本？')
        page.locator('#voiceVisualSend').wait_for()
        no_more_images(2)

        assert command('show_page', page=3)['page'] == 3
        page.wait_for_function('preview.proofPage()===3')
        no_more_images(2)
        command('explain_paper', target='第一页', question='看第一页，不要发图')
        no_more_images(2)
        assert command('show_page', page=4)['page'] == 4
        page.wait_for_function('preview.proofPage()===4')
        command('explain_paper', target='第一页', question='看第一页')
        check_sent(1, 3)
        command('paper_task', target='第二页', instruction='把第二页截个图')
        check_sent(2, 4)
        command('locate_source', query='看第一页')
        check_sent(1, 5)
        page.fill('#voiceQuestion', '把第二页截个图')
        page.locator('#voiceQuestion').press('Enter')
        check_sent(2, 6)

        # No explain_paper tool from the model. The local recognizer must
        # recover a spoken page request and consume exactly this mic turn.
        page.evaluate("cues.push('请帮我看一下第一诶。')")
        speech(page)
        frame_token(7)
        previous_message = page.text_content('#voiceMessage')
        duplicate = tool('explain_paper', target='第一页', question='给第一页截图')
        assert '同一张 PDF 截图' in duplicate.get('status',''), duplicate
        assert page.text_content('#voiceMessage') == previous_message
        assert 'error' in tool('explain_paper', target='第二页', question='看第二页')
        assert 'error' in tool('explain_paper', target='第一页', question='看第一页左上角')
        check_sent(1, 7)
        assert 'error' in tool('explain_paper', target='第一页', question='看第一页')
        page.evaluate("cues.push('看第二頁，不要發圖。')")
        speech(page)
        page.wait_for_function('!cues.length')
        no_more_images(7)
        # Never interpret the model's spoken reply as the user's command.
        page.evaluate("injectReply('看第一页。')")
        no_more_images(7)

        # Natural questions use the same visual path without a capture command.
        command('explain_paper', target='第一页', question='你在第一页看到了什么？')
        check_sent(1, 8)
        command('explain_paper', target='第二页', question='第二页的版面怎么样？')
        check_sent(2, 9)
        page.evaluate("cues.push('第一页有哪些标志？')")
        speech(page)
        check_sent(1, 10)
        page.locator('#voiceVisualEvidence summary').click()
        assert page.is_visible('#voiceVisualImage')
        no_more_images(10)
        command('explain_paper',target='第四页',question='第四页讲了什么？')
        scan = frame_token(11)
        assert '第 4 页' in page.text_content('#voiceVisualTitle')
        assert not page.is_visible('#voiceVisualImage') and not page.is_visible('#voiceVisualSend')
        assert 'error' not in report(scan)
        no_more_images(11)

    assert page.evaluate('!mockMini.invalid.length && cm.getValue()') == PAPER
    assert not page.is_visible('#voiceProposal')
    page.click('#voiceStop')
    assert not page.is_checked('#voiceAutoContext') and not errors, errors
    page.close()
    print('Ordinary call automatic context', automatic, 'passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Modal'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(PAPER, encoding='utf8')
        (sample/'study.tex').write_text(STUDY, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            for automatic in (False, True):
                exercise(browser, url, automatic)
