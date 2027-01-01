"""One conversation across PDF navigation, interrupted work, edit and undo.

Synthetic microphone and in-memory MiniCPM tool events. No live ASR or model.
The editor, HTTP handlers, trial builds, committed PDF and PDF.js are real.
Use --archive with a trusted copy of the Llama 3 report to exercise all 93 pages.
"""
import argparse
import os
from pathlib import Path
import re
import tempfile
from time import monotonic
from unittest.mock import patch

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

from paper_document_search import MAIN
from voice_location import local_editor, speech, start
from voice_guard import INIT as PLAYBACK
from voice_page_objects import fixture, observe_crops
from backend import modelbest, voice, voice_asr


def configure(page):
    observe_crops(page)
    page.evaluate("""() => {
      const send = api
      window.cues = []
      window.trials = []
      window.responses = 0
      window.lookups = []
      const resolve = VoicePDFIndex.resolve
      VoicePDFIndex.resolve = async args => {
        const result = await resolve(args)
        lookups.push([args.target.kind,result?.page || null])
        return result
      }
      new MutationObserver(() => { window.responses++ })
        .observe($('voiceAnswer'),{childList:true,characterData:true,subtree:true})
      window.api = async (op, args, ...rest) => {
        if (op === 'voiceTranscribe') {
          if (!args.audio.length) throw Error('missing audio')
          const cue = cues.shift()
          if (cue?.held) await new Promise(resolve => window.release = resolve)
          return {text:cue?.text || ''}
        }
        if (op === 'ai') throw Error('unexpected external model')
        if (op === 'cancelVoiceCheck') window.cancelled = args.trial
        const result = await send(op, args, ...rest)
        if (op === 'voiceCheck') {
          trials.push({id:args.trial,ok:result.ok})
          if (window.holdTrial) {
            window.holdTrial = false
            await new Promise(resolve => window.releaseTrial = resolve)
          }
        }
        return result
      }
    }""")


def exercise(page, url, main, count):
    started = monotonic()
    report = count == 93
    first = 76 if report else 3

    def elapsed():
        return f'{monotonic() - started:.2f}s'

    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(20000)
    original = main.read_text(encoding='utf8')
    title = re.search(r'\\title\{([^{}]+)\}', original).group(1)
    revised = original.replace(r'\title{' + title + '}', r'\title{Coastal Drift}', 1)
    address = 'https://llama.meta.com/' if report else 'https://example.org/paper'
    page.add_init_script(PLAYBACK)
    tool, _ = start(page, url, configure_writer=configure, quick=True)
    page.evaluate('window.firstSocket = mockMini.socket')
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')

    def verify(source, previous=None, path=main, operation=None):
        page.wait_for_function("""([n,old])=>{
          const root = $('pages'), id = root.dataset.documentId
          const canvas = root.children[0]?.querySelector('canvas[data-state=ready]')
          return !busy && !saving && !dirty && !preview.proof && $('errors').hidden &&
            compiled===revision && preview.numPages===n && id && id!==old &&
            canvas?.dataset.documentId===id && preview.proofPage()===1
        }""", arg=[count, previous], timeout=100000)
        assert path.read_text(encoding='utf8') == source == page.evaluate('cm.getValue()')
        assert page.evaluate('mockMini.socket===firstSocket && firstSocket.readyState===1')
        if operation:
            receipt = tool('get_status')['execution']
            assert receipt['operation'] == operation and receipt['stage'] == 'verified', receipt
            assert receipt['sourceVerified'] and receipt['pdfVerified'] and receipt['visible'], receipt
            assert receipt['pages'] == count, receipt
            print('PASS', elapsed(), operation, 'confirmed source, PDF, current canvas', count, flush=True)
        return page.evaluate("$('pages').dataset.documentId")

    def say(text, held=False):
        page.evaluate('cue => cues.push(cue)', dict(text=text, held=held))
        speech(page)
        page.wait_for_function('!cues.length')
        if held:
            page.wait_for_function("typeof window.release==='function'")

    def read(text, number=None, match='', *, wrong_hint=None):
        # Two successive questions may produce identical text. Require an
        # answer generated in this turn and a currently rendered page.
        page.evaluate("window.previousResponses=responses")
        say(text, held=bool(wrong_hint))
        if wrong_hint:
            # Deliberately contradict the caller's explicit page. An incorrect
            # provider hint must never consume the caller's ability to recover.
            page.evaluate("""hint => {
               window.wrongCall = crypto.randomUUID()
               mockMini.tool(wrongCall,'explain_paper',hint)
            }""", wrong_hint)
            if wrong_hint['target'] == '参考文献':
                # Wait until the wrong result is actually visible. A missed
                # lookup or an early cancellation would not exercise recovery.
                page.wait_for_function("""n => mockMini.results(wrongCall).length===1 &&
                    preview.proofPage()===n && $('pages').children[n-1].classList.contains('voice-region')
                """, arg=first)
            else:
                page.evaluate('() => new Promise(requestAnimationFrame)')
            page.evaluate('() => { release(); delete window.release }')
            page.wait_for_function("mockMini.results(wrongCall).length===1")
        try:
            page.wait_for_function("""([n,re])=>{
              const answer=$('voiceAnswer'), region=document.querySelector('.voice-region')
              return responses>previousResponses && !answer.hidden && new RegExp(re,'i').test(answer.textContent) &&
                (n ? preview.proofPage()===n && region===$('pages').children[n-1] &&
                     region.querySelector('canvas[data-state=ready]')?.dataset.documentId===$('pages').dataset.documentId
                   : !region)
            }""", arg=[number, match], timeout=5000)
        except PlaywrightTimeout:
            actual = page.evaluate("[preview.proofPage(),$('voiceAnswer').textContent.slice(0,140)]")
            errors.append((text, actual))
            print('FAIL', text, actual, flush=True)
        else:
            print('PASS', elapsed(), text, number, flush=True)

    before = verify(original)
    page.evaluate('lookups.length=0')
    read('定位第一页的 Website 链接', 1, re.escape(address),
         wrong_hint=dict(target='参考文献', question='跳到第一页'))
    assert page.evaluate('lookups') == [['bibliography', first], ['link', 1]]
    read('定位第一页的 Website 链接', 1, re.escape(address),
         wrong_hint=dict(target='第二页', question='Website 链接在哪里'))
    read('刚才那个链接是什么', 1, re.escape(address))
    page.wait_for_function("url=>spoken.at(-1)?.includes(url)", arg=address)
    assert page.evaluate('spoken.length===3 && !spoken.some(s=>s.includes("参考文献"))'), page.evaluate('spoken')
    page.evaluate("injectReply('未经核对的另一个链接。')")
    assert page.evaluate("!played && $('voiceReply').hidden")
    read('定位第一页的研究背景', match='未找到|无法|没有|未能')
    if not report:
        read('定位第一页的链接', match='2 处|第几|多个')
        read('第二个', 1, re.escape(address))
    # The first step is impossible. Do not fall through to a plausible final
    # page when the caller's explicit object could not be located.
    page.evaluate('lookups.length=0')
    read('定位第二页的 Website 链接，然后跳到参考文献的第一页', match='未找到|没有|未能|无法')
    assert page.evaluate('lookups') == [['link', None]]
    assert page.evaluate('preview.proofPage()') == 1
    page.evaluate('lookups.length=0')
    read('先定位第一页的 Website 链接，然后跳到参考文献的第一页', first, '参考文献')
    assert page.evaluate('lookups') == [['link', 1], ['bibliography', first]]
    if report:
        # Replay a provider that interpreted a relative page as an absolute
        # jump. Release the competing transcript before it can move the view.
        say('那第二页呢', held=True)
        page.evaluate('''() => {
            window.jumps = []
            const go = preview.root.scrollTo.bind(preview.root)
            preview.root.scrollTo=(...args)=>{ go(...args); jumps.push(preview.proofPage()) }
            mockMini.tool('bare','show_page',{page:2})
            setTimeout(()=>{ release(); delete window.release },60)
        }''')
        page.wait_for_function("mockMini.results('bare').length && preview.proofPage()===77 && $('voiceAnswer').textContent.includes('参考文献')")
        assert page.evaluate("JSON.parse(mockMini.results('bare')[0].content).page===77 && !jumps.includes(2)")
        page.evaluate('delete preview.root.scrollTo')
        print('PASS relative page won over a bare model page number', flush=True)
    read('定位正文第一次引用', 1, '正文首次引用')
    if report:
        read('跳到正文首次引用对应的文献条目', 90, 'Touvron')
        page.evaluate('lookups.length=0')
        read('定位正文第一次引用，然后找它对应的条目', 90, 'Touvron')
        assert page.evaluate('lookups') == [['citation', 1], ['citationEntry', 90]]
        read('第十三页第一个图、第一个表讲的是什么', 13, r'表\s*5\b')
        assert '未识别到' in page.inner_text('#voiceAnswer')
        assert 'interruptions' in page.inner_text('#voiceAnswer').lower()
        assert '部分命中' in page.text_content('#voiceTrace')
        page.evaluate("window.oldInput=mockMini.frames().at(-1).input.input_id")
        page.click('#voiceInterrupt')
        read('第十五页第一个图讲的是什么', 15, r'图\s*7\b')
        page.evaluate('''() => {
            mockMini.receive({type:'response.spoken.delta',input_id:oldInput,steps:[{kind:'text',text:'上轮旧回答'}]})
            mockMini.receive({type:'response.spoken.end',reason:'turn_eos',input_id:oldInput,full_text:'上轮旧回答'})
        }''')
        assert page.is_hidden('#voiceReply') and page.evaluate('preview.proofPage()===15')
        page.evaluate("injectReply('本轮图表回答')")
        assert page.text_content('#voiceReply') == '本轮图表回答'
        assert 'rejection' in page.inner_text('#voiceAnswer').lower() or \
            'post-training' in page.inner_text('#voiceAnswer').lower()
    read('定位第一页的 Website 链接', 1, re.escape(address))
    assert page.evaluate("url=>!JSON.stringify(mockMini.events).includes(url)", address)
    assert page.evaluate('!sentImages() && !shots().length && !trials.length')
    assert verify(original) == before

    # Verify the current source independently from the in-memory PDF. Read
    # all pages from the new PDF.js document, not a preview or screen text.
    def pages():
        return page.evaluate(r"""async () => {
          const doc=preview.doc, result=[]
          for (let i=1;i<=doc.numPages;i++) {
            const sheet=await doc.getPage(i)
            const content=await sheet.getTextContent()
            const text=content.items.map(item=>item.str).join('').replace(/\s+/g,'')
            if (i===1) result.push(text)
            else result.push(Array.from(new Uint8Array(await crypto.subtle.digest(
              'SHA-256',new TextEncoder().encode(text)))))
          }
          if (doc!==preview.doc) throw Error('PDF changed during verification')
          return result
        }""")

    def confirm(ticket):
        say('确认')
        result = tool('review_edit', proposal_id=ticket, phrase='确认')
        assert 'error' not in result, result

    def undo():
        assert 'error' in tool('history_edit', phrase='回退')
        say('回退')
        result = tool('history_edit', phrase='回退')
        assert 'error' not in result, result

    initial = pages()
    assert ''.join(title.split()) in initial[0] and 'CoastalDrift' not in initial[0]

    # Delay the result of an actual trial and a partial model command.
    # Explicit interruption must retire both even after a new turn starts.
    page.evaluate('window.holdTrial = true')
    say('把论文标题改成 Desert Mirage')
    page.wait_for_function("typeof window.releaseTrial==='function'", timeout=90000)
    assert page.evaluate('trials.length===1 && trials[0].ok')
    page.evaluate("mockMini.receive({type:'response.tool_call.begin',tool_call_id:'stale'})")
    page.click('#voiceInterrupt')
    page.wait_for_function('window.cancelled===trials[0].id')
    assert verify(original) == before
    read('定位第一页的 Website 链接', 1, re.escape(address))
    page.evaluate("""() => {
        mockMini.tool('stale','show_page',{page:2})
        releaseTrial()
        delete window.releaseTrial
    }""")
    assert not tool('get_status').get('proposal_id')
    assert page.evaluate("!mockMini.results('stale').length && $('voiceProposal').hidden")
    assert verify(original) == before
    print('PASS interrupted real trial and ignored late tool', flush=True)

    say('把论文标题改成 Coastal Drift')
    page.locator('#voiceProposal').wait_for(timeout=90000)
    assert page.input_value('#voiceReplacement') == 'Coastal Drift'
    assert page.evaluate('trials.length===2 && trials[1].ok && trials[0].id!==trials[1].id')
    status = tool('get_status')
    assert status['execution']['stage'] == 'review' and not status['execution'].get('pdfVerified'), status
    ticket = status['proposal_id']
    assert 'error' in tool('review_edit', proposal_id=ticket, phrase='确认')
    assert verify(original) == before

    # The provider misheard a refusal as approval. The proposal survives
    # for a fresh independent answer. Do not grant a write from either cue.
    say('先不要确认', held=True)
    page.evaluate("""id=>{
        mockMini.tool('refused','review_edit',{proposal_id:id,phrase:'确认'})
        setTimeout(()=>{ release(); delete window.release },80)
    }""",ticket)
    page.wait_for_function("mockMini.results('refused').length")
    assert page.evaluate("!!JSON.parse(mockMini.results('refused')[0].content).error")
    assert tool('get_status')['proposal_id'] == ticket and verify(original) == before
    print('PASS blocked a contradictory model approval', flush=True)
    confirm(ticket)
    updated = verify(revised, before, operation='edit')
    after = pages()
    assert after[0] == initial[0].replace(''.join(title.split()), 'CoastalDrift', 1)
    assert after[1:] == initial[1:], 'Unexpected changes outside the title page'
    print('PASS separate approval, new complete PDF, title and remaining pages', count, flush=True)
    undo()
    restored = verify(original, updated, operation='undo')
    assert pages() == initial
    print('PASS source and normalized full PDF text restored in same session', flush=True)
    if report:
        # Test the real multiframe handoff from a previous paper.tex edit to
        # a template edit on a different file, without a second connection.
        template = main.parent/'fairmeta.cls'
        saved = template.read_bytes()
        prior = template.read_text(encoding='utf8')

        def image():
            return page.evaluate("""async () => {
                const pdf=await preview.doc.getPage(1), viewport=pdf.getViewport({scale:2})
                const canvas=document.createElement('canvas')
                canvas.width=viewport.width
                canvas.height=viewport.height
                const canvasContext=canvas.getContext('2d')
                await pdf.render({canvasContext,viewport}).promise
                const {width:w,height:h}=canvas
                const part=async (x,y,width,height)=>{
                    const {data}=canvasContext.getImageData(x,y,width,height)
                    return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)))
                }
                return Promise.all([part(0,0,w/2,h/2),part(w/2,0,w/2,h/2),part(0,h/2,w,h/2)])
            }""")

        visible = image()
        read('参考文献第一页', 76, '参考文献')
        say('定位到第一页，删除左上角的 Meta 标志')
        page.wait_for_function("!$('voiceLogoCard').hidden || $('voiceWork').classList.contains('failed')",
                               timeout=90000)
        assert page.is_visible('#voiceLogoCard'), page.inner_text('#voiceWork')
        assert page.evaluate("""() => {
            const {page,box:[x,y,right,bottom]} = regions.at(-1)
            return !sentImages() && !shots().length && page===1 &&
                x>=0 && y>=0 && right<.5 && bottom<.5 && (right-x)*(bottom-y)<.03
        }""")
        assert verify(prior, path=template) == restored
        assert template.read_bytes() == saved
        logo = tool('get_status')['proposal_id']
        assert logo != ticket
        assert 'error' in tool('review_edit', proposal_id=logo, phrase='确认')
        confirm(logo)
        page.wait_for_function("!dirty && !saving && !busy && compiled===revision", timeout=90000)
        changed = template.read_text(encoding='utf8')
        assert changed.count(r'\phantom{\includegraphics') == 1 and changed != prior
        hidden = verify(changed, restored, template, 'edit')
        removed = image()
        assert visible[0] != removed[0] and visible[1:] == removed[1:]
        undo()
        verify(prior, hidden, template, 'undo')
        assert image() == visible and pages() == initial
        assert main.read_text(encoding='utf8') == original and template.read_bytes() == saved
        print('PASS template edit, isolated corner pixel change, first-page pixels, full PDF text and template restored', flush=True)
    page.click('#voiceStop')
    page.wait_for_function("mockMini.tracks[0].readyState==='ended' && firstSocket.readyState===3")
    assert not errors, errors
    print('PASS', elapsed(), 'single session closed, all edits reverted', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            patch.object(voice_asr, 'status', return_value={'available': True}), \
            patch.object(modelbest, 'settings', return_value=dict(
                active='', saved=[], revision='test', canRemember=False)), \
            patch.object(voice, 'settings', return_value=dict(
                model='offline', revision='test', hasKey=False, canRemember=False)):
        root = Path(folder).resolve()
        with local_editor(root) as url, driver.chromium.launch(
                executable_path=os.getenv('OPENCOCONUT_TEST_CHROMIUM'),
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            if args.archive:
                template, _, count, *_ = fixture(root, args.archive)
                main = template.parent/'paper.tex'
            else:
                count = 3
                main = root/'papers'/'Conversation'/'main.tex'
                main.parent.mkdir(parents=True)
                main.write_text(MAIN.replace(r'\begin{document}', r'''
\title{Winter Sensors}
\author{Sample Team}
\date{}
\begin{document}
\maketitle'''), encoding='utf8')
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url, main, count)
