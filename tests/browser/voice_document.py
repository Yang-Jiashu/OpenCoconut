"""Exercise typed, provider and local transcript routes with real TeX and PDF.js.

Audio and model responses are simulated. Pass --archive for a trusted Llama 3 ZIP.
"""
import argparse
import os
from pathlib import Path
import tempfile
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from paper_document_search import MAIN
from voice_page_objects import fixture, observe_crops
from voice_location import local_editor, speech, start
from backend import modelbest, voice, voice_asr


def exercise(page, url, long):
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.set_default_timeout(16000)
    first = 76 if long else 3
    address = 'https://llama.meta.com/' if long else 'https://example.org/paper'

    def configure(p):
        observe_crops(p)
        p.evaluate("""() => {
          const original = api
          window.cues = []
          window.api = async (op,data,...rest)=>{
            if (op==='voiceTranscribe') {
              const cue = cues.shift()
              if (cue?.held) await new Promise(resolve => window.release = resolve)
              return {text:cue?.text || ''}
            }
            if (op==='ai') throw Error('unexpected AI call')
            return original(op,data,...rest)
          }
        }""")

    tool, command = start(page, url, configure_writer=configure, quick=True)
    if not page.evaluate('busy || preview.numPages'):
        page.click('#compile')
    page.wait_for_function('n=>!busy && compiled===revision && preview.numPages===n',
                           arg=93 if long else 3, timeout=90000)
    page.evaluate('window.before = [cm.getValue(),file,revision]')

    def hit(n, content):
        try:
            page.wait_for_function("""([n,text])=> preview.proofPage()===n &&
              $('pages').children[n-1].classList.contains('voice-region') &&
              !$('voiceAnswer').hidden && $('voiceAnswer').textContent.includes(text)""", arg=[n, content])
        except Exception:
            print(page.evaluate("[$('voiceMessage').textContent,$('voiceAnswer').textContent,preview.proofPage()]"))
            raise
        print('Verified page', n, page.inner_text('#voiceVisualTitle'), flush=True)

    # A full request and a model splitting the target across fields.
    reply = command('locate_source', query='跳转到那个引用的第一页')
    assert reply['page'] == first, reply
    hit(first, '参考文献')
    # A complete, read-only provider address should not wait for a slow
    # local decoder. Hold the transcript until the real highlight appears.
    page.evaluate("cues.push({text:'第一页的 Website 链接',held:true})")
    speech(page)
    page.wait_for_function("typeof window.release==='function'")
    reply = tool('explain_paper', target='第一页', question='Website 那个链接在哪')
    assert reply['page'] == 1 and address not in str(reply), reply
    hit(1, address)
    assert tool('show_page', page=2)['page'] == 1
    page.evaluate('release(); delete window.release')
    selection = tool('read_selection')
    assert 'error' in selection and 'text' not in selection
    reply = command('explain_paper', target='参考文献', question='跳到第一页')
    assert reply['page'] == first, reply
    hit(first, '参考文献')

    # The local recognizer gets the entire utterance. A truncated model
    # tool call may move the viewer early, but cannot erase the final hit.
    page.evaluate("cues.push({text:'找到跳转到那个引用的第一页',held:true})")
    speech(page)
    page.wait_for_function("typeof window.release==='function'")
    assert tool('show_page', page=1)['page'] == 1
    page.evaluate('release(); delete window.release')
    hit(first, '参考文献')
    assert tool('show_page', page=1)['page'] == first
    hit(first, '参考文献')
    page.evaluate("cues.push({text:'定位第一页里边的 website 那个链接'})")
    speech(page)
    hit(1, address)
    assert address not in str(tool('locate_source', query='Website'))

    def ask(question):
        page.fill('#voiceQuestion', question)
        page.press('#voiceQuestion', 'Enter')

    ask('定位正文第一次引用')
    hit(1,'正文首次引用')
    if long:
        ask('跳到正文首次引用对应的文献条目')
        hit(90,'Touvron')
        ask('参考文献第二页')
        hit(77,'参考文献')
        ask('定位第一页的日期')
        hit(1,'July 23, 2024')
    ask('定位第2页的 Website 链接')
    page.wait_for_function("!$('voiceAnswer').hidden && $('voiceAnswer').textContent.includes('未找到')")
    assert page.evaluate("!document.querySelector('.voice-region') && preview.proofPage()===1")
    assert page.evaluate('!shots().length && !sentImages() && !regions.length')
    assert page.evaluate("url=>!JSON.stringify(mockMini.events).includes(url)",address)
    page.click('#voiceStop')
    page.fill('#voiceQuery','跳转到参考文献的第一页')
    page.press('#voiceQuery','Enter')
    page.wait_for_function("n=>preview.proofPage()===n && $('voiceMessage').textContent.includes('参考文献')",arg=first)
    assert page.evaluate('cm.getValue()===before[0] && file===before[1] && revision===before[2]')
    assert not errors, errors
    print('Verified missing link, privacy and offline navigation',flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver, \
            patch.object(voice_asr,'status',return_value={'available':True}), \
            patch.object(modelbest,'settings',return_value=dict(
                active='', saved=[], revision='test', canRemember=False)), \
            patch.object(voice,'settings',return_value=dict(
                model='offline', revision='test', hasKey=False, canRemember=False)):
        root = Path(folder).resolve()
        with local_editor(root) as url, driver.chromium.launch(
                executable_path=os.getenv('OPENCOCONUT_TEST_CHROMIUM'),
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            if args.archive:
                fixture(root, args.archive)
            else:
                project = root/'papers'/'Sample'
                project.mkdir(parents=True)
                (project/'main.tex').write_text(MAIN, encoding='utf8')
            exercise(browser.new_page(viewport=dict(width=1440,height=900)),url,bool(args.archive))
