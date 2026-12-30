"""The reviewer rehearsal uses simulated speech, real editor tools and a real PDF."""
import csv
from pathlib import Path
import re
import shutil
import tempfile

from playwright.sync_api import sync_playwright

from voice_review import CONTROLLED, ROOT, local_editor, speech
from tools.record_minicpm import DEMO, prepare


def check_measurements(sample):
    with (ROOT/'docs/benchmarks/edit-latency.csv').open(encoding='utf8') as f:
        rows = [row for row in csv.reader(f) if row[:5] == ['after', 'Gemma 3', '26', 'voice-edit', '0']]
    values = [int(value) for row in rows for value in row[6:]]
    data = (sample/'samples.tex').read_text(encoding='utf8').split(r'\Measurements{')[1]
    assert values == [int(t) for t in re.findall(r'\d+', data)]
    assert len(values) == 21 and sorted(values)[10] == 959 and sorted(values)[19] == 1526
    assert [sum(t > limit for t in values) for limit in (1500, 1000)] == [2, 9]


def exercise(page, url):
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_default_timeout(13000)
    page.add_init_script(CONTROLLED)
    page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url+'/') else r.abort())
    prepare(page, url, reviewer=True)
    page.fill('#voiceKey', 'offline-test')
    page.click('#voiceSave')
    page.wait_for_function('() => !busy && compiled === revision && preview.numPages === 2')
    page.evaluate((DEMO/'reviewer-cues.js').read_text(encoding='utf8'))
    text = """async n => (await (await preview.doc.getPage(n)).getTextContent()).items.map(t=>t.str).join('')"""
    raw = page.evaluate(text, 2)
    original = page.evaluate('cm.getValue()')
    page.click('#voiceStart')
    page.wait_for_function('() => mockMini.events.length')
    page.evaluate("() => {mockMini.ready=true; mockMini.receive({type:'session.created'})}")
    page.get_by_text('01 / 05', exact=False).first.wait_for()
    page.evaluate(r"""() => {
      mockMini.tool('read','read_selection',{})
      mockMini.receive({type:'response.spoken.delta',audio:btoa('\0'.repeat(24000*4*5)),sample_rate:24000})
    }""")
    page.get_by_text('02 / 05', exact=False).first.wait_for()
    assert not page.evaluate('reviewerOverlap()')
    selected = page.evaluate("JSON.parse(mockMini.results('read')[0].content).text")
    assert r'\LatencyPlot{1500}' in selected and r'\MeasurementTable' not in selected
    speech(page)
    assert page.evaluate('reviewerOverlap()')
    page.evaluate("mockMini.receive({type:'response.spoken.end',reason:'listen'})")
    revised = selected[:selected.index(r'\LatencyPlot')] + r"""\LatencyPlot{1000}
\Metrics{Median}{\Median\,ms}
        {P95}{\Tail\,ms}
        {Over 1 s}{\LateCount/21}
\Finding{The median was \Median\,ms, but
\LateCount{} of 21 updates took more than a second.}"""
    page.evaluate("replacement=>mockMini.tool('edit','propose_edit',{replacement})", revised)
    page.get_by_text('03 / 05', exact=False).first.wait_for()
    assert page.evaluate('cm.getValue()') == original
    # Reject the first wording. Neither the source nor the rendered document
    # should change while the author asks for a different conclusion.
    document = page.evaluate("$('pages').dataset.documentId")
    speech(page)
    page.evaluate("""() => {
      const {proposal_id}=JSON.parse(mockMini.results('edit')[0].content)
      mockMini.tool('discard','review_edit',{proposal_id,phrase:'放弃'})
    }""")
    page.wait_for_function("() => $('voiceProposal').hidden")
    assert '已放弃' in page.evaluate("JSON.parse(mockMini.results('discard')[0].content).status")
    assert page.evaluate('cm.getValue()') == original
    assert page.evaluate("$('pages').dataset.documentId") == document
    assert not page.evaluate('reviewerVerified()')
    speech(page)
    revised = revised.split(r'\Finding{')[0] + r"""\Finding{\LateCount{} of 21 updates took more than a second,
despite a median of \Median\,ms.}"""
    page.evaluate("replacement=>mockMini.tool('revise','propose_edit',{replacement})", revised)
    page.get_by_text('03 / 05', exact=False).first.wait_for()
    assert page.evaluate('cm.getValue()') == original
    speech(page)
    page.evaluate("""() => {
      const {proposal_id}=JSON.parse(mockMini.results('revise')[0].content)
      mockMini.tool('accept','review_edit',{proposal_id,phrase:'确认'})
    }""")
    page.wait_for_function('() => window.reviewerVerified()', timeout=60000)
    page.get_by_text('04 / 05', exact=False).first.wait_for()
    assert page.evaluate('cm.getValue()') == original.replace(selected, revised)
    assert '9of21updates' in re.sub(r'\s+', '', page.evaluate(text, 1))
    assert page.evaluate(text, 2) == raw
    page.evaluate("mockMini.tool('next','show_page',{page:2})")
    page.get_by_text('05 / 05', exact=False).first.wait_for()
    speech(page)
    page.evaluate("mockMini.tool('stop','end_call',{phrase:'结束通话'})")
    page.wait_for_function("() => mockMini.tracks[0].readyState==='ended'")
    assert page.evaluate('reviewerVerified()')
    assert not errors, errors
    print('Reviewer scene passed with synthetic model calls, real PDF and unchanged raw data')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root/'papers'/'Paper'
        sample.mkdir(parents=True)
        for name in ('main.tex', 'latency.sty', 'samples.tex'):
            shutil.copyfile(DEMO/'reviewer'/name, sample/name)
        check_measurements(sample)
        with local_editor(root) as url, driver.chromium.launch(
                args=['--mute-audio', '--autoplay-policy=no-user-gesture-required']) as browser:
            exercise(browser.new_page(viewport=dict(width=1440, height=900)), url)
