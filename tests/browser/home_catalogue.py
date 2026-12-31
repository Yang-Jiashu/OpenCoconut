"""Real local catalogue. Paging, full-list filtering and keyboard navigation."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.set_default_timeout(8000)
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    page.goto(url)
    page.wait_for_function("$('subtitle').textContent.startsWith('49 ')")
    page.select_option('#sortProject', 'title')
    rows = page.locator('.projectOpen')
    pager = page.locator('.projectPager')
    assert rows.count() == 24 and '1–24 / 49' in pager.inner_text()
    rows.last.focus()
    page.keyboard.press('ArrowDown')
    assert page.evaluate("document.activeElement.title === '论文 024'")
    page.keyboard.press('ArrowUp')
    assert page.evaluate("document.activeElement.title === '论文 023'")
    for _ in range(2):
        pager.get_by_text('下一页').click()
    assert rows.count() == 1 and '论文 048' in rows.first.inner_text()
    page.click('.moreAction')
    page.get_by_text('归档项目', exact=True).click()
    page.wait_for_function("document.querySelector('.projectPager').textContent.includes('25–48 / 48')")
    assert pager.get_by_text('下一页').is_disabled()
    page.click('[data-filter=archived]')
    assert rows.count() == 1 and '论文 048' in rows.first.inner_text()
    assert pager.count() == 0
    page.click('[data-filter=all]')
    page.keyboard.press('/')
    assert page.evaluate("document.activeElement === $('searchProject')")
    page.keyboard.insert_text('论文 ０４')
    assert rows.count() == 8 and '论文 040' in rows.first.inner_text()
    page.keyboard.press('ArrowDown')
    page.keyboard.press('ArrowDown')
    assert page.evaluate("document.activeElement.title === '论文 041'")
    page.keyboard.press('ArrowUp')
    page.keyboard.press('ArrowUp')
    assert page.evaluate("document.activeElement === $('searchProject')")
    page.fill('#searchProject', '论文 ０４７')
    page.click('.moreAction')
    page.get_by_text('重命名', exact=True).click()
    page.fill('#projectName', '新标题 ＡＢＣ')
    page.click('#confirmName')
    page.locator('#projectDialog').wait_for(state='hidden')
    assert rows.count() == 0
    page.fill('#searchProject', 'abc')
    assert rows.count() == 1 and '新标题' in rows.first.inner_text()
    page.fill('#searchProject', '论文 046')
    assert rows.count() == 1 and '论文 046' in rows.first.inner_text()
    page.keyboard.press('Enter')
    page.wait_for_function("project?.title === '论文 046' && cm.getValue().includes('Paper 46')")
    page.evaluate("cm.focus()")
    page.keyboard.press('/')
    assert page.evaluate("cm.getValue().startsWith('/') && cm.hasFocus()")
    assert not errors, errors
    print('Catalogue paging, archive clamp, full-width search and keyboard opening passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        for i in range(49):
            main = root/'papers'/('论文 %03d' % i)/'main.tex'
            main.parent.mkdir(parents=True)
            main.write_text(r'\documentclass{article}\begin{document}Paper %d\end{document}' % i)
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser.new_page(), url)
