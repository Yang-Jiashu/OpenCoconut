"""Measure edited-document latency in an isolated OpenCoconut Chromium test."""
import argparse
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
TRIAL = r"""async ({n, marker, auto, target, single}) => {
  const button = document.querySelector('#compile')
  const root = document.querySelector('#pages')
  const sheet = () => root.children[target-1]
  const before = root.dataset.documentId
  const source = document.querySelector('.CodeMirror').CodeMirror
  let start
  function replace(value, from, to) {
    if (single) {
      source.setSelection(from,to)
      document.querySelector('#findText').value=source.getSelection()
      document.querySelector('#replacement').value=value
      start = performance.now()
      document.querySelector('#replaceOne').click()
    } else if (auto) {
      // Simulate applying an approved voice suggestion, including the
      // change handlers, auto-compile delay and save. No voice service.
      start = performance.now()
      source.replaceRange(value, from, to, 'voice-edit')
    } else {
      source.replaceRange(value, from, to)
      start = performance.now()
      button.click()
    }
  }
  if (marker) {
    const text = source.getValue()
    const old = 'Revision ' + (n-1)
    const at = text.indexOf(old)
    if (at < 0 || text.lastIndexOf(old) !== at) throw Error('Missing or ambiguous marker')
    replace('Revision ' + n, source.posFromIndex(at), source.posFromIndex(at+old.length))
  } else {
    const old = source.getLine(1)
    if (!old.endsWith('{' + (n - 1) + '}')) throw Error('Unexpected revision')
    replace(String(n), {line:1, ch:old.length-2}, {line:1, ch:old.length-1})
  }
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


def example(root, args):
    if not args.archive:
        sample = root / 'papers' / 'Sample'
        sample.mkdir(parents=True)
        template = ROOT/'tools/benchmark.tex'
        dest = sample/'benchmark.tex'
        if args.body_page:
            # Expand the same 20 experiments into ordinary LaTeX source.
            # Only the selected page contains the edited marker. Other
            # pages retain independent, stable content without BibTeX.
            head, loop = template.read_text(encoding='utf8').split(r'\loop')
            body, tail = loop.split(r'\repeat')
            pages = [body.replace(r'Revision \revision', 'Revision 0' if n == args.body_page else 'Experiment')
                     .replace(r'\ifnum\trial<20 \newpage', r'\newpage' if n < 20 else '')
                     for n in range(1, 21)]
            dest.write_text(head + ''.join(pages) + tail, encoding='utf8')
        else:
            shutil.copyfile(template, dest)
        return
    from backend import package, server
    # Called inside local_editor so imports and autosaves target a temporary copy.
    with args.archive.open('rb') as stream:
        main = package.import_zip(args.archive.name, stream, args.archive.stat().st_size)
    data = main.read_bytes()
    marker = args.before.encode('utf8')
    if data.count(marker) != 1 or b'Revision ' in data:
        raise ValueError('Choose a unique first-page phrase in a source without Revision markers.')
    main.write_bytes(data.replace(marker, b'Revision 0. ' + marker, 1))
    server.project(main)


def main():
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path, help='trusted ZIP or tar.gz project')
    parser.add_argument('--before', help='unique phrase in the first-page body of the main file')
    parser.add_argument('--pause-ms', type=int, help='untimed pause between edits (archive default: 1200)')
    parser.add_argument('--body-page', type=int, choices=range(1, 21), metavar='1..20',
                        help='expand the synthetic paper and edit only this visible page in the body')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--auto', action='store_true',
                      help='time a simulated voice edit through auto-compile and paint instead of clicking Compile')
    mode.add_argument('--replace-one', action='store_true',
                      help='time one Replace action through autosave, auto-compile and the new page paint')
    args = parser.parse_args()
    if bool(args.archive) != bool(args.before) or (args.pause_ms is not None and args.pause_ms < 0):
        parser.error('Use --archive with --before and a nonnegative pause.')
    if args.archive and args.body_page:
        parser.error('--body-page is for the generated paper only.')
    target = args.body_page or 1
    pause = args.pause_ms if args.pause_ms is not None else (1200 if args.archive else 0)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as driver:
        root = Path(folder).resolve()
        with local_editor(root) as url:
            example(root, args)
            browser = driver.chromium.launch()
            print('Chromium', browser.version, flush=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.goto(url)
            page.locator('.projectOpen').click()
            page.locator('#auto').set_checked(args.auto or args.replace_one)
            if args.replace_one:
                print('Auto mode. Timed from the Replace button to the updated full PDF.')
            if args.auto:
                print('Auto mode. Timed from source replacement (voice-edit), no model call.')
            sheet = page.locator(f'#pages [data-page-number="{target}"]')
            if args.body_page:
                sheet.wait_for(state='attached', timeout=60000)
                sheet.evaluate('node => node.scrollIntoView({block:"start"})')
                print(f'Expanded source. Editing page {target}.')
            layer = sheet.locator('.textLayer')
            layer.get_by_text('Revision 0', exact=False).first.wait_for(timeout=60000)
            pages = page.locator('#pages .pdf-sheet').count() if args.archive else 20
            print(f'{pages} pages. Pause before each edit (excluded): {pause} ms')
            times = []
            for n in range(1, 8):
                if pause:
                    page.wait_for_timeout(pause)
                elapsed = page.evaluate(TRIAL, dict(n=n, marker=bool(args.archive or args.body_page),
                                                    auto=args.auto, target=target, single=args.replace_one))
                # Validate the revision after timing so text indexing adds no delay.
                layer.get_by_text(f'Revision {n}', exact=False).first.wait_for(timeout=5000)
                if page.locator('#pages .pdf-sheet').count() != pages:
                    raise RuntimeError(f'Pagination changed, expected {pages} pages')
                print(f'Revision {n}: {elapsed} ms', flush=True)
                times.append(elapsed)
            print(f'Median: {statistics.median(times)} ms')
            browser.close()


if __name__ == '__main__':
    main()
