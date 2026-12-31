"""Exercise editing without disclosing any real project or starting a voice call."""
from pathlib import Path
import sys
import tempfile

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.benchmark_ui import local_editor


def exercise(page, url, root):
    errors = []
    page.set_default_timeout(9000)
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    page.goto(url)
    page.locator('.projectOpen').wait_for()
    page.evaluate("""() => {
        const service=api
        window.requests=[]
        window.api=(op,args,...rest)=>{
            requests.push([op,args?.file])
            return service(op,args,...rest)
        }
    }""")
    page.click('.projectOpen')
    page.wait_for_function("file==='main.tex' && $('treeCount').textContent==='6'")
    assert not page.evaluate("requests.some(([op])=>op==='tree')")
    page.uncheck('#auto')
    page.wait_for_function('!busy && compiled===revision && preview.numPages===1', timeout=60000)
    page.click('#treeRefresh')
    page.wait_for_function("requests.some(([op])=>op==='tree')")
    page.wait_for_function("$('treeCount').textContent==='6' && !busy")
    page.evaluate("cm.replaceRange('Updated ', {line:2,ch:0}); cm.focus()")
    picker = page.locator('#paperQuery')
    results = page.locator('#paperResults [role=option]')
    page.keyboard.press('Control+p')
    picker.fill('chapter method')
    results.first.wait_for()
    assert results.count() == 1 and 'chapters/methods.tex' in results.first.inner_text()
    assert not page.evaluate("requests.some(([op,f])=>op==='read' && f==='chapters/methods.tex')")
    picker.press('Enter')
    page.wait_for_function("file==='chapters/methods.tex' && !$('paperSearch').open")
    assert 'Updated Intro' in (root/'main.tex').read_text()
    assert page.evaluate("requests.filter(([op,f])=>op==='read' && f==='chapters/methods.tex').length") == 1
    page.keyboard.press('Meta+p')
    results.first.wait_for()
    assert 'main.tex' in results.first.inner_text()
    picker.press('Enter')
    page.wait_for_function("file==='main.tex' && !$('paperSearch').open")
    page.click('[data-edit=undo]')
    assert page.evaluate('cm.getLine(2)') == 'Intro'
    page.click('[data-edit=redo]')
    assert page.evaluate('cm.getLine(2)') == 'Updated Intro'

    # The ordinary dropdown uses the same bounded history. If an external
    # edit changed the base, old undo entries must never be applied to it.
    def switch(name):
        page.select_option('#files', name)
        page.wait_for_function("name=>file===name && !cm.getOption('readOnly')", arg=name)

    switch('notes.txt')
    (root/'main.tex').write_text((root/'main.tex').read_text().replace('Updated Intro','External version'))
    switch('main.tex')
    assert page.evaluate("cm.historySize().undo===0 && cm.getLine(2)==='External version'")
    switch('notes.txt')
    page.evaluate("""() => {
        cm.setSelection({line:512,ch:0},{line:0,ch:0})
        window.previousRevision=revision
        cm.focus()
    }""")
    page.click('[data-edit=comment]')
    assert page.evaluate("""revision===previousRevision+1 && cm.getCursor('anchor').line===512 &&
        cm.getLine(0)==='  % marker' && cm.getLine(1)==='' && cm.getLine(511)==='% marker' &&
        cm.getLine(512)==='untouched'""")
    page.click('[data-edit=comment]')
    assert page.evaluate("cm.getValue()===old")
    page.evaluate("cm.setCursor({line:0,ch:0});cm.focus()")
    page.keyboard.press('Control+f')
    page.fill('#findText','marker')
    assert page.inner_text('#matchCount') == '1 / 511'
    page.click('#prevMatch')
    assert page.inner_text('#matchCount') == '511 / 511'
    page.click('#nextMatch')
    page.fill('#replacement','edited')
    page.click('#replaceOne')
    assert page.evaluate("cm.getLine(0)==='  edited'")
    assert page.inner_text('#matchCount') == '1 / 510'
    page.click('#closeFind')
    page.click('#paperSearchOpen')
    page.click('#paperSwitch')
    picker.fill('refs.bib')
    picker.press('Enter')
    page.wait_for_function("file==='refs.bib' && !$('paperSearch').open")
    page.click('#paperBack')
    page.wait_for_function("file==='notes.txt' && !cm.getOption('readOnly')")
    assert page.evaluate("cm.getLine(0)==='  edited'")
    page.click('[data-edit=undo]')
    assert page.evaluate("cm.getLine(0)==='  marker'")
    switch('main.tex')
    page.evaluate("requests.length=0")
    page.click('#writingCount')
    page.locator('#writingStats .writing-files > div').first.wait_for()
    assert 'orphan.tex' not in page.inner_text('#writingStats')
    assert page.evaluate("requests.some(([op])=>op==='voiceSourceBatch')")
    assert not page.evaluate("requests.some(([op,f])=>op==='read' && f==='orphan.tex')")
    page.click('#writingStats nav button')

    # Delay a real read. Toolbar and keyboard shortcuts must respect the lock.
    # A delayed programmatic edit must cancel navigation without losing text.
    page.evaluate("""() => {
        cm.setCursor({line:2,ch:0})
        const service=api
        window.api=async (op,...args)=>{
            if (op==='read') {
                window.api=service
                await new Promise(resolve=>{window.allowRead=resolve})
            }
            return service(op,...args)
        }
    }""")
    page.select_option('#files','notes.txt')
    page.wait_for_function("cm.getOption('readOnly') && !!window.allowRead")
    page.click('[data-edit=bold]')
    page.keyboard.press('Control+/')
    assert page.evaluate("cm.getValue()===old && cm.historySize().undo===0")
    page.evaluate("""() => {
        cm.replaceRange('Late ',{line:2,ch:0})
        allowRead()
    }""")
    page.wait_for_function("!cm.getOption('readOnly')")
    assert page.evaluate("file==='main.tex' && $('files').value===file && cm.getLine(2)==='Late External version'")
    switch('notes.txt')
    assert 'Late External version' in (root/'main.tex').read_text()
    switch('main.tex')
    page.click('[data-edit=undo]')
    assert page.evaluate("cm.getLine(2)==='External version'")

    # Removing a file must discard its stack even if a new file at the
    # same path happens to have exactly the same (empty) contents.
    switch('notes.txt')
    page.evaluate("cm.execCommand('selectAll');cm.replaceSelection('')")
    switch('main.tex')
    assert (root/'notes.txt').read_text() == ''
    page.evaluate("""async () => {
        await api('manage',{action:'trash',path:'notes.txt'})
        await refreshFiles(true)
        await api('manage',{action:'create',path:'notes.txt'})
        await refreshFiles(true)
    }""")
    assert not page.evaluate("project.positions.has('notes.txt')")
    switch('notes.txt')
    assert page.evaluate("cm.historySize().undo===0 && cm.getValue()===''")
    assert not errors, errors
    print('Initial tree reuse, quick files, save, guarded undo, batch comments, find and statistics passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        paper = root/'papers'/'Editing'
        (paper/'chapters').mkdir(parents=True)
        (paper/'main.tex').write_text('\\documentclass{article}\n\\begin{document}\nIntro\n'
            '\\input{chapters/methods}\n\\input{chapters/results}\n\\end{document}\n')
        (paper/'chapters'/'methods.tex').write_text('Our method.')
        (paper/'chapters'/'results.tex').write_text('Our results.')
        (paper/'orphan.tex').write_text('Not part of this paper.')
        (paper/'notes.txt').write_text('  marker\n\n' + 'marker\n'*510 + 'untouched')
        (paper/'refs.bib').write_text('@article{ref,title={Example}}')
        with local_editor(root) as url, driver.chromium.launch() as browser:
            exercise(browser.new_page(viewport=dict(width=1320,height=850)),url,paper)
