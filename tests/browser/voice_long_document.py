"""Real multi-file document, editor and PDF.js. Synthetic call, no external service."""
from pathlib import Path
import tempfile
import time

from playwright.sync_api import sync_playwright
from voice_guard import INIT, local_editor, start


def prepare(page):
    page.evaluate("""() => {
        const original = api
        window.reads = []
        window.batches = []
        window.stamps = []
        window.api = async (op,args,...rest) => {
            if (op==='voiceAsrStatus') return {available:true}
            if (op==='read') reads.push(args.file)
            if (op==='voiceSourceBatch') {
                batches.push(args.files)
                reads.push(...args.files)
            }
            if (op==='voiceSourceStamps') stamps.push(args.files)
            if (op==='ai') throw Error('unexpected provider')
            return original(op,args,...rest)
        }
    }""")
    page.check('#voiceGrounding')
    page.select_option('#voiceVision','voice')
    page.locator('#voiceStart:enabled').wait_for()


def exercise(page,url,sample):
    page.set_default_timeout(15000)
    errors = []
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    start(page,url,configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===24',timeout=60000)
    page.evaluate('reads.length=stamps.length=0')

    def ask(question):
        page.fill('#voiceQuestion',question)
        count = page.evaluate('spoken.length')
        start_time = time.monotonic()
        page.locator('#voiceQuestion').press('Enter')
        page.wait_for_function('n=>spoken.length>n',arg=count)
        print(question,round((time.monotonic()-start_time)*1000),'ms',page.evaluate('reads.length'),'reads')
        return page.inner_text('#voiceAnswer')

    answer = ask('全文怎么处理 sentinel？')
    assert 'sentinel' in answer and '37' in answer, answer
    assert 'block17.tex' in page.text_content('#voiceSources')
    assert 'unrelated' not in page.text_content('#voiceSources')
    assert page.evaluate('reads.length===24 && !reads.includes("orphan.tex")'),page.evaluate('reads')
    assert page.evaluate('batches.length===1 && batches[0].length===24'),page.evaluate('batches')
    page.evaluate('reads.length=0')
    answer = ask('那有什么限制？')
    assert 'only' in answer and '91' not in answer,answer
    assert not page.evaluate('reads.length')
    answer = ask('第十七节第二段讲了什么？')
    assert '37' in answer and 'other' not in answer, answer
    assert not page.evaluate('reads.length')
    # A sibling changed on disk with no CodeMirror notification. Re-fetch
    # only that file, and use its new text for the same question.
    path = sample/'block17.tex'
    path.write_text(path.read_text().replace('37','842'),encoding='utf8')
    answer = ask('全文怎么处理 sentinel？')
    assert '842' in answer and '37' not in answer, answer
    assert page.evaluate('reads') == ['block17.tex']
    page.evaluate('reads.length=0')
    # Page text is anchored to the current compiled edition. It never turns
    # a question about a passage into an upload via the visual transport.
    answer = ask('第十二页提到了什么？')
    assert '第 12 页' in answer and 'station 12' in answer,answer
    answer = ask('那 control 用了多少？')
    assert '第 12 页' in answer and '91' in answer,answer
    page.locator('#voicePassages button').first.click()
    assert page.locator('#pages .voice-region').get_attribute('data-page-number') == '12'
    assert not page.is_visible('#voiceVisualImage')
    assert not page.evaluate('reads.length')
    assert page.evaluate("""!mockMini.events.some(e=>e.type==='input.standalone_event') &&
        !JSON.stringify(mockMini.events).includes('sentinel')""")
    answer = ask('第17节第2段讲了什么？')
    assert '842' in answer
    page.click('#voiceEvidence summary')
    page.locator('#voiceSources button').first.click()
    page.wait_for_function("file==='block17.tex' && cm.getSelection().includes('842')")
    assert 'sentinel' in page.evaluate('cm.getSelection()')
    page.evaluate("cm.replaceRange('Changed ',{line:0,ch:0})")
    assert not page.is_visible('#voiceEvidence')
    assert '编译成功' in ask('第12页讲了什么？')
    page.click('#voiceStop')
    assert not errors,errors
    print('Cold, warm, scoped, external edit, PDF text and citation jump passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Long'
        sample.mkdir(parents=True)
        inputs = []
        for i in range(1,25):
            inputs.append('\\input{block%d}' % i)
            second = ('The sentinel cohort used 37 sensors.\n\nHowever, only indoor tests were run.'
                      if i==17 else 'The unrelated control cohort used 91 sensors.')
            (sample/('block%d.tex'%i)).write_text(
                '\\section{Station %d}\nThe other measurements came from station %d.\n\n%s\n' % (i,i,second),encoding='utf8')
        (sample/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\n'+
            '\n\\newpage\n'.join(inputs)+'\n\\end{document}\n',encoding='utf8')
        (sample/'orphan.tex').write_text('The sentinel uses private notes.',encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1400,height=850)),url,sample)
