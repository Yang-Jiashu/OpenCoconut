"""Ordinary MiniCPM call, real TeX and PDF.js, in-memory mic and model transport."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_guard import INIT
from voice_location import local_editor, speech, start


PAPER = r"""\documentclass{article}
\begin{document}
\begin{abstract}
We measure sensor drift in cold climates.
\end{abstract}
\input{study}
\newpage
\noindent The reference station recorded \number\numexpr600+37\relax\ samples during the winter.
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
            p.check('#voiceAutoContext')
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

    def request(count):
        result = command('explain_paper', **picture)
        assert 'status' in result and 'evidence' not in result, result
        page.wait_for_function('n=>prompts().length===n', arg=count)
        assert page.evaluate('snapshots().length') == count
        return page.evaluate("""() => {
            const prompt = prompts().at(-1)
            if (mockMini.events[mockMini.events.indexOf(prompt)-1] !== snapshots().at(-1))
                throw Error('missing single-frame crop before prompt')
            return prompt.content.match(/request=([0-9a-f]+)/)[1]
        }""")

    def report(token):
        return tool('report_visual', request=token, certain=True,
                    observation='黑色矩形。', evidence='图中右上方是黑色块。')

    if not automatic:
        for query in (paper, prose, caption, picture):
            speech(page)
            result = tool('explain_paper', **query)
            assert 'evidence' not in result, result
            if query == paper:
                assert page.is_visible('#voiceExplain')
                assert 'climates' in page.text_content('#voiceSources')
        assert page.evaluate("""() => !prompts().length && !snapshots().length &&
            !/climates|minimal drift|reference station|Calibration apparatus|PrivateNote/i
                .test(JSON.stringify(mockMini.events))""")
    else:
        assert not page.is_visible('#voiceInspect')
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
        command('explain_paper',target='第四页',question='第四页讲了什么？')
        page.locator('#voiceVisualSend').wait_for()
        assert '整页' in page.inner_text('#voiceGuardState')
        assert page.evaluate('snapshots().length===2 && prompts().length===2')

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
