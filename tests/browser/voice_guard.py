"""Untrusted playback and local routing. Optional pair of synthetic WAVs uses real whisper.cpp."""
import base64
from pathlib import Path
import sys
import tempfile
import time

from playwright.sync_api import sync_playwright
from voice_explain import MAIN, STUDY, local_editor, start, speech

# Muted browser and mock model, real local editor, Web Audio and TeX source.
# Record only the texts queued for local synthesis and count remote PCM starts.
INIT = r"""
window.spoken = []
window.stopped = window.played = 0
Object.defineProperty(window,'speechSynthesis',{value:{
    getVoices:()=>['zh-CN','en-US'].map(lang=>({lang,localService:true})),
    speak:u=>spoken.push(u.text), cancel:()=>stopped++
}})
window.SpeechSynthesisUtterance = class { constructor(text){this.text=text} }
const oldStart = AudioBufferSourceNode.prototype.start
AudioBufferSourceNode.prototype.start = function(...args) {
    if(this.buffer?.length===2400 && this.buffer.sampleRate===24000) played++
    return oldStart.apply(this,args)
}
const dest = AudioContext.prototype.createMediaStreamDestination
AudioContext.prototype.createMediaStreamDestination = function(...args) {
    return window.synthetic = dest.apply(this,args)
}
window.injectReply = text => {
    mockMini.receive({type:'response.spoken.delta',steps:text?[{kind:'text',text}]:[],
        audio:btoa('\0'.repeat(2400*4)),sample_rate:24000})
    mockMini.receive({type:'response.spoken.end',reason:'turn_eos',full_text:text})
}
"""

def exercise(browser, url, wavs):
    page = browser.new_page(viewport=dict(width=1380,height=800))
    page.set_default_timeout(22000)
    errors = []
    page.on('pageerror',lambda e: errors.append(str(e)))
    page.add_init_script(INIT)
    # The optional WAV path exercises the real offline system renderer.

    def prepare(page):
        if wavs:
            page.evaluate("""() => {
                speechSynthesis.getVoices = () => []
                const play = HTMLMediaElement.prototype.play
                HTMLMediaElement.prototype.play = async function(...args) {
                    if (!this.src.startsWith('data:audio/wav;base64,UklGR')) throw Error('unexpected audio')
                    await play.apply(this,args)
                    spoken.push(this.src.length)
                }
            }""")
        page.evaluate("""real => {
            const original = api
            window.requested = []
            window.texts = []
            window.mode = 'reject'
            window.api = async (op,args,...rest) => {
                if (!real && op==='voiceAsrStatus') return {available:true,engine:'test'}
                if (op==='voiceTranscribe') {
                    if (!args.audio.length) throw Error('no local mic input')
                    requested.push(op)
                    if (!real) return {text:texts.shift() || ''}
                }
                if (op==='aiSettings') return {provider:'ollama',revision:'test',
                    model:'offline',baseUrl:'http://127.0.0.1:11434'}
                if (op==='ai') {
                    requested.push(op)
                    if (real) throw Error('unexpected writer')
                    if (args.prompt.startsWith('独立核验')) return JSON.stringify({
                        verdicts:[{sourceId:'S1',entailed:true}],inScope:true})
                    if (mode==='hold') await new Promise(resolve=>window.release=resolve)
                    return JSON.stringify({claims:[{
                        text:mode==='reject'?'37 个传感器全部失效。':'在冰水浴中校准了 37 个传感器。',
                        sourceId:'S1',quote:'We calibrated 37 sensors in an ice bath.'}]})
                }
                return original(op,args,...rest)
            }
        }""", bool(wavs))
        page.check('#voiceGrounding')
        if not wavs:
            page.check('#voiceReason')
        page.wait_for_function("() => !document.getElementById('voiceStart').disabled")
        assert page.is_checked('#voiceLocalASR'), 'Run the optional local ASR installer first'
    tool,_ = start(page,url,configure_writer=prepare)
    page.wait_for_timeout(600)
    page.fill('#voiceQuery','Calibration')
    page.locator('#voiceQuery').press('Enter')
    page.wait_for_function("() => file==='study.tex' && cm.getSelection().includes('Calibration')")
    page.evaluate("injectReply('错误回答，校准了99个传感器。');injectReply('')")
    assert page.evaluate('played===0 && spoken.length===0')
    assert not page.is_visible('#voiceReply')

    if wavs:
        for index,path in enumerate(wavs):
            before = time.monotonic()
            page.evaluate("""async encoded=>{
                const ctx = mockMini.context
                const src = ctx.createBufferSource()
                const data = Uint8Array.from(atob(encoded), c=>c.charCodeAt(0))
                src.buffer = await ctx.decodeAudioData(data.buffer)
                src.connect(synthetic)
                src.start()
            }""", base64.b64encode(Path(path).read_bytes()).decode('ascii'))
            page.wait_for_function('n => spoken.length>n',arg=index)
            print('Local turn',index+1,round(time.monotonic()-before,2),'s, including input',
                  page.text_content('#voiceHeard'),page.text_content('#voiceAnswer'))
            assert ('论文摘录' if index else '章节正文') in page.text_content('#voiceAnswer')
            assert '依据不足' not in page.text_content('#voiceGuardState')
    else:
        # No model tool call at all. The local ASR route must still fetch
        # this section and reject a same-number fabrication, even with approval.
        page.evaluate("texts.push('这一节讲了什么？')")
        speech(page)
        page.wait_for_function("() => spoken.length===1")
        assert page.evaluate("requested.join(',')==='voiceTranscribe,ai,ai'")
        assert '37 sensors' in page.text_content('#voiceAnswer')
        page.evaluate("injectReply('S1 的 37 个传感器全失效了。')")
        assert page.evaluate("played===0 && spoken.every(t=>!t.includes('失效'))")
        assert 'error' in tool('propose_edit',replacement='unrequested')
        assert not page.is_visible('#voiceProposal')
        # A verified, exact quote can support a Chinese explanation.
        page.evaluate("mode='ok';texts.push('讲讲这一节')")
        speech(page)
        page.wait_for_function("() => spoken.length===2")
        assert '冰水浴' in page.text_content('#voiceAnswer')
        assert page.evaluate('stopped>0')
        # A late writer cannot speak after the user interrupts.
        page.evaluate("mode='hold';texts.push('讲讲这一节')")
        speech(page)
        page.wait_for_function("() => !!window.release")
        page.click('#voiceInterrupt')
        page.evaluate("release()")
        page.wait_for_timeout(200)
        assert page.evaluate('spoken.length===2 && played===0')
        assert not page.is_visible('#voiceAnswer')
        # Typed fallback also goes through the guarded evidence path.
        page.evaluate("mode='ok'")
        page.fill('#voiceQuestion','这篇论文讲了什么？')
        page.locator('#voiceQuestion').press('Enter')
        page.wait_for_function('() => spoken.length===3')
        assert '论文摘录' in page.text_content('#voiceAnswer')
        # A pending ASR result must not authorize a wrong-target model call.
        page.evaluate("""() => {
            const previous = api
            api = async (op,...args) => {
                if (op === 'voiceTranscribe') {
                    await new Promise(resolve => { window.recognized=resolve })
                    return {text:'本节讲了什么？'}
                }
                return previous(op,...args)
            }
        }""")
        speech(page)
        page.wait_for_function('() => !!window.recognized')
        page.evaluate("""() => {
            mockMini.tool('early','propose_edit',{replacement:'Changed by the wrong tool'})
            window.recognized()
        }""")
        page.wait_for_function("() => mockMini.results('early').length && spoken.length===4")
        assert 'error' in page.evaluate("JSON.parse(mockMini.results('early')[0].content)")
        assert not page.is_visible('#voiceProposal')
        # A new cursor position must displace a previous whole-paper scope.
        for question, expected in [('这篇论文说了什么？','论文摘录'),('那讲了什么？','定位段落')]:
            if expected == '定位段落':
                page.evaluate("cm.setCursor(4,6)")
                assert not page.is_visible('#voiceAnswer')
            page.fill('#voiceQuestion',question)
            page.locator('#voiceQuestion').press('Enter')
            page.wait_for_function("s => document.querySelector('#voiceAnswer').textContent.includes(s)",arg=expected)
        assert 'Only 2 sensors' in page.text_content('#voiceAnswer')
        assert '37 sensors' not in page.text_content('#voiceSources')
        # Two bursts while the first decoder is busy belong to one request.
        # A joined transcript cannot confirm an edit or trigger spoken retries.
        page.evaluate("""() => {
            const previous = api
            window.bursts = []
            window.beforeRetries = spoken.length
            api = async (op,args,...rest) => {
                if (op !== 'voiceTranscribe') return previous(op,args,...rest)
                bursts.push(atob(args.audio).length)
                if (bursts.length === 1) {
                    await new Promise(resolve => { window.finishFirst=resolve })
                    return {text:'看第一页'}
                }
                return {text:bursts.length === 2 ? '确认' : 'Me，'}
            }
        }""")
        # Do not wait for a silent 1 s transport frame here. The second
        # onset has to be within the decoder's 1.4 s continuation window.
        page.evaluate("""() => {
            const m = mockMini
            m.gain.gain.setValueAtTime(.15,m.context.currentTime)
            m.gain.gain.setValueAtTime(0,m.context.currentTime+.16)
        }""")
        page.wait_for_function('() => !!window.finishFirst')
        speech(page)
        page.evaluate('finishFirst()')
        page.wait_for_function("() => $('voiceAnswer').textContent.includes('单独再说')")
        assert page.evaluate('bursts.length===2 && bursts[1]>bursts[0]+1600')
        speech(page)
        page.wait_for_function("() => $('voiceAnswer').textContent.includes('没听清')")
        assert page.evaluate('spoken.length===beforeRetries && bursts.length===3')
        assert not page.is_visible('#voiceProposal')
    assert page.evaluate('cm.getValue()') == STUDY
    assert not errors,errors
    page.click('#voiceStop')
    assert not page.is_visible('#voiceGuard')
    page.close()
    print('Guarded local routing, evidence and output passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'study.tex').write_text(STUDY, encoding='utf8')
        (sample/'ending.tex').write_text('\\section{Conclusion}\nWe recommend weekly checks.\n',encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio','--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser,url,sys.argv[1:])
