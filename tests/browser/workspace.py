"""Owner and guest use separate browser sessions against temporary local files."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(driver, url, main, engine='chromium'):
    browser = getattr(driver, engine).launch()
    owner, guest = (browser.new_page(viewport=dict(width=w, height=700)) for w in (1100, 660))
    errors = []
    for page in (owner, guest):
        page.set_default_timeout(10000)
        page.on('pageerror', lambda e: errors.append(str(e)))

    def tool(key):
        owner.click('#projectTools')
        owner.click(f'#toolList [data-tool={key}]')

    def replace(page, value):
        page.locator('.CodeMirror').evaluate("""(el, value) => {
            const cm = el.CodeMirror
            cm.replaceRange(value, {line:2, ch:0}, {line:2, ch:cm.getLine(2).length})
        }""", value)

    def verify(page, text):
        page.wait_for_function(
            "s => document.querySelector('.CodeMirror')?.CodeMirror.getLine(2) === s", arg=text)

    def contained(selector):
        box = owner.locator(selector).bounding_box()
        size = owner.viewport_size
        assert box['x'] >= -1 and box['x'] + box['width'] <= size['width'] + 1, (selector, box)
        assert box['y'] >= -1 and box['y'] + box['height'] <= size['height'] + 1, (selector, box)
        assert owner.locator(selector).evaluate('n=>n.scrollWidth<=n.clientWidth+1'), selector

    owner.goto(url)
    owner.click('.projectOpen')
    verify(owner, 'Original')
    owner.locator('#auto').uncheck()
    owner.set_viewport_size(dict(width=680, height=550))
    for _ in range(3):
        owner.click('#uiPlus')
    owner.click('#toggle-sidebar')
    contained('#sidebar')
    owner.click('#treeCreate')
    contained('#treeDialog')
    owner.click('#treeCancel')
    owner.click('#treeClose')
    for trigger, dialog, close in [('ai', 'panel', 'closePanel'), ('figures', 'figureDialog', 'closeFigure')]:
        owner.click('#' + trigger)
        owner.wait_for_selector('#' + dialog)
        contained('#' + dialog)
        owner.click('#' + close)
    owner.click('#projectTools')
    contained('#toolList')
    owner.keyboard.press('Escape')
    tool('git')
    contained('#integrations')
    owner.click('#integrations nav button')
    tool('zotero')
    contained('#integrations')
    owner.get_by_text('检索', exact=True).click()
    owner.locator('.integration-list input').check()
    owner.get_by_text('预览勾选文献', exact=True).click()
    refs = main.parent/'references.bib'
    owner.get_by_text('确认写入 1 条', exact=True).wait_for()
    assert not refs.exists()
    owner.get_by_text('确认写入 1 条', exact=True).click()
    owner.locator('#integrations [role=status]', has_text='已更新').wait_for()
    assert '@article{zotero_ABCD1234,' in refs.read_text()
    owner.click('#integrations nav button')
    owner.click('#citations')
    owner.fill('#citationQuery', 'Demo title')
    owner.locator('#citationList [role=option]').first.wait_for()
    owner.click('#citationClose')
    tool('history')
    owner.fill('#ocName','Draft one')
    contained('#ocHistory')
    owner.get_by_text('保存版本', exact=True).click()
    owner.get_by_text('Draft one', exact=True).wait_for()
    owner.click('#ocClose')
    tool('share')
    owner.click('#shareStart')
    owner.locator('#shareURL').wait_for()
    contained('#shareRoom')
    link = owner.input_value('#shareURL')
    owner.click('#shareClose')
    owner.set_viewport_size(dict(width=1200, height=820))
    owner.click('#uiReset')
    guest.goto(link)
    verify(guest, 'Original')
    guest.locator('.CodeMirror').evaluate(
        "el => el.CodeMirror.setSelection({line:2,ch:0},{line:2,ch:8})")
    guest.click('#reviewFile')
    guest.fill('#ocAuthor', 'Visitor')
    guest.select_option('#ocKind', 'suggest')
    assert guest.input_value('#ocNote') == 'Original'
    guest.fill('#ocNote', 'Revised')
    guest.click('#ocSend button')
    guest.locator('#ocList .oc-entry').wait_for()
    assert guest.locator('#ocList button').all_inner_texts() == ['定位原文']
    guest.click('#ocClose')
    owner.locator('.oc-people', has_text='待处理').wait_for()
    tool('review')
    assert 'Visitor' in owner.locator('#ocList .oc-entry').inner_text()
    owner.get_by_text('接受',exact=True).click()
    verify(owner, 'Revised')
    verify(guest, 'Revised')
    assert main.read_text().splitlines()[2] == 'Revised'
    tool('history')
    owner.get_by_text('Draft one',exact=True).click()
    owner.locator('#ocDiff .oc-insert', has_text='Revised').wait_for()
    owner.get_by_text('回滚到此版本',exact=True).click()
    verify(owner, 'Original')
    verify(guest, 'Original')
    print(engine, 'guest suggestion, approval, diff and rollback passed', flush=True)

    # Delay only the guest's first save so both authors edit the same base.
    held = []
    def delay(route):
        if route.request.method == 'POST' and route.request.post_data_json['op'] == 'save' and not held:
            held.append(route)
        else:
            route.continue_()
    guest.route('**/*', delay)
    replace(guest, 'Guest draft')
    with guest.expect_request(lambda req: req.method == 'POST' and req.post_data_json['op'] == 'save'):
        guest.click('#saveFile')
    replace(owner, 'Owner draft')
    owner.locator('#saved', has_text='已保存').wait_for()
    assert main.read_text().splitlines()[2] == 'Owner draft'
    held[0].continue_()
    guest.locator('.oc-conflict button').click()
    assert 'Owner draft' in guest.input_value('#ocDisk')
    assert 'Guest draft' in guest.input_value('#ocMerged')
    guest.get_by_text('填入磁盘版本',exact=True).click()
    assert guest.input_value('#ocMerged') == guest.input_value('#ocDisk')
    verify(guest, 'Guest draft')
    guest.fill('#ocMerged', guest.input_value('#ocMerged').replace('Owner draft', 'Both drafts'))
    guest.get_by_text('保存合并结果',exact=True).click()
    verify(owner, 'Both drafts')
    verify(guest, 'Both drafts')
    assert main.read_text().splitlines()[2] == 'Both drafts'
    tool('share')
    owner.click('#shareStop')
    owner.locator('#shareStart').wait_for()
    assert owner.input_value('#shareURL') == ''
    print(engine, 'concurrent edits, merge and revocation passed', flush=True)
    browser.close()
    assert not errors, errors


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        source = root / 'papers' / 'Review' / 'main.tex'
        source.parent.mkdir(parents=True)
        source.write_text('\\documentclass{article}\n\\begin{document}\nOriginal\n\\end{document}\n')
        from unittest.mock import patch
        record = dict(key='ABCD1234', data=dict(itemType='journalArticle', title='Demo title'))
        with patch('backend.integrations._items', return_value=[record]), local_editor(root) as url:
            exercise(driver, url, source, sys.argv[1] if len(sys.argv)>1 else 'chromium')
