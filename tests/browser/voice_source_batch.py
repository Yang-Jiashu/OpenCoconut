"""Project-wide tool lookup, external edits and interruption in an ordinary call."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright
from voice_location import local_editor, speech, start


FORMULA = r'\begin{equation}f(x)=x^2\label{eq:power}\end{equation}'


def exercise(page, url, sample):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(15000)
    tool, command = start(page, url, share=True)
    assert not page.is_checked('#voiceGrounding')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled===revision && preview.numPages>0', timeout=60000)
    page.evaluate("""() => {
        const original = api
        window.batches = []
        window.reads = []
        window.api = async (op,args,upload,signal) => {
            if (op==='read') reads.push(args.file)
            const data = await original(op,args,upload,signal)
            if (op==='voiceSourceBatch') {
                batches.push(args.files)
                if (window.pause) {
                    pause = false
                    // Return a delayed response even if the caller cancels.
                    // The response must not populate the cache after barge-in.
                    window.batchSignal = signal
                    await new Promise(resolve=>{window.releaseBatch=resolve})
                    window.releaseBatch = null
                }
            }
            return data
        }
        window.locate = id => {
            window.pause = true
            mockMini.tool(id,'locate_source',{query:'公式标签 eq:power'})
        }
    }""")

    speech(page)
    page.evaluate("locate('interrupted')")
    page.wait_for_function('!!window.releaseBatch')
    speech(page)
    assert page.evaluate('batchSignal.aborted')
    page.evaluate('releaseBatch()')
    page.wait_for_function("mockMini.results('interrupted').length")
    assert page.evaluate("file==='main.tex' && !cm.somethingSelected() && batches.length===1")
    assert 'error' in tool('read_selection')

    # The first batch races an external edit that adds a second definition.
    # The former match is no longer unique, so selection/sharing must stop.
    page.evaluate("locate('stale')")
    page.wait_for_function('!!window.releaseBatch')
    sibling = sample/'part00.tex'
    before = sibling.read_text(encoding='utf8')
    sibling.write_text(before+FORMULA, encoding='utf8')
    page.evaluate('releaseBatch()')
    page.wait_for_function("mockMini.results('stale').length")
    reply = page.evaluate("JSON.parse(mockMini.results('stale')[0].content)")
    assert '文件已变化' in reply.get('error',''), reply
    assert page.evaluate("file==='main.tex' && !cm.somethingSelected()")
    assert 'error' in tool('read_selection')
    assert page.evaluate('batches.slice(1).map(group=>group.length)') == [32, 2]
    assert page.evaluate("!batches.flat().includes('main.tex') && !batches.flat().includes('notes.md')")
    assert page.evaluate('!reads.length && !JSON.stringify(mockMini.events).includes("x^2")')

    sibling.write_text(before, encoding='utf8')
    result = command('locate_source', query='公式标签 eq:power')
    assert result.get('text') == FORMULA, result
    assert page.evaluate("file==='part33.tex'")
    assert page.evaluate("reads") == ['part00.tex', 'part33.tex']
    assert page.evaluate('batches.length') == 3
    page.evaluate('reads.length=0')
    result = command('locate_source', query='part05.tex:1')
    assert 'Station 5.' in result['text']
    assert page.evaluate("batches.length===3 && reads.every(path=>path==='part05.tex')")
    assert (sample/'part33.tex').read_text(encoding='utf8').endswith(FORMULA)
    page.click('#voiceStop')
    assert not errors, errors
    print('Interrupted, stale, warm and file-scoped voice searches passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        body = ['\\documentclass{article}', '\\begin{document}']
        for i in range(34):
            name = 'part%02d' % i
            body.append('\\input{'+name+'}')
            text = 'Station %d.\n' % i + (FORMULA if i==33 else '')
            (sample/(name+'.tex')).write_text(text, encoding='utf8')
        body.append('\\end{document}')
        (sample/'main.tex').write_text('\n'.join(body), encoding='utf8')
        (sample/'notes.md').write_text('Local note.', encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1400,height=850)), url, sample)
