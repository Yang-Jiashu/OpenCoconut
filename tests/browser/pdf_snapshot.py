"""Full PDF page capture uses the compiled page, even when it is off screen."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from voice_figure_region import INIT, local_editor, pixels, start


PAPER = r"""\documentclass{article}
\pagestyle{empty}
\begin{document}
\noindent\special{color push rgb 1 0 0}\rule{120pt}{120pt}\special{color pop}
\newpage
\noindent Page two.
\newpage
\noindent\special{color push rgb 0 0 1}\rule{120pt}{120pt}\special{color pop}
\end{document}
"""


def share(browser, url, allowed):
    page = browser.new_page(viewport=dict(width=1370, height=800))
    page.add_init_script(INIT)
    page.set_default_timeout(15000)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))

    def prepare(p):
        if allowed:
            p.check('#voiceAutoContext')
        p.evaluate("""window.prompts=()=>mockMini.events.filter(e=>
            e.type==='input.standalone_event' && e.content.includes('看图任务 request='))""")

    tool, _ = start(page, url, configure_writer=prepare)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===3', timeout=60000)
    page.wait_for_function('mockMini.frames().length')
    page.click('#pdfSnapshotOpen')
    page.fill('#snapshotNumber', '3')
    page.wait_for_function("!$('snapshotImage').hidden && $('snapshotSave').download==='main-p3.png'")
    assert not page.evaluate('prompts().length')
    if allowed:
        page.click('#snapshotVoice')
        assert not page.is_visible('#pdfSnapshot')
        page.wait_for_function('prompts().length===1')
        counts = pixels(page, voice=True)
        assert counts['blue'] > 100 and counts['red'] == 0
        token = page.evaluate("prompts()[0].content.match(/request=([0-9a-f]+)/)[1]")
        assert 'error' not in tool('report_visual', request=token, certain=True,
                                   observation='蓝色方块。', evidence='实心蓝色矩形。')
        page.wait_for_function('mockMini.frames().at(-1).input.video_frames[0]===mockMini.frames()[0].input.video_frames[0]')
        assert page.evaluate("""mockMini.frames().filter(f=>
            f.input.video_frames[0]!==mockMini.frames()[0].input.video_frames[0]).length===1""")
    else:
        assert page.is_disabled('#snapshotVoice')
        assert all(not v for v in page.evaluate('mockMini.frames().map(f=>f.input.video_frames)'))
        page.click('#snapshotClose')
    page.click('#voiceStop')
    assert not errors, errors
    page.close()
    print('Snapshot voice permission', allowed, 'passed')


def exercise(browser, url):
    page = browser.new_page(viewport=dict(width=1300, height=800))
    page.set_default_timeout(12000)
    errors, network = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url+'/')
               else network.append(r.request.url) or r.abort())
    page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {value:{
        write:async ([item])=>{window.copied=await item.getType('image/png')}
    }})""")
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===3', timeout=60000)
    dialog = page.locator('#pdfSnapshot')
    number = dialog.get_by_label('截图页码')
    image = dialog.locator('img')

    def ready(n):
        page.wait_for_function("""n=>!$('snapshotImage').hidden &&
            $('snapshotNumber').valueAsNumber===n &&
            $('snapshotSave').download==='main-p'+n+'.png'""", arg=n)

    def color():
        return image.evaluate("""el=>{
            const c=document.createElement('canvas'), ctx=c.getContext('2d')
            ctx.drawImage(el,0,0,100,100)
            const data=ctx.getImageData(0,0,100,100).data
            let red=0, blue=0
            for (let i=0;i<data.length;i+=4) {
                if (data[i]>180 && data[i+2]<80) red++
                if (data[i+2]>180 && data[i]<80) blue++
            }
            return red>100 ? 'red' : blue>100 ? 'blue' : null
        }""")

    page.click('#pdfSnapshotOpen')
    ready(1)
    assert color() == 'red'
    assert dialog.get_by_role('button', name='打开语音改稿').is_visible()
    dialog.get_by_label('下一页').click()
    ready(2)
    dialog.get_by_label('上一页').click()
    ready(1)
    number.fill('4')
    assert image.is_hidden() and not page.locator('#snapshotSave').get_attribute('href')
    assert page.is_disabled('#snapshotCopy') and page.is_disabled('#snapshotVoice')
    number.fill('3')
    ready(3)
    assert color() == 'blue' and page.evaluate('preview.proofPage()===1')
    page.click('#snapshotCopy')
    page.wait_for_function("window.copied?.type==='image/png'")
    with page.expect_download() as response:
        page.click('#snapshotSave')
    png = response.value.path().read_bytes()
    assert response.value.suggested_filename == 'main-p3.png'
    assert png.startswith(b'\x89PNG\r\n\x1a\n') and len(png) == page.evaluate('copied.size')
    page.set_viewport_size(dict(width=360, height=650))
    assert dialog.evaluate("""el=>el.scrollWidth<=el.clientWidth+1 &&
        $('snapshotImage').getBoundingClientRect().bottom <= $('snapshotStatus').getBoundingClientRect().top""")
    page.click('#snapshotVoice')
    page.locator('#voicePanel').wait_for()
    assert not dialog.is_visible() and not page.is_visible('#voiceStop')
    page.click('#voiceClose')
    page.set_viewport_size(dict(width=1300, height=800))
    page.click('#pdfSnapshotOpen')
    image.wait_for()
    page.evaluate("cm.replaceRange('%', {line:0,ch:0})")
    dialog.wait_for(state='hidden')
    page.wait_for_function("!$('snapshotImage').hasAttribute('src') && $('pdfSnapshotOpen').disabled")
    assert not network, network
    assert not errors, errors
    print('PDF snapshot page pixels, clipboard, PNG, narrow layout, voice handoff and invalidation passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        paper = root/'papers'/'Snapshot'
        paper.mkdir(parents=True)
        (paper/'main.tex').write_text(PAPER, encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            for allowed in (False, True):
                share(browser, url, allowed)
            exercise(browser, url)
