"""Time in-app voice tools with a simulated peer and a real 18-page PDF."""
from pathlib import Path
import statistics
import sys
import tempfile

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests/browser'))
sys.path.insert(0, str(ROOT))
from voice import open_editor
from tools.benchmark_ui import local_editor


# Issue the second call in a microtask. No artificial latency or inference.
TRIAL = r"""async ({combined, n}) => {
  const wait = () => new Promise(requestAnimationFrame)
  const pages = document.querySelector('#pages')
  const painted = page => {
    const canvas = pages.children[page-1]?.querySelector('canvas[data-state=ready]')
    return canvas && canvas.dataset.documentId === pages.dataset.documentId &&
      preview.proofPage() === page
  }
  async function until(fn) {
    const start = performance.now()
    while (!fn()) {
      if (performance.now()-start > 30000) throw Error('Timed out waiting for a PDF page')
      await wait()
    }
  }
  mockVoice.tool('show_page', {page:1})
  await until(() => painted(1))
  const previous = pages.dataset.documentId
  const marker = 'Revision ' + n
  const line = cm.posFromIndex(cm.getValue().indexOf('Revision ')).line
  cm.replaceRange(marker, {line,ch:0}, {line,ch:cm.getLine(line).length})
  const start = performance.now()
  const id = mockVoice.tool(combined ? 'compile_and_show' : 'compile', combined ? {page:16} : {})
  if (!combined) {
    const send = mockVoice.channel.send
    mockVoice.channel.send = function(raw) {
      send.call(this,raw)
      if (JSON.parse(raw).item?.call_id === id) {
        this.send = send
        queueMicrotask(() => mockVoice.tool('show_page',{page:16}))
      }
    }
  }
  await until(() => previous !== pages.dataset.documentId && painted(16))
  await wait()
  const ms = Math.round(performance.now()-start)
  const result = JSON.parse(mockVoice.result(id))
  const content = await (await preview.doc.getPage(16)).getTextContent()
  const text = content.items.map(i => i.str).join('')
  if (result.status !== '编译成功' || result.pages !== 18 || !text.includes(marker))
    throw Error('Unexpected build or stale page')
  return ms
}"""


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as driver:
        root = Path(tmp)
        sample = root / 'papers' / 'Demo'
        sample.mkdir(parents=True)
        lines = [r'\documentclass{article}', r'\begin{document}', 'Original']
        for number in range(2, 19):
            lines.append(r'\newpage\section*{Page ' + str(number) + r'} Example $z=x^2+y^2$.')
            if number == 16:
                lines.append('Revision 0')
        lines.append(r'\end{document}')
        (sample/'main.tex').write_text('\n'.join(lines), encoding='utf8')
        with local_editor(root) as url, driver.chromium.launch() as browser:
            page, errors, *_ = open_editor(browser, url, real_pdf=True)
            page.locator('#pages canvas[data-state=ready]').first.wait_for(timeout=60000)
            page.click('#voiceOpen')
            page.click('#voiceStart')
            page.locator('#voiceMute').wait_for()
            values = {'split': [], 'combined': []}
            for pair in range(13):
                order = ('split', 'combined') if pair % 2 == 0 else ('combined', 'split')
                for i, mode in enumerate(order):
                    ms = page.evaluate(TRIAL, dict(n=pair*2+i+1, combined=mode == 'combined'))
                    if pair >= 2:
                        values[mode].append(ms)
            if errors:
                raise RuntimeError(errors)
            for mode, times in values.items():
                print(f'{mode} median {statistics.median(times)} ms', times)


if __name__ == '__main__':
    main()
