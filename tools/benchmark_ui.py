"""Measure edited-document latency in an isolated OpenCoconut Chromium test."""
import shutil
import statistics
import sys
import tempfile
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import paths


@contextmanager
def local_editor(root):
    """Use the real editor, but never discover or write to the user's projects."""
    from backend import server
    class Handler(server.Handler):
        def log_message(self, *args):
            pass

    with patch.object(paths, 'project_dirs', return_value=(root/'papers', root/'old')), \
            patch.object(paths, 'state_dirs', return_value=(root/'state', root/'old-state')), \
            patch.object(server, 'STATE', root/'state'), \
            ThreadingHTTPServer(('127.0.0.1', 0), Handler) as httpd:
        server.host = '127.0.0.1:' + str(httpd.server_port)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            yield 'http://' + server.host
        finally:
            httpd.shutdown()
            thread.join()


# Require an entirely new full PDF and a painted frame. Neither the old PDF,
# the temporary preview nor the server response alone can stop the clock.
TRIAL = r"""async n => {
  const button = document.querySelector('#compile')
  const root = document.querySelector('#pages')
  const sheet = () => root.querySelector('[data-page-number="1"]')
  const before = root.dataset.documentId
  const source = document.querySelector('.CodeMirror').CodeMirror
  const old = source.getLine(1)
  if (!old.endsWith('{' + (n - 1) + '}')) throw Error('Unexpected revision')
  source.replaceRange(String(n), {line:1, ch:old.length-2}, {line:1, ch:old.length-1})
  const start = performance.now()
  button.click()
  for (;;) {
    await new Promise(requestAnimationFrame)
    if (performance.now() - start > 60000) throw Error('Timed out waiting for the new PDF')
    const page = sheet()
    const canvas = page?.querySelector('canvas[data-state="ready"]')
    if (before === root.dataset.documentId || !canvas ||
        canvas.dataset.documentId !== root.dataset.documentId ||
        !canvas.getBoundingClientRect().width) continue
    await new Promise(requestAnimationFrame)
    return Math.round(performance.now() - start)
  }
}"""


def main():
    from playwright.sync_api import sync_playwright
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        shutil.copyfile(ROOT/'tools/benchmark.tex', sample/'benchmark.tex')
        with local_editor(root) as url:
            browser = driver.chromium.launch()
            print('Chromium', browser.version, flush=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.goto(url)
            page.locator('.projectOpen').click()
            page.locator('#auto').uncheck()
            first = page.locator('#pages [data-page-number="1"] .textLayer')
            first.get_by_text('Revision 0', exact=False).first.wait_for(timeout=60000)
            times = []
            for n in range(1, 8):
                elapsed = page.evaluate(TRIAL, n)
                # Validate the revision after timing so text indexing adds no delay.
                first.get_by_text(f'Revision {n}', exact=False).first.wait_for(timeout=5000)
                if page.locator('#pages .pdf-sheet').count() != 20:
                    raise RuntimeError('Expected 20 pages')
                print(f'Revision {n}: {elapsed} ms', flush=True)
                times.append(elapsed)
            print(f'Median: {statistics.median(times)} ms')
            browser.close()


if __name__ == '__main__':
    main()
