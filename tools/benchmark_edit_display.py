"""Time immediate edits in Chromium against a disposable archive copy.

Requirements: playwright with Chromium, and pymupdf. An edit is FILE OLD NEW
PAGES EXPECT. PAGES contains a page number or adjacent pair such as 1:2. EXPECT
is a newly visible substring of the first target page (ignoring whitespace).
Changes accumulate in the supplied order. Times exclude archive import, browser
startup, post-paint text checks and downloading the comparison copies.
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.benchmark_ui import local_editor
from backend import compiler, package, server


# All trigger points and frame times share one Chromium monotonic clock. Start
# from the actual file selector event and replace in the first microtask after
# the editor unlocks. No browser round trip or timed pause after loading a file.
DISPLAY = r"""async ({edit, auto, pages, reopen = false}) => {
  const root = $('pages'), select = $('files'), download = $('download')
  const before = root.dataset.documentId, previous = download.href, token = preview.sync
  const targets = edit ? edit.targets : [1]
  const now = () => performance.now()
  const frame = () => new Promise(requestAnimationFrame)
  function switchFile(name) {
    if (name === file || select.disabled) throw Error('Expected a real source switch')
    select.value = name
    if (select.value !== name) throw Error('Unknown source file')
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => { watch.disconnect(); reject(Error('File switch timed out')) }, 30000)
      const watch = new MutationObserver(() => {
        if (select.disabled || cm.getOption('readOnly')) return
        clearTimeout(timer)
        watch.disconnect()
        if (file !== name) reject(Error('File switch failed'))
        else resolve()
      })
      watch.observe(select, {attributes:true, attributeFilter:['disabled']})
      select.dispatchEvent(new Event('change', {bubbles:true}))
    })
  }
  if (edit) {
    if ($('auto').checked !== auto) throw Error('Unexpected automatic compile setting')
    if (file === edit.file) {
      const other = project.main !== file ? project.main : project.files.find(n => n !== file && /\.tex$/i.test(n))
      if (!other) throw Error('A second editable TeX file is required for a source switch')
      await switchFile(other)
    }
    // Position the viewport BEFORE opening the edited file. The join between
    // pages is in view for a split paragraph, so both canvases must paint.
    const a = root.children[targets[0]-1], b = root.children[targets.at(-1)-1]
    root.scrollTop = (a.offsetTop + b.offsetTop + b.offsetHeight - root.clientHeight) / 2
  }
  const original = window.api, builds = []
  window.api = function(op, ...args) {
    const t = now(), pending = original(op, ...args)
    if (op === 'build') pending.then(blob => {
      builds.push({start:t, end:now(), fresh:!!blob && !blob.info?.reused && !blob.info?.replay,
                   restored:blob?.info?.replay === 'checkpoint' && blob?.info?.reused,
                   incremental:blob?.info?.incremental || 0})
    }, () => {})
    return pending
  }
  const start = now()
  let changed, clicked
  try {
    if (!edit) document.querySelector('.projectOpen').click()
    else {
      await switchFile(edit.file)
      const source = cm.getValue(), pos = source.indexOf(edit.old)
      if (pos < 0 || pos !== source.lastIndexOf(edit.old)) throw Error('Expected one match')
      const from = cm.posFromIndex(pos), to = cm.posFromIndex(pos + edit.old.length)
      changed = now()
      cm.replaceRange(edit.next, from, to)
      if (!auto) {
        clicked = now()
        $('compile').click()
      }
    }
    function ready() {
      if (busy || dirty || pending || !preview.doc || preview.proof || compiled !== revision ||
          !root.dataset.documentId || before === root.dataset.documentId ||
          preview.numPages !== pages || download.hidden || download.href === previous) return false
      const pane = root.getBoundingClientRect()
      return targets.every(n => {
        const sheet = root.children[n-1]
        const canvas = sheet?.querySelector('canvas[data-state="ready"]')
        if (!canvas || !canvas.width || !canvas.height || sheet.dataset.state !== 'ready' ||
            canvas.dataset.documentId !== root.dataset.documentId) return false
        const box = canvas.getBoundingClientRect()
        return box.width > 0 && box.top < pane.bottom && box.bottom > pane.top
      })
    }
    for (;;) {
      await frame()
      if (now() - start > 90000) throw Error('Full paint timed out')
      if (!busy && !$('errors').hidden) throw Error('Build failed')
      if (!ready()) continue
      await frame()
      if (!ready()) continue
      const end = now()
      if (builds.length !== 1 || !(reopen && !edit ? builds[0].restored : builds[0].fresh) || !preview.sync || token === preview.sync)
        throw Error('Expected one fresh build')
      const b = builds[0], round = Math.round
      const timing = edit ? {
        switch_to_paint_ms:round(end-start), switch_to_edit_ms:round(changed-start),
        edit_to_paint_ms:round(end-changed), click_to_paint_ms:auto ? null : round(end-clicked)
      } : {open_to_paint_ms:round(end-start)}
      return {...timing, request_ms:round(b.end-b.start), response_to_paint_ms:round(end-b.end),
              incremental_page:b.incremental, painted:targets}
    }
  } finally {
    window.api = original
  }
}"""


def normalized(text):
    return ''.join(text.split())


def measure(page, args, folder):
    import pymupdf
    page.locator('.projectOpen').first.wait_for()
    previous = {}
    targets = {1, *(n for edit in args.edit for n in edit['targets'])}
    for i, edit in enumerate([None, *args.edit]):
        result = page.evaluate(DISPLAY, dict(edit=edit, auto=args.auto, pages=args.pages))
        visible = page.evaluate("""async numbers => {
          const out = []
          for (const n of numbers) {
            const pg = await preview.doc.getPage(n)
            out.push((await pg.getTextContent()).items.map(t=>t.str).join(''))
          }
          return out
        }""", result['painted'])
        dest = folder / (f'{i:03d}-manual.pdf' if i else 'initial.pdf')
        with page.expect_download() as event:
            page.locator('#download').click()
        event.value.save_as(dest)
        with pymupdf.open(dest) as pdf:
            if len(pdf) != args.pages:
                raise ValueError('Unexpected download page count')
            current = {n: normalized(pdf[n-1].get_text()) for n in targets}
        for n, text in zip(result['painted'], visible):
            if not normalized(text) or not current[n] or previous.get(n) == current[n]:
                raise ValueError(f'Missing or unchanged page text on page {n}')
        if edit:
            expected, first = normalized(edit['expect']), result['painted'][0]
            if (expected not in normalized(visible[0]) or expected not in current[first]
                    or expected in previous[first]):
                raise ValueError(f'Expected a new text marker on page {first}')
        previous = current
        print(json.dumps(dict(edit=i, pages=args.pages, verified=True, **result)), flush=True)
        if not i and not args.auto:
            page.locator('#auto').uncheck()


def main():
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--pages', type=int, required=True)
    parser.add_argument('--edit', action='append', nargs=5, required=True,
                        metavar=('FILE', 'OLD', 'NEW', 'PAGES', 'EXPECT'))
    parser.add_argument('--auto', action='store_true', help='Use default auto-compile instead of an immediate click.')
    parser.add_argument('--chromium', type=Path)
    parser.add_argument('--capture', type=Path, metavar='NEW_DIR', help='Keep downloaded PDFs after timing.')
    args = parser.parse_args()
    for i, (name, old, new, pages, expect) in enumerate(args.edit):
        try:
            targets = [int(n) for n in pages.split(':')]
        except ValueError:
            parser.error('Use page numbers, e.g. 8 or 1:2.')
        if (not old or old == new or not normalized(expect) or not 1 <= targets[0] <= targets[-1] <= args.pages
                or len(targets) > 2 or targets[-1] - targets[0] != len(targets)-1):
            parser.error('Supply a unique edit, a new visible marker, and one or two adjacent pages.')
        args.edit[i] = dict(file=name, old=old, next=new, targets=targets, expect=expect)
    if args.capture:
        args.capture.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        root = Path(folder).resolve()
        with local_editor(root) as url:
            with args.archive.open('rb') as stream:
                main_file = package.import_zip(args.archive.name, stream, args.archive.stat().st_size)
            server.project(main_file)
            browser = pw.chromium.launch(executable_path=args.chromium,
                                         args=['--mute-audio', '--disable-background-networking'])
            try:
                page = browser.new_page(viewport={'width': 1440, 'height': 960})
                page.set_default_timeout(90000)
                page.route('**/*', lambda r: r.continue_() if r.request.url.startswith(url + '/') else r.abort())
                page.goto(url)
                print(json.dumps(dict(chromium=browser.version, mode='auto' if args.auto else 'click')), flush=True)
                measure(page, args, args.capture or root)
            finally:
                browser.close()
                compiler.preamble.clear()


if __name__ == '__main__':
    main()
