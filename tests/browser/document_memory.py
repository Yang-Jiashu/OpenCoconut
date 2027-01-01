"""Local extraction, citation and navigation with real PDF, HTML and source."""
import json
from pathlib import Path
import tempfile
import zipfile

from playwright.sync_api import sync_playwright

from minicpm import local_editor


DEMO = Path(__file__).resolve().parents[2]/'tools/demo/document-memory'
PAPER = (DEMO/'main.tex').read_text(encoding='utf-8')
HTML = (DEMO/'report.html').read_bytes()+b'<script>throw 7</script><img src="https://invalid.invalid">'
QUOTE = 'Seven sensors passed the test.'


def exercise(browser, url, paper):
    page = browser.new_page(viewport=dict(width=1380, height=900))
    page.set_default_timeout(12000)
    errors, network = [], []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url+'/')
               else network.append(r.request.url) or r.abort())
    page.add_init_script("""Object.defineProperty(navigator, 'clipboard', {
        value:{writeText:async text=>{window.copied = text}}
    })""")
    page.goto(url)
    page.click('.projectOpen')
    page.uncheck('#auto')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function("""text => !busy && compiled===revision &&
        preview.active.get($('pages').children[0])?.layer?.textContent.includes(text)""", arg=QUOTE, timeout=60000)
    panel = page.locator('#documentMemory')

    def click(name):
        panel.get_by_role('button', name=name, exact=True).click()

    def picker(name):
        with page.expect_file_chooser() as chosen:
            click(name)
        chosen.value.set_files(dict(name='paper.html', mimeType='text/html', buffer=HTML))

    page.evaluate("""text => {
        const layer = preview.active.get($('pages').children[0]).layer
        layer.dispatchEvent(new MouseEvent('mousedown',{bubbles:true}))
        const walker = document.createTreeWalker(layer, NodeFilter.SHOW_TEXT)
        while (walker.nextNode()) {
            const node = walker.currentNode, index = node.textContent.indexOf(text)
            if (index<0) continue
            const range = document.createRange()
            range.setStart(node,index)
            range.setEnd(node,index+text.length)
            window.getSelection().removeAllRanges()
            window.getSelection().addRange(range)
            layer.dispatchEvent(new MouseEvent('mouseup',{bubbles:true,clientX:700,clientY:450}))
            return
        }
        throw Error('No PDF quote')
    }""", QUOTE)
    page.get_by_role('button', name='保存摘录', exact=True).click()
    panel.locator('textarea').fill('Verify the sample size')
    click('保存到本机')
    reference = panel.get_by_label('文档引用').input_value()
    click('复制引用')
    assert page.evaluate('window.copied') == reference
    assert reference.startswith('oc:') and panel.get_by_text('定位源码', exact=True).count()
    click('定位 PDF')
    page.locator('.memory-target').wait_for()
    page.click('#projectTools')
    page.get_by_role('menuitem', name='文档摘录').click()
    click('读取项目 HTML')
    panel.locator('.mem-hit').filter(has_text='#sample').click()
    click('关联原记录')
    click('定位 HTML')
    panel.get_by_text('第八支传感器读数', exact=False).wait_for()
    page.click('#memoryBack')
    assert panel.get_by_label('文档引用').input_value() == reference
    with page.expect_download() as response:
        click('导出 HTML + JSON')
    with zipfile.ZipFile(response.value.path()) as archive:
        record = json.loads(archive.read('evidence.json'))
        assert record['ref'] == reference and record['quote'] == QUOTE
        assert {a['kind'] for a in record['anchors']} == {'source','html','pdf'}
        assert '第八支传感器读数' not in archive.read('index.html').decode()
    click('定位源码')
    page.locator('.CodeMirror .paper-hit').first.wait_for()
    page.click('#brand')
    page.reload()
    page.fill('#searchProject', reference)
    page.locator('#searchProject').press('Enter')
    assert panel.get_by_label('文档引用').input_value() == reference

    page.set_viewport_size(dict(width=390,height=700))
    assert panel.evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    click('删除')
    click('确认删除')
    panel.get_by_text('本项目共 0 条', exact=False).wait_for()
    picker('从 HTML 摘录')
    panel.locator('.mem-hit').filter(has_text='#review').click()
    panel.locator('textarea').fill('Review before Friday')
    click('保存到本机')
    key = panel.get_by_label('文档引用').input_value()
    assert key != reference
    picker('核对 HTML 原文件')
    panel.get_by_text('03　试试看', exact=False).wait_for()
    page.click('#memoryBack')
    assert panel.get_by_label('文档引用').input_value() == key
    page.click('#memoryBack')
    panel.get_by_label('搜索文档摘录').fill('friday')
    panel.locator('.mem-hit').filter(has_text='Friday').click()
    assert panel.get_by_label('文档引用').input_value() == key
    assert (paper/'main.tex').read_text(encoding='utf8') == PAPER
    assert not errors, errors
    assert not network, network
    print('PDF, source, HTML, export, home reference, narrow layout and deletion passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        paper = root/'papers'/'Research'
        paper.mkdir(parents=True)
        (paper/'main.tex').write_text(PAPER, encoding='utf8')
        (paper/'report.html').write_bytes(HTML)
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser, url, paper)
