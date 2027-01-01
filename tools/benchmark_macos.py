"""Measure immediate edits in a copy of the installed Mac app using WKWebView.

Requires PyMuPDF, a local OpenCoconut checkout with installed dependencies and
an app bundle. Pass repeated --edit FILE OLD NEW PAGES EXPECT as in
benchmark_edit_display. No browser driver, downloads, validation or sleeps
between successive edits. The desktop window must remain visible. For example,

    python3 tools/benchmark_macos.py paper.zip --pages 12 --capture run1
        --edit intro.tex 'was correct' 'is correct' 1 'is correct'

Run the example on one line. The marker must be new on the first target page.
Use 1:2 to require both visible canvases. Repeated edits to the same file
switch away and back. gap_ms measures the pause before initiating that next
operation, and switch_to_paint_ms starts at the switch into the target file.
App startup, ZIP import, and final verification are outside the measurements.
"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
if not __package__:
    sys.path.insert(0, str(ROOT))
from tools.benchmark_edit_display import DISPLAY, normalized


# Only the temporary launcher loads this code. Leave the actual app executable,
# compiler, desktop service and rendering implementation unchanged.
_SETUP = r'''
import os, sys, threading, time
sys.dont_write_bytecode = True
from backend import paths
test = paths.BASE.parent
if paths.BASE != test/'OpenCoconut' or not (test/'paper.zip').is_file():
    raise ValueError('Expected a private benchmark checkout')
paths.project_dirs = lambda: (test/'papers', test/'old')
paths.state_dirs = lambda: (test/'state', test/'old-state')
from backend import server, package
archive = test / 'paper.zip'
record = test/'main-path'
if record.exists():
    paper = (test/record.read_text()).resolve(strict=True)
else:
    with archive.open('rb') as f:
        paper = package.import_zip(archive.name, f, archive.stat().st_size)
    record.write_text(str(paper.relative_to(test)))
if not paper.is_relative_to(test / 'papers'):
    raise ValueError('Expected an isolated paper')
server.project(paper)
server.assets['benchmark.js'] = test / 'benchmark.js'

class Capture(server.Handler):
    def do_POST(self):
        if not self.path.startswith('/capture/'):
            return super().do_POST()
        name = self.path[9:]
        size = int(self.headers.get('Content-Length', '0'))
        if (self.headers.get('Host') != server.host or self.headers.get('X-Session') != server.TOKEN
                or self.headers.get('Transfer-Encoding') or not 0 < size <= 128*1024*1024
                or name not in ['result.json', *[f'{i}.pdf' for i in range(65)]]):
            return self.send_error(403)
        data = self.rfile.read(size)
        if len(data) != size:
            return self.send_error(400)
        with (test / name).open('xb') as out:
            out.write(data)
        self.reply(b'ok', 'text/plain')
        if name == 'result.json':
            (test/'done').touch()

server.Handler = Capture
# Stop the isolated service when the benchmark driver closes the window.
def watch():
    parent = os.getppid()
    while parent > 1 and os.getppid() == parent and not (test/'stop').exists():
        time.sleep(.25)
    server.compiler.preamble.clear()
    (test/'stopped').touch()
    os._exit(0)

threading.Thread(target=watch, daemon=True).start()
'''


_SCRIPT = r'''
(async function runBenchmark({edits, pages, auto, pause, reopen}, measure) {
  async function post(name, body) {
    const response = await fetch('/capture/' + name, {
      method:'POST', headers:{'X-Session':sessionToken}, body
    })
    if (!response.ok) throw Error('Cannot capture ' + name)
  }
  const rows = [], outputs = []
  const early = performance.now()
  try {
    while (!document.querySelector('.projectOpen')) {
      if (performance.now() - early > 10000) throw Error('Project not found')
      await new Promise(requestAnimationFrame)
    }
    if (document.querySelectorAll('.projectOpen').length !== 1) throw Error('Expected one project')
    // Keep only references to the displayed PDFs. Defer byte copies and
    // verification until all edits have completed, including the first one.
    const original = window.api
    window.api = function(op, ...args) {
      const pending = original(op, ...args)
      if (op === 'build') pending.then(blob => outputs.push(blob), () => {})
      return pending
    }
    // When the window is covered, WebKit can suspend animation frames.
    // Reject that run rather than count time while the app is invisible.
    let previousEnd, abort
    const hidden = new Promise((_, reject) => { abort = reject })
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) abort(Error('App hidden during measurement'))
    })
    const environment = {agent:navigator.userAgent, width:innerWidth, height:innerHeight,
                         dpr:devicePixelRatio, mode:auto ? 'auto' : 'click'}
    for (const edit of [null, ...edits]) {
      if (document.hidden) throw Error('App hidden')
      if (pause && rows.length === 2) await new Promise(resolve => setTimeout(resolve, pause*1000))
      const started = performance.now()
      const row = await Promise.race([measure({edit, auto, pages, reopen}), hidden])
      const gap = previousEnd === undefined ? 0 : Math.round(started - previousEnd)
      previousEnd = performance.now()
      if (document.hidden || outputs.length !== rows.length+1 || !(outputs.at(-1) instanceof Blob))
        throw Error('Unexpected app visibility or PDF count')
      rows.push({...row, gap_ms:gap, snapshot_run:outputs.at(-1).info?.snapshotRun || 0})
      if (!edit && !auto && $('auto').checked) $('auto').click()
    }
    for (const [i, blob] of outputs.entries()) await post(i + '.pdf', blob)
    await post('result.json', JSON.stringify({environment, rows}))
  } catch (error) {
    // Distinguish an occluded window from a failed compiler or paint.
    const state = {hidden:document.hidden, pages:preview.numPages, proof:!!preview.proof,
                   outputs:outputs.length, busy:!!busy, dirty, compiled, revision,
                   canvas:[...$('pages').querySelectorAll('canvas')].map(c => c.dataset.state)}
    await post('result.json', JSON.stringify({error:String(error), rows, state}))
  }
})'''


def stage(folder, args):
    bundle = folder / 'OpenCoconut.app'
    shutil.copytree(args.app, bundle, symlinks=True)
    source = args.source.resolve()
    target = folder / 'OpenCoconut'
    target.mkdir()
    (target/'.git').mkdir()  # No release checks or payload switching.
    for name in ('frontend', 'backend', 'desktop', 'third_party', 'templates', 'skills', 'vendor'):
        if name == 'vendor' and not args.copy_vendor:
            # A new path for every executable and extension module can incur
            # OS first-launch checks on every run. Measure an installed runtime.
            (target/name).symlink_to(source/name, target_is_directory=True)
            continue
        subprocess.run(['/bin/cp', '-Rc', source/name, target/name], check=True)
    for name in ('VERSION', 'launcher.py', 'run.py'):
        shutil.copy2(source/name, target/name)
    shutil.copyfile(args.archive, folder/'paper.zip')
    launcher = target / 'run.py'
    launcher.write_text(_SETUP + launcher.read_text())
    page = target / 'frontend/index.html'
    if page.resolve() != page:
        raise ValueError('Expected a private frontend copy')
    page.write_text(page.read_text().replace('</body>', '<script src="benchmark.js"></script></body>'))
    config = dict(edits=args.edit, auto=not args.click, pages=args.pages, pause=args.pause_after_first)
    (folder/'benchmark.js').write_text(_SCRIPT + '(' + json.dumps(config) + ', ' + DISPLAY + ')')
    return bundle / 'Contents/MacOS/OpenCoconut'


def launch(folder, binary, timeout):
    deadline = time.monotonic() + timeout
    child = subprocess.Popen([binary], cwd=folder, stdin=subprocess.DEVNULL, start_new_session=True)
    try:
        while not (folder/'done').exists():
            if child.poll() is not None:
                raise RuntimeError('Benchmark app exited before finishing')
            if time.monotonic() > deadline:
                raise TimeoutError('Mac app did not finish')
            time.sleep(.1)
        return json.loads((folder/'result.json').read_text())
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        (folder/'stop').touch()
        for _ in range(50):
            if (folder/'stopped').exists():
                break
            time.sleep(.05)


def verify(folder, args, result, *, resumed_at=None):
    import pymupdf
    if 'error' in result:
        raise RuntimeError(result)
    if resumed_at is None:
        print(json.dumps(dict(result['environment'], copy_vendor=args.copy_vendor)), flush=True)
    previous = {}
    targets = {1, *(n for edit in args.edit for n in edit['targets'])}
    if len(result['rows']) != len(args.edit) + 1:
        raise ValueError('Incomplete run')
    for i, row in enumerate(result['rows']):
        if row['painted'] != (args.edit[i-1]['targets'] if i else [1]):
            raise ValueError(f'Unexpected canvas selection at edit {i}')
        pdf_path = folder / f'{i}.pdf'
        with pymupdf.open(pdf_path) as pdf:
            if len(pdf) != args.pages:
                raise ValueError('Unexpected page count')
            current = {n: normalized(pdf[n-1].get_text()) for n in targets}
            kind, count = pdf.xref_get_key(-1, 'OCCount')
            row['delta_depth'] = row['appended_bytes'] = 0
            if kind == 'int':
                depth = int(count)
                offset = int(pdf.xref_get_key(-1, 'OCStart')[1])
                with pdf_path.open('rb') as f:
                    f.seek(offset)
                    if not 0 < depth <= 12 or f.readline(64) != b'%OpenCoconut-delta-v1\n':
                        raise ValueError('Invalid incremental PDF marker')
                row['delta_depth'] = depth
                row['appended_bytes'] = pdf_path.stat().st_size - offset
        if any(not current[n] or previous.get(n) == current[n] for n in row['painted']):
            raise ValueError(f'Missing or unchanged text at edit {i}')
        if i:
            expected, first = normalized(args.edit[i-1]['expect']), row['painted'][0]
            if expected in previous[first] or expected not in current[first]:
                raise ValueError(f'Expected a new text marker at edit {i}')
        previous = current
        number = (resumed_at or 0) + i
        if resumed_at is not None:
            row['reopened'] = True
        print(json.dumps(dict(edit=number, pages=args.pages, verified=True, **row)), flush=True)
        if args.capture and (i or resumed_at is None):
            filename = f'{number:03d}-manual.pdf' if i else 'initial.pdf'
            shutil.copyfile(pdf_path, args.capture / filename)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--app', type=Path, default=ROOT.parent/'OpenCoconut.app',
                        help='App bundle to copy and launch. Defaults to the bundle beside the checkout.')
    parser.add_argument('--copy-vendor', action='store_true',
                        help='Also clone dependencies for each run to measure a fresh binary installation.')
    parser.add_argument('--source', type=Path, default=ROOT,
                        help='Checkout to copy, including vendor dependencies.')
    parser.add_argument('--pages', required=True, type=int)
    parser.add_argument('--edit', action='append', nargs=5, required=True,
                        metavar=('FILE', 'OLD', 'NEW', 'PAGES', 'EXPECT'))
    parser.add_argument('--click', action='store_true', help='Compile immediately instead of auto-compile.')
    parser.add_argument('--capture', type=Path, metavar='NEW_DIR')
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--pause-after-first', type=int, default=0,
                        help='Separate test for pauses before the second switch (seconds).')
    restart = parser.add_mutually_exclusive_group()
    restart.add_argument('--reopen', action='store_true',
                        help='Also relaunch the app and verify on-disk checkpoint recovery.')
    restart.add_argument('--reopen-after', type=int, metavar='N',
                         help='Relaunch after N edits, then immediately execute the remaining edits.')
    args = parser.parse_args()
    if args.reopen_after is not None and not 0 <= args.reopen_after < len(args.edit):
        parser.error('Choose a restart point between 0 and the penultimate edit.')
    if not 0 <= args.pause_after_first <= 1800 or (args.pause_after_first and len(args.edit) < 2):
        parser.error('Pause must be 0–1800 seconds and requires two edits.')
    if sys.platform != 'darwin' or not (args.app/'Contents/MacOS/OpenCoconut').is_file():
        parser.error('A local OpenCoconut app on macOS is required.')
    if len(args.edit) > 64:
        parser.error('Supply at most 64 edits.')
    for i, (name, old, new, pages, expect) in enumerate(args.edit):
        try:
            targets = [int(n) for n in pages.split(':')]
        except ValueError:
            parser.error('Use page numbers, e.g. 8 or 1:2.')
        if (not old or old == new or not normalized(expect) or not 1 <= targets[0] <= targets[-1] <= args.pages
                or len(targets) > 2 or targets[-1] - targets[0] != len(targets)-1):
            parser.error('Supply a unique edit, a new visible marker, and one or two adjacent pages.')
        args.edit[i] = dict(file=name, old=old, next=new, targets=targets, expect=expect)
    remaining = []
    if args.reopen_after is not None:
        args.edit, remaining = args.edit[:args.reopen_after], args.edit[args.reopen_after:]
        if args.pause_after_first and len(args.edit) < 2:
            parser.error('The pause must come before the restart.')
    if args.capture:
        args.capture.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp).resolve()
        binary = stage(folder, args)
        verify(folder, args, launch(folder, binary, args.timeout + args.pause_after_first))
        if args.reopen or remaining:
            if not (folder/'stopped').exists():
                raise RuntimeError('Previous service did not shut down')
            expected = (folder / f'{len(args.edit)}.pdf').read_bytes()
            count = len(args.edit)
            for name in ('stop', 'stopped', 'done', 'result.json', *(f'{i}.pdf' for i in range(count + 1))):
                (folder/name).unlink()
            args.edit = remaining
            config = dict(edits=remaining, auto=not args.click, pages=args.pages, reopen=True)
            (folder/'benchmark.js').write_text(_SCRIPT + '(' + json.dumps(config) + ', ' + DISPLAY + ')')
            result = launch(folder, binary, args.timeout)
            if 'error' in result:
                raise RuntimeError(result)
            if (folder/'0.pdf').read_bytes() != expected:
                raise ValueError('Restart did not recover the last complete PDF')
            verify(folder, args, result, resumed_at=count)


if __name__ == '__main__':
    main()
