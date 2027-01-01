"""Real PDF page queries, compound logo proposals and undo in quick mode.

Run without arguments for the two-page fixture, or supply --archive with a
trusted copy of the 93-page Llama 3 sources. Uses local TeX dependencies,
a synthetic mic and a fake MiniCPM socket. Set OPENCOCONUT_TEST_CHROMIUM
to the local Chromium executable when it is outside Playwright's default path.
"""
import argparse
import json
import os
from pathlib import Path
import re
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from voice_logo import exercise as corner_review, local_editor, sample, speech, start
from backend import modelbest, package, server, voice, voice_asr


def fixture(root, archive):
    if archive:
        with archive.open('rb') as stream:
            main = package.import_zip(archive.name, stream, archive.stat().st_size)
        assert main.is_relative_to(root/'papers') and main.name == 'paper.tex'
        server.project(main)
        return main.parent/'fairmeta.cls', 'Meta', 93, '第十三页', '第十五页'
    paper = root/'papers'/'Page objects'
    sample(paper)
    # Use nonconsecutive printed numbers. A global lookup for figure 1 or
    # table 1 cannot accidentally satisfy either of the page-relative tests.
    main = paper/'main.tex'
    main.write_text(main.read_text().replace(r'\newpage', r"""
\setcounter{table}{4}
\begin{table}[h]
\centering
\begin{tabular}{lr}Source & Count\\ Hardware & 37\end{tabular}
\caption{Root causes of unexpected interruptions during pre-training.}
\end{table}
\clearpage
\setcounter{figure}{6}
\begin{figure}[h]
\centering\rule{180pt}{60pt}
\caption{The post-training approach uses rejection sampling.}
\end{figure}
"""))
    return paper/'demo.cls', 'Acme', 2, '第一页', '第二页'


def observe_crops(p):
    assert p.is_hidden('#voiceAdvanced')
    p.evaluate("""() => {
        const raster = VoiceVisual.raster
        window.regions = []
        VoiceVisual.raster = (doc, region, ...rest) => {
          regions.push({page:region.page,box:region.box})
          return raster(doc,region,...rest)
        }
        window.shots = () => mockMini.events.filter(e => e.type === 'input.standalone_event' &&
          e.content.includes('看图任务 request='))
        window.sentImages = () => mockMini.frames().filter(e =>
          e.input.video_frames[0] !== mockMini.frames()[0].input.video_frames[0]).length
    }""")


def exercise(page, url, template, brand, pages, table_page, figure_page):
    original = template.read_bytes()
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(20000)

    tool, command = start(page, url, configure_writer=observe_crops, quick=True)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('n => !busy && compiled === revision && preview.numPages === n',
                           arg=pages, timeout=90000)

    def ask(target, question):
        result = command('explain_paper', target=target, question=question)
        assert result.get('evidence'), 'No page evidence returned to the model'
        return json.dumps(result, ensure_ascii=False).lower()

    mixed = ask(table_page, table_page+'第一个图、第一个表讲的是什么')
    assert re.search(r'(?:表|table)\s*5(?!\d)', mixed) and 'interruptions' in mixed
    assert '未识别到' in mixed and '插图' in mixed
    figure = ask(figure_page, figure_page+'第一个图讲的是什么')
    assert re.search(r'(?:图|figure)\s*7(?!\d)', figure)
    assert 'post-training' in figure or 'rejection' in figure
    assert page.evaluate('!sentImages() && !regions.length && !shots().length')
    print('Page-local table 5, missing figure and figure 7 verified', flush=True)

    # Hash the page corner in the browser. Do not export any PDF or image.
    def corner():
        return page.evaluate("""async () => {
          const pdf = await preview.doc.getPage(1), view = pdf.getViewport({scale:2})
          const canvas = document.createElement('canvas')
          canvas.width = Math.floor(view.width/2)
          canvas.height = Math.floor(view.height/2)
          const ctx = canvas.getContext('2d')
          await pdf.render({canvasContext:ctx,viewport:view}).promise
          const bytes = ctx.getImageData(0,0,canvas.width,canvas.height).data
          return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes)))
        }""")

    def build_after(previous):
        page.wait_for_function("""id => !busy && !dirty && compiled === revision &&
            preview.root.dataset.documentId !== id""", arg=previous, timeout=90000)
        assert page.evaluate('preview.numPages') == pages

    before = page.evaluate('preview.root.dataset.documentId')
    visible = corner()
    for n, mode in enumerate(('compound', 'same turn', 'next turn'), start=1):
        # Start away from page 1 so a proposal cannot pass by using a stale
        # viewport. Calling tool() after command() uses the SAME speech ID.
        assert command('show_page', page=2)['page'] == 2
        assert page.evaluate('preview.proofPage()') == 2
        if mode == 'compound':
            request = command('propose_delete', query='定位到第一页，删除'+brand+'标志')
        else:
            assert command('show_page', page=1)['page'] == 1
            invoke = tool if mode == 'same turn' else command
            request = invoke('propose_delete', query='删除'+brand+'标志')
        assert request.get('logoStarted'), request.get('error')
        assert page.evaluate('preview.proofPage()') == 1
        # The user reviews the local crop. The single named source and
        # single visual change need neither an upload nor a model verdict.
        page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                               timeout=90000)
        assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
        page.wait_for_function("$('voiceLogoImage').naturalWidth > 0")
        assert page.evaluate("""n => {
            const {page, box:[x,y,r,b]} = regions.at(-1)
            return regions.length === n && !sentImages() && !shots().length && page === 1 &&
              x >= 0 && y >= 0 && r < .5 && b < .5 && (r-x)*(b-y) < .03
        }""", n)
        assert page.evaluate('file') == template.name and template.read_bytes() == original
        ticket = tool('get_status')['proposal_id']
        assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
        assert template.read_bytes() == original
        if mode == 'compound':
            command('review_edit', proposal_id=ticket, phrase='确认')
            build_after(before)
            assert template.read_text().count(r'\phantom{\includegraphics') == 1
            assert corner() != visible
            edited = page.evaluate('preview.root.dataset.documentId')
            command('history_edit', phrase='回退')
            build_after(edited)
            assert corner() == visible
        else:
            command('review_edit', proposal_id=ticket, phrase='放弃')
        assert page.is_hidden('#voiceProposal') and template.read_bytes() == original
        assert page.evaluate('!sentImages() && !shots().length')
        print(mode, 'passed', pages, 'pages', flush=True)
    page.click('#voiceStop')
    assert not errors, errors


def quick_asr(page, url, template):
    """Race model hints against a held local transcript on the same VAD turn."""
    original = template.read_bytes()
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(15000)

    def configure(p):
        observe_crops(p)
        p.evaluate("""() => {
            const original = api
            window.cues = []
            window.markClips = []
            window.trials = 0
            window.packets = () => mockMini.events.filter(e =>
              e.type === 'input.standalone_event' && e.content.includes('"evidence"'))
            window.api = async (op,args,...rest) => {
              if (op === 'voiceTranscribe') {
                if (!args.audio.length) throw Error('missing synthetic mic input')
                if (args.logoTerms?.join() !== 'Acme') throw Error('missing asset term')
                const cue = cues.shift()
                if (cue && args.markContext) markClips.push(atob(args.audio))
                if (cue?.held) await new Promise(resolve => window.release = resolve)
                return {text:cue?.text || ''}
              }
              if (op === 'voiceLogoTrial') trials++
              if (op === 'ai') throw Error('unexpected second model')
              return original(op,args,...rest)
            }
        }""")

    tool, command = start(page, url, configure_writer=configure, quick=True)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('!busy && compiled === revision && preview.numPages === 2', timeout=60000)

    def say(text, held=False, *, short_pause=False):
        page.evaluate('cue => cues.push(cue)', dict(text=text, held=held))
        if short_pause:
            # End at local VAD, without waiting for the provider's next
            # full second of silence. The next burst follows immediately.
            page.evaluate("""() => {
                const m = mockMini, now = m.context.currentTime
                m.gain.gain.setValueAtTime(.15, now)
                m.gain.gain.setValueAtTime(0, now + .16)
            }""")
        else:
            speech(page)
        page.wait_for_function('!cues.length')
        if held:
            page.wait_for_function("typeof window.release === 'function'")

    def early_tool(name, args):
        call = page.evaluate("""([name,args]) => {
            const id = crypto.randomUUID()
            mockMini.tool(id,name,args)
            return id
        }""", [name, args])
        assert page.evaluate('id => !mockMini.results(id).length', call)
        page.evaluate('window.release(); delete window.release')
        page.wait_for_function('id => mockMini.results(id).length === 1', arg=call)
        return page.evaluate('id => JSON.parse(mockMini.results(id)[0].content)', call)

    def ask(text):
        n = page.evaluate('packets().length')
        say(text)
        page.wait_for_function('n => packets().length === n+1', arg=n)
        return page.evaluate('packets().at(-1).content.toLowerCase()')

    assert command('show_page', page=2)['page'] == 2
    assert page.evaluate('preview.proofPage()') == 2
    figure = ask('第一个图讲的是什么')
    assert re.search(r'(?:图|figure)\s*7(?!\d)', figure) and 'rejection' in figure
    mixed = ask('第一页第一个图、第一个表讲的是什么')
    assert re.search(r'(?:表|table)\s*5(?!\d)', mixed) and 'interruptions' in mixed
    assert '未识别到' in mixed and '插图' in mixed
    assert page.evaluate('!trials && !sentImages() && !shots().length')
    print('Local ASR recovered figure and mixed evidence without model tools', flush=True)

    # A shortened model request must not displace an explicit page, lose
    # the second object, or deliver evidence twice through separate paths.
    assert command('show_page', page=2)['page'] == 2
    n = page.evaluate('packets().length')
    say('第一页第一个图、第一个表讲的是什么', held=True)
    result = early_tool('explain_paper', dict(target='当前页', question='第一个图讲的是什么'))
    assert 'interruptions' in json.dumps(result.get('evidence')).lower()
    assert '未识别到' in json.dumps(result, ensure_ascii=False)
    assert page.evaluate('packets().length') == n
    say('定位到第一页，不要删除Acme标志', held=True)
    assert 'error' in early_tool('propose_delete', dict(query='删除Acme标志'))
    assert 'error' in tool('propose_delete', query='删除Acme标志')
    assert page.evaluate("!trials && $('voiceProposal').hidden && !sentImages() && !shots().length")
    print('Local ASR retained mixed question and blocked unwanted deletion', flush=True)

    for n, (name, args) in enumerate([
        ('show_page', {'page': 1}),
        ('propose_delete', {'query': '删除Acme标志'}),
        ('explain_paper', {'target': '当前位置', 'question': '删除Acme标志'}),
    ], start=1):
        assert command('show_page', page=2)['page'] == 2
        assert page.evaluate('preview.proofPage()') == 2
        say('定位到第一页，删除Acme标志', held=True)
        # Start the incomplete provider call *before* local ASR resolves.
        # The other cases may wait for ASR, but navigation must stay immediate.
        if name == 'show_page':
            assert tool(name, **args)['page'] == 1
            assert page.evaluate('preview.proofPage()') == 1
            page.evaluate('window.release(); delete window.release')
        else:
            assert early_tool(name, args).get('logoStarted')
        page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                               timeout=60000)
        assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
        assert page.evaluate('preview.proofPage()') == 1
        assert page.evaluate('n => trials === n && regions.length === n && !sentImages()', n)
        ticket = tool('get_status')['proposal_id']
        assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
        assert template.read_bytes() == original
        command('review_edit', proposal_id=ticket, phrase='放弃')
        assert page.is_hidden('#voiceProposal') and template.read_bytes() == original
        print('Local ASR and early', name, 'routed to one first-page review', flush=True)
    # Two VAD turns with the first transcript still pending. No model hint.
    def overlap(second):
        assert command('show_page', page=2)['page'] == 2
        say('定位到第一页', held=True)
        page.evaluate('text => cues.push({text})', second)
        speech(page)
        page.evaluate('window.release(); delete window.release')
        page.wait_for_function('!cues.length')

    previous = page.evaluate('packets().length')
    overlap('第一个表讲什么')
    page.wait_for_function('n => packets().length === n+1', arg=previous)
    assert 'interruptions' in page.evaluate('packets().at(-1).content.toLowerCase()')
    assert '本轮图表请求' in tool('explain_paper', target='当前页', question='第一个表讲什么')['status']
    assert page.evaluate('packets().length') == previous + 1
    overlap('然后，删除 Acme 这个标志')
    page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                           timeout=60000)
    assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
    assert page.evaluate('preview.proofPage()===1 && trials===4 && !sentImages()')
    command('review_edit', proposal_id=tool('get_status')['proposal_id'], phrase='放弃')
    assert template.read_bytes() == original
    print('Overlapping transcripts retained only the preceding jump', flush=True)

    # A verified corner and a garbled verb permit one clarification,
    # never a guessed action, another image or an immediate change.
    command('explain_paper', target='第一页左上角', question='第一页左上角是什么标志？')
    page.wait_for_function('shots().length === 1')
    token = page.evaluate("shots()[0].content.match(/request=([0-9a-f]+)/)[1]")
    tool('report_visual', request=token, certain=True, observation='Acme 标志', evidence='能看到 Acme 字样')
    page.wait_for_function("!$('voiceAnswer').hidden && $('voiceAnswer').textContent.includes('Acme')")
    before = page.evaluate('preview.root.dataset.documentId')
    count = page.evaluate('trials')
    say('把第一页的左上角的Acme标志区调。')
    page.wait_for_function("!$('voiceAnswer').hidden && $('voiceAnswer').textContent.includes('没听清操作')")
    assert page.evaluate('n => trials === n && shots().length === 1 && sentImages() === 1', count)
    assert page.is_hidden('#voiceProposal') and template.read_bytes() == original
    page.evaluate('markClips.length = 0')

    # Two bursts of one deletion request. A provider that hears only the
    # second half must not compile the old document or request another image.
    say('删掉', held=True, short_pause=True)
    page.evaluate("cues.push({text:'删掉，然后重新编译'})")
    speech(page)
    result = early_tool('compile', {})
    assert result.get('logoStarted'), result
    assert page.evaluate('''markClips.length === 2 && markClips[1].length > markClips[0].length &&
        markClips[1].startsWith(markClips[0])''')
    page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                           timeout=60000)
    assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
    assert page.evaluate('n => trials === n+1 && shots().length === 1 && sentImages() === 1', count)
    ticket = tool('get_status')['proposal_id']
    assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
    assert page.is_visible('#voiceLogoCard') and template.read_bytes() == original
    command('review_edit', proposal_id=ticket, phrase='放弃')
    assert page.is_hidden('#voiceProposal') and template.read_bytes() == original
    assert page.evaluate('preview.root.dataset.documentId') == before
    print('Split logo command beat a premature compile without re-sending the crop', flush=True)
    page.click('#voiceStop')
    assert not errors, errors


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--corner-only', action='store_true',
                        help='Check corner identification, early speech, confirmation and exact undo.')
    args = parser.parse_args()
    # Exercise provider-only routing first, then enable a stub recognizer
    # for the small fixture. Neither path reads the user's credential store.
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            patch.object(voice_asr, 'status', return_value={'available': False}), \
            patch.object(modelbest, 'settings', return_value=dict(
                active='', saved=[], revision='test', canRemember=False)), \
            patch.object(voice, 'settings', return_value=dict(
                model='offline', revision='test', hasKey=False, canRemember=False)):
        root = Path(folder).resolve()
        with local_editor(root) as url, driver.chromium.launch(
                executable_path=os.getenv('OPENCOCONUT_TEST_CHROMIUM'),
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            case = fixture(root, args.archive)
            page = browser.new_page(viewport=dict(width=1440, height=900))
            if args.corner_only:
                template, brand, pages = case[:3]
                corner_review(page, url, template.parent, brand=brand, cls=template.name, pages=pages)
            else:
                exercise(page, url, *case)
            page.close()
            if not args.archive and not args.corner_only:
                with patch.object(voice_asr, 'status', return_value={'available': True}):
                    quick_asr(browser.new_page(viewport=dict(width=1440, height=900)), url, case[0])
