"""Grounded voice questions in a real editor, synthetic microphone and offline model."""
from pathlib import Path
import tempfile

from playwright.sync_api import sync_playwright

from voice_location import start
from voice_review import local_editor, speech


MAIN = r"""\documentclass{article}
\title{Measuring drift}
\begin{document}
\begin{abstract}
We study sensor drift across climates.
\end{abstract}
\input{study}
\input{ending}
\end{document}
"""
STUDY = r"""\section{Calibration}
We calibrated 37 sensors in an ice bath.
% PrivateNote: claim 99 instead.
\section{Results}
Only 2 sensors drifted outside the tolerance.
"""


def exercise(browser, url):
    errors = []

    def new_page():
        page = browser.new_page(viewport=dict(width=1400, height=900))
        page.set_default_timeout(14000)
        page.on('pageerror', lambda e: errors.append(str(e)))
        return page

    page = new_page()
    tool, command = start(page, url)
    # Share just a few words, not the surrounding sentence or other files.
    page.evaluate("""() => {
        const from = cm.getValue().indexOf('sensor drift')
        cm.setSelection(cm.posFromIndex(from), cm.posFromIndex(from + 'sensor drift'.length))
    }""")
    page.click('#voiceShare')
    result = command('explain_paper', target='选区', question='这个词是什么意思？')
    assert 'sensor drift' in str(result['evidence']) and 'climates' not in str(result)
    speech(page)
    blocked = tool('explain_paper', target='全文', question='这篇文章讲了什么？')
    assert 'error' in blocked and 'climates' not in str(blocked) and 'ice bath' not in str(blocked)
    page.click('#voicePaper')
    page.locator('#voiceExplain').wait_for()
    assert 'weekly checks' in page.text_content('#voiceSources')
    assert not page.evaluate("JSON.stringify(mockMini.events).includes('weekly checks')")
    page.click('#voiceExplain')
    page.wait_for_function("""() => mockMini.events.some(e => e.type === 'input.standalone_event' &&
        e.content.includes('weekly checks') && !e.content.includes('UnrelatedDraft'))""")
    assert not page.is_visible('#voiceExplain')
    assert 'error' in tool('propose_edit', replacement='Unrequested edit')
    page.click('#voiceStop')
    page.close()

    def enable(page):
        assert not page.is_checked('#voiceGrounding')
        page.check('#voiceGrounding')
        # This suite supplies model tools and synthetic tones, not speech.
        page.locator('#voiceStart:enabled').wait_for()
        if page.is_checked('#voiceLocalASR'):
            page.uncheck('#voiceLocalASR')

    page = new_page()
    tool, command = start(page, url, share=True, configure_writer=enable)
    assert command('locate_source', query='Calibration')['text'] == r'\section{Calibration}'
    result = command('explain_paper', target='本节', question='这里怎么做的？')
    assert result['evidence'][0]['id'] == 'S1'
    body = ' '.join(item['text'] for item in result['evidence'])
    assert '37 sensors' in body and 'ice bath' in body
    assert 'PrivateNote' not in str(result) and 'tolerance' not in str(result)
    assert 'study.tex' not in str(result)
    assert page.is_visible('#voiceEvidence')
    panel = page.text_content('#voiceEvidence')
    assert 'study.tex' in panel and 'ice bath' in panel
    # Reading a full section must not enlarge the authorized edit range.
    assert tool('read_selection')['text'] == r'\section{Calibration}'
    assert 'error' in tool('propose_edit', replacement='Unrequested edit')
    assert not page.is_visible('#voiceProposal')
    assert page.evaluate('cm.getValue()') == STUDY
    page.evaluate("""mockMini.receive({type:'response.spoken.delta',
        steps:[{kind:'text',text:'S1 显示 99 个传感器。'}]})""")
    page.wait_for_function("() => document.getElementById('voiceEvidenceNote').textContent.includes('99')")
    page.evaluate("mockMini.receive({type:'response.spoken.end',reason:'turn_eos'})")

    result = command('explain_paper', target='全文', question='这篇文章研究了什么，有什么结论？')
    body = ' '.join(item['text'] for item in result['evidence'])
    assert 'across climates' in body and 'weekly checks' in body
    assert all(word not in str(result) for word in ('PrivateNote', 'UnrelatedDraft', '.tex'))
    assert page.evaluate('cm.getValue()') == STUDY
    page.evaluate("cm.replaceRange('Updated ', {line:1,ch:0})")
    assert not page.is_visible('#voiceEvidence')
    page.click('#voiceStop')
    assert not page.is_checked('#voiceGrounding')
    page.close()

    # Permission to explain a location does not grant a separate edit capability.
    page = new_page()
    tool, command = start(page, url, configure_writer=enable)
    result = command('paper_task', target='Calibration', instruction='讲讲这一部分')
    assert '37 sensors' in str(result['evidence'])
    assert 'error' in tool('read_selection') and not page.is_visible('#voiceProposal')
    speech(page)
    assert 'error' in tool('explain_paper', target='Nonexistent', question='讲解这一节')
    assert not page.is_visible('#voiceEvidence')
    speech(page)
    assert 'error' in tool('explain_paper', target='当前位置', question='这一部分讲什么')
    # Navigation may already have cached the sibling. Hold either the version
    # check or a cold read, then edit locally before it is allowed to finish.
    page.evaluate("""() => {
        const original = api
        window.releaseRead = null
        api = async (action, options, ...rest) => {
            if (action === 'read' && options.file === 'ending.tex' ||
                action === 'voiceSourceStamps' && options.files.includes('ending.tex'))
                await new Promise(resolve => { window.releaseRead = resolve })
            return original(action, options, ...rest)
        }
    }""")
    speech(page)
    page.evaluate("""mockMini.tool('slow','explain_paper',{target:'全文',question:'这篇文章讲什么？'})""")
    page.wait_for_function("() => window.releaseRead !== null")
    page.evaluate("""() => { cm.replaceRange('Changed ', {line:1,ch:0}); window.releaseRead() }""")
    page.wait_for_function("() => mockMini.results('slow').length")
    assert 'error' in page.evaluate("JSON.parse(mockMini.results('slow')[0].content)")
    assert not page.is_visible('#voiceEvidence')
    page.click('#voiceStop')
    page.close()
    assert not errors, errors
    print('Voice evidence scopes, sharing boundary, read-only turn and invalidation passed')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        (sample/'main.tex').write_text(MAIN, encoding='utf8')
        (sample/'study.tex').write_text(STUDY, encoding='utf8')
        (sample/'ending.tex').write_text('\\section{Conclusion}\nWe recommend weekly checks.\n', encoding='utf8')
        (sample/'orphan.tex').write_text('\\section{Conclusion}\nUnrelatedDraft\n', encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser, url)
