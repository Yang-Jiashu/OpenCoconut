"""Fake MiniCPM events. Real class file, TeX trial, PDF comparisons and undo."""
from pathlib import Path
import tempfile
import zlib

from playwright.sync_api import sync_playwright

from voice_guard import INIT
from voice_location import local_editor, start, speech
from tests.python.test_raster import _png


def sample(paper):
    (paper/'assets').mkdir(parents=True)
    (paper/'main.tex').write_text(r"""\documentclass{demo}
\begin{document}
\noindent\badge\par
Unchanged title and prose.
\newpage
Second page.
\end{document}""")
    (paper/'demo.cls').write_text(r"""\ProvidesClass{demo}
\LoadClass{article}
\RequirePackage{graphicx}
% Private template text
\newcommand{\badge}{\includegraphics[width=42pt]{assets/acme-logo.png}}
""")
    row = b'\0'+b'\0\x60\xdd'*64
    (paper/'assets'/'acme-logo.png').write_bytes(_png(zlib.compress(row*16), w=64, h=16, color=2))


def exercise(page, url, paper, *, brand='Acme', cls='demo.cls', pages=2):
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(14000)
    original = (paper/cls).read_bytes()

    def enable(p):
        assert not p.is_visible('#voiceAdvanced')
        assert not p.locator('#voiceNotice input[type=checkbox]:visible').count()
        assert '整页画面' in p.text_content('#voicePrivacy')
        assert not p.evaluate('mockMini.events.length')
        p.evaluate("""() => {
          window.shots = () => mockMini.events.filter(e=>e.type==='input.standalone_event' &&
            e.content.includes('看图任务 request='))
          const original = api
          window.logoTrials = 0
          window.api = async (op,...rest) => {
            if (op === 'voiceTranscribe') return {text:''}
            if (op !== 'voiceLogoTrial') return original(op,...rest)
            window.logoTrials++
            const result = await original(op,...rest)
            // Hold the response of a real trial. Speech during comparison
            // must never apply the unreviewed change or cancel the trial.
            if (window.holdTrial) {
              window.holdTrial = false
              await new Promise(resolve => { window.releaseTrial = resolve })
            }
            return result
          }
        }""")

    tool, command = start(page,url,configure_writer=enable,quick=True)
    page.wait_for_function('n=>!busy && compiled===revision && preview.numPages===n',arg=pages,timeout=90000)
    assert not page.is_visible('#voiceInspect') and not page.is_checked('#voiceParagraphs')
    query = '第一页左上角的 '+brand+' logo'

    def request(count):
        page.wait_for_function("n=>shots().length>n || $('voiceWork').classList.contains('failed')",
                               arg=count, timeout=60000)
        assert page.evaluate("shots().length") > count, page.inner_text('#voiceWork')
        return page.evaluate(r"""() => {
          const prompt=shots().at(-1), idx=mockMini.events.indexOf(prompt)
          const unit=mockMini.events[idx-1]
          if (unit.type!=='input.append' || unit.input.video_frames[0]===mockMini.frames()[0].input.video_frames[0])
            throw Error('missing crop')
          return prompt.content.match(/request=([0-9a-f]+)/)[1]
        }""")

    def observe(token, what):
        return tool('report_visual', request=token, certain=True, observation=what+' 标志',
                    evidence='能看到 '+what+' 字样')

    def proposed():
        page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                               timeout=60000)
        assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
        assert page.evaluate('file') == cls and page.evaluate('cm.getValue()===old')
        assert page.is_visible('#voicePrompt') and page.is_hidden('#voiceReplacement')
        assert 'error' in tool('read_selection')
        assert not page.evaluate("JSON.stringify(mockMini.events).includes('includegraphics')")
        assert not page.evaluate("JSON.stringify(mockMini.events).includes('Private template text')")
        assert not page.evaluate("name=>shots().at(-1)?.content.toLowerCase().includes(name)",arg=brand.lower())
        return tool('get_status')['proposal_id']

    def ask_corner(answer):
        count = page.evaluate('shots().length')
        command('explain_paper', target='第一页左上角', question='第一页左上角是什么标志？')
        page.wait_for_function('n=>shots().length===n+1',arg=count)
        token = page.evaluate("shots().at(-1).content.match(/request=([0-9a-f]+)/)[1]")
        observe(token,answer)
        page.wait_for_function("() => !$('voiceAnswer').hidden")

    if pages == 2:
        # The header mark matches the outer page corner but is too small
        # to be a chart. Never use it for a request scoped inside a figure.
        assert command('propose_delete',query='第一页图里左上角的 '+brand+' logo')['logoStarted']
        page.wait_for_function("$('voiceWork').classList.contains('failed')",timeout=60000)
        assert page.evaluate("!shots().length && $('voiceProposal').hidden")
        assert (paper/cls).read_bytes() == original
        assert command('propose_delete',query='第 1 页右下角的标志')['logoStarted']
        page.wait_for_function("$('voiceWork').classList.contains('failed')",timeout=60000)
        assert page.evaluate("!shots().length && $('voiceProposal').hidden")
        # An asset name inconsistent with the requested brand cannot
        # take the local shortcut. A conflicting vision answer must fail.
        other = '第一页左上角的 Other logo'
        shots = page.evaluate('shots().length')
        assert command('paper_task',target=other,instruction='去掉')['logoStarted']
        token = request(shots)
        assert 'error' in observe('old-ticket',brand)
        observe(token,brand)
        page.wait_for_function("$('voiceWork').classList.contains('failed')")
        assert page.is_hidden('#voiceProposal')
        shots = page.evaluate('shots().length')
        assert command('propose_delete',query=other)['logoStarted']
        token = request(shots)
        page.click('#voiceLogoCancel')
        assert 'error' in observe(token,brand)
        assert page.is_hidden('#voiceProposal')
        shots = page.evaluate('shots().length')
        assert command('propose_delete',query=query)['logoStarted']
        ticket = proposed()
        assert page.evaluate('shots().length') == shots
        assert '候选' in page.inner_text('#voiceLogoSource')
        (paper/'outside.txt').write_text('external edit')
        assert 'error' in tool('review_edit',proposal_id=ticket,phrase='确认')
        speech(page)
        assert 'error' in tool('review_edit',proposal_id=ticket,phrase='确认')
        assert (paper/cls).read_bytes()==original and page.is_hidden('#voiceProposal')

        # An ambiguous answer or an intervening turn cannot authorize a trial.
        ask_corner('Acme 和 Other 两个')
        speech(page)
        assert 'error' in tool('propose_delete',query='那个标志')
        ask_corner(brand)
        speech(page)
        speech(page)
        assert 'error' in tool('propose_delete',query='那个标志')

    # A unique named asset in the wrong corner triggers a local clarification.
    # Do not send an unexpected region or manufacture an approval ticket.
    spoken = '麦塔' if brand == 'Meta' else brand
    shots, trials = page.evaluate('[shots().length,logoTrials]')
    assert command('propose_delete',query='删掉左下角的'+spoken+'标志')['logoStarted']
    page.wait_for_function("$('voiceWork').classList.contains('failed')",timeout=60000)
    clarification = page.inner_text('#voiceWork')
    assert '左下角' in clarification and '左上角' in clarification, clarification
    assert page.evaluate('shots().length') == shots and page.is_hidden('#voiceProposal')
    assert not tool('get_status').get('proposal_id')
    assert (paper/cls).read_bytes() == original
    assert command('propose_delete',query='对，删掉左上角那个')['logoStarted']
    observe(request(shots),brand)
    ticket = proposed()
    assert page.evaluate('logoTrials') == trials + 1
    assert page.evaluate("""mockMini.frames().filter(e=>e.input.video_frames[0]!==
        mockMini.frames()[0].input.video_frames[0]).length===shots().length""")
    assert (paper/cls).read_bytes()==original
    command('review_edit', proposal_id=ticket, phrase='放弃')
    assert page.is_hidden('#voiceProposal') and (paper/cls).read_bytes() == original

    # Reproduce the handoff from a corner question to a spoken deletion.
    # The same unique asset and matching pixel difference suffice for a
    # *candidate*. No second model image or pre-approval is required.
    ask_corner(brand)
    shots, trials = page.evaluate('[shots().length,logoTrials]')
    page.evaluate('window.holdTrial = true')
    assert command('propose_delete',query='删掉那个标志之后重新编译')['logoStarted']
    page.wait_for_function("typeof window.releaseTrial === 'function'",timeout=60000)
    assert 'error' in tool('compile')
    speech(page)
    early = tool('review_edit',proposal_id=ticket,phrase='确认')
    assert '候选' in early.get('error',''), early
    assert not tool('get_status').get('proposal_id')
    assert page.is_visible('#voiceLogoCancel') and page.is_hidden('#voiceProposal')
    assert (paper/cls).read_bytes() == original
    # A new utterance before the card appeared cannot be used retroactively.
    speech(page)
    page.evaluate("window.releaseTrial(); delete window.releaseTrial")
    ticket = proposed()
    assert page.evaluate('[shots().length,logoTrials]') == [shots,trials+1]
    assert '候选' in page.inner_text('#voiceLogoSource')
    assert 'error' in tool('compile_and_show',page=1)
    assert 'error' in tool('review_edit',proposal_id=ticket,phrase='确认')
    assert page.is_visible('#voiceLogoCard') and (paper/cls).read_bytes() == original

    def corner():
        return page.evaluate("""async () => {
            const pdf=await preview.doc.getPage(1), view=pdf.getViewport({scale:2})
            const canvas=document.createElement('canvas')
            canvas.width=Math.floor(view.width/2)
            canvas.height=Math.floor(view.height/2)
            await pdf.render({canvasContext:canvas.getContext('2d'),viewport:view}).promise
            return canvas.toDataURL()
        }""")

    before = page.evaluate("preview.root.dataset.documentId")
    visible = corner()
    command('review_edit',proposal_id=ticket,phrase='确认')
    page.wait_for_function('id=>!busy && !dirty && compiled===revision && preview.root.dataset.documentId!==id',
                           arg=before,timeout=90000)
    assert (paper/cls).read_text().count(r'\phantom{\includegraphics') == 1
    assert page.evaluate('preview.numPages')==pages
    assert corner() != visible
    command('history_edit',phrase='回退')
    page.wait_for_function('!busy && !dirty && compiled===revision',timeout=90000)
    assert (paper/cls).read_bytes()==original
    assert corner() == visible
    page.click('#voiceStop')
    assert not page.is_checked('#voiceAutoContext') and not errors, errors
    print('Corner handoff, early speech, independent confirmation, PDF refresh and exact undo passed',pages)


def guarded(page, url, paper):
    page.set_default_timeout(15000)
    page.add_init_script(INIT)
    before = (paper/'demo.cls').read_bytes()

    def enable(p):
        p.evaluate("""() => {
            const original = api
            window.phrases = ['第一页左上角是什么？','删掉，然后重新编译','确认']
            window.api=(op,...args)=>{
                if (op==='voiceTranscribe') return Promise.resolve({text:phrases.shift()})
                if (op==='voiceAsrStatus') return Promise.resolve({available:true})
                return original(op,...args)
            }
            window.logoPrompts = () => mockMini.events.filter(e=>e.type==='input.standalone_event' &&
                e.content.includes('看图任务 request='))
        }""")
        p.check('#voiceAutoContext')
        p.check('#voiceGrounding')
        p.locator('#voiceStart:enabled').wait_for()
        assert p.is_checked('#voiceLocalASR')

    tool, _ = start(page,url,configure_writer=enable)
    page.wait_for_function('!busy && compiled===revision && preview.numPages===2',timeout=60000)
    speech(page)
    page.wait_for_function('logoPrompts().length===1',timeout=50000)
    token = page.evaluate("logoPrompts().at(-1).content.match(/request=([0-9a-f]+)/)[1]")
    tool('report_visual', request=token, certain=True, observation='Acme 标志', evidence='Acme 蓝色字样')
    page.wait_for_function("() => $('voiceAnswer').textContent.includes('Acme')")
    assert page.is_hidden('#voiceProposal')
    speech(page)
    page.locator('#voiceLogoCard').wait_for(timeout=60000)
    assert page.evaluate('logoPrompts().length') == 1
    assert (paper/'demo.cls').read_bytes() == before
    speech(page)
    reply = tool('review_edit',proposal_id=1,phrase='确认')
    assert 'error' not in reply, reply
    page.wait_for_function('!busy && !dirty && compiled===revision')
    assert (paper/'demo.cls').read_bytes() != before
    page.click('#voiceStop')
    print('Grounded voice routing and separate review passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        paper = root/'papers'/'Logo'
        sample(paper)
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440,height=900)),url,paper)
            guarded(browser.new_page(viewport=dict(width=1440,height=900)),url,paper)
