"""Bounded XeTeX checkpoints for local text and math edits.

The running process retains all of XeTeX's state before the input gate. A
successful pass must ship the changed pages and either reach a matching
native page-builder boundary or ship an unchanged successor. PDF navigation,
source positions and auxiliary writes are independent checks. Never publish the truncated output of this process.
"""
import os
from pathlib import Path
import re
import secrets
import struct
from typing import NamedTuple
import zlib

from . import synctex, tex_kernel

# Loaded lazily: the app can run entirely without the optional PDF library.
_LIMIT = 512 * 1024
_MAX_PAGE = 24
_CLOCK = re.compile(br'\\(?:time|today|year|month|day|currenttime|pdfcreationdate)(?![A-Za-z@])')
_INPUT = re.compile(br'(?m)^[ \t]*\\input\{([\w./-]+)\}[ \t]*(?:%[^\n]*)?\r?$')
_ABSTRACT = re.compile(br'(?m)^\\abstract\{([^{}\\%$&#_^~]{1,8192})\}[ \t]*\r?$')
_TITLE = re.compile(br'(?m)^\\maketitle[ \t]*\r?$')
# A plain argument setter, never an environment, counter or command that writes.
_SETTER = re.compile(br'(?m)^\\renewcommand\{\\abstract\}\[1\]\{\\def\\([a-zA-Z]+)'
                     br'\{\{(?:\\color\{[a-zA-Z]+\} )?#1\}\}\}[ \t]*\r?$')
_SAFE_COMMANDS = {b'item', b'textbf', b'textit', b'emph', b'times', b'cdot', b'frac',
                  b'star', b'alpha', b'beta', b'gamma', b'delta', b'log', b'sqrt', b'%'}
_PAGES = re.compile(br'\n\{(\d{1,5})\n')
_PLAIN = re.compile(r"[^\W_]+(?:[\w .,;:!?()+/='\-，。？！、]*[^\W_])?[ .,;:!?，。？！、]*")
# Unlike a proof this runs on the real class, package set, floats and auxiliaries.
_STOP = (br'\def\ocBoundaryEnd{\ifinner\aftergroup\ocBoundaryEnd'
         br'\else\csname @@end\endcsname\fi}'
         br'\AddToHook{shipout/after}{\ifnum\ReadonlyShipoutCounter=%d'
         br'\relax\aftergroup\ocBoundaryEnd\fi}')


class Plan(NamedTuple):
    page: int
    total: int
    raw: bytes
    body: bytes
    through: int = 0  # Last affected anchor. Nonzero only for a native cut.
    prepared: object = None
    chunks: tuple = ()
    offsets: tuple = ()


class Result(NamedTuple):
    pdf: Path
    index: synctex.Index
    rules: frozenset
    seed: dict
    page: int


def _unpack(index):
    d = zlib.decompressobj(31)
    raw = d.decompress(index.packed, synctex._EXPANDED + 1)
    if (d.eof and not d.unused_data and len(raw) <= synctex._EXPANDED
            and synctex._HEADER in raw and b'\nPostamble:\n' in raw):
        return raw
    raise ValueError('Unsupported SyncTeX data')


def supported(index):
    if not index or os.getenv('OPENCOCONUT_PAGE_ENGINE') == '0':
        return False
    try:
        return len(_pages(_unpack(index))) >= 12
    except (ValueError, zlib.error):
        return False


def _chapter_gate(main, source, focus, stamp, overlay):
    """Follow unique literal inputs up to the root. Leave nested files seekable."""
    parents = {}
    budget = 8 * 1024 * 1024
    for name, key in stamp.items():
        if key[0] == 'dir' or not name.endswith('.tex'):
            continue
        rel = Path(name).relative_to(main.parent)
        data = overlay.get(rel)
        if data is None:
            if key[2] > budget:
                return
            with Path(name).open('rb') as stream:
                data = stream.read(budget + 1)
        budget -= len(data)
        if budget < 0:
            return
        for match in _INPUT.finditer(data):
            name = Path(match[1].decode('ascii'))
            if not name.suffix:
                name = name.with_suffix('.tex')
            parents[name] = None if name in parents else (rel, match.start())
    for _ in range(8):
        parent = parents.get(focus)
        if not parent:
            return
        focus, pos = parent
        if focus == Path(main.name):
            if pos < _LIMIT and br'\begin{document}' in source[:pos]:
                return source[:pos]
            return


def _abstract_gate(main, source, stamp, overlay):
    # A second assignment just before maketitle lets the unchanged package
    # preamble run while the user edits a plain abstract stored before it.
    title = _TITLE.search(source)
    abstract = _ABSTRACT.search(source)
    cls = re.search(br'\\documentclass(?:\[[^]\n]*\])?\{([\w-]+)\}', source)
    if not (title and abstract and cls and abstract.end() < title.start() < _LIMIT
            and source.count(br'\abstract') == source.count(br'\maketitle') == 1
            and br'\begin{document}' in source[abstract.end():title.start()]
            and not re.search(br'\n\s*\n', abstract[1])):
        return
    name = Path(cls[1].decode('ascii') + '.cls')
    path = main.parent / name
    if str(path) not in stamp or path.stat().st_size > _LIMIT:
        return
    template = overlay.get(name)
    if template is None:
        template = path.read_bytes()
    setter = _SETTER.search(template)
    if not setter:
        return
    stored = b'\\' + setter[1]
    if (stored in source or template.count(stored) != 2 or stored + br'\par' not in template
            or template.replace(stored, b'').count(br'\abstract') != 1):
        return
    return source[:title.start()]


def arm(worker, source, body, overlay):
    """Move the gate only when the original complete PDF has an input graph."""
    info = worker.info
    if (not getattr(info, 'rules', None) or not supported(info.sync)
            or worker.focus.as_posix() not in info.rules or br'\ocBoundaryEnd' in source):
        return
    try:
        from . import page_pdf
        if not page_pdf.available():
            return
        if worker.remainder is None:
            gate = _abstract_gate(worker.main, source, info.stamp, overlay)
            if gate:
                worker.prefix = gate
                worker.deferred_abstract = True
        else:
            gate = _chapter_gate(worker.main, source, worker.focus, info.stamp, overlay)
            if gate:
                worker.prefix = gate
                worker.remainder = source[len(gate):]
        worker.original = body
        if info.sync.boundaries:
            raw = _unpack(info.sync)
            worker.layout = (raw, _pages(raw))
    except (OSError, ValueError, ImportError, zlib.error):
        return


def _block(data):
    # A byte-aligned, independent deflate block can be reused after edits
    # to earlier pages. Do not concatenate separate gzip members: mapping()
    # rejects trailing data. The whole stream gets a fresh CRC at commit.
    encoder = zlib.compressobj(1, wbits=-15)
    return encoder.compress(data) + encoder.flush(zlib.Z_FULL_FLUSH)


def prepare_blocks(worker):
    raw, pages = worker.layout
    starts = [0] + [a for a, _ in pages] + [len(raw)]
    worker.chunks = tuple(_block(raw[a:b]) for a, b in zip(starts, starts[1:]))


def _changes(old, new):
    # Up to five adjacent plain lines, or one line of an existing formula.
    # Never shift line numbers, delimiters, labels, inputs or counters.
    lines = old.split(b'\n')
    updated = new.split(b'\n')
    if len(lines) != len(updated):
        return
    changed = [i for i, (a, b) in enumerate(zip(lines, updated)) if a != b]
    if (not changed or len(changed) > 5 or changed[-1]-changed[0]+1 != len(changed)
            or any(max(len(lines[n]), len(updated[n])) > 4096 for n in changed)):
        return
    if len(changed) > 1:
        if all(_PLAIN.fullmatch(line.decode().strip()) and b'_' not in line
               for n in changed for line in (lines[n], updated[n])):
            return changed
        return
    n = changed[0]
    a, b = lines[n], updated[n]
    if (max(len(a), len(b)) > 4096 or not a.strip() or not b.strip()
            or b'^^' in a + b or any(c in a + b for c in (b'%', b'#', b'&', b'~'))):
        return
    tokens = br'\\(?:[a-zA-Z@]+|.)|[{}$^_]'
    commands = re.findall(tokens, a)
    if (commands != re.findall(tokens, b)
            or any(c.startswith(b'\\') and c[1:] not in _SAFE_COMMANDS for c in commands)):
        return
    # Restrict the differing span, not just the list of control sequences:
    # moving an existing delimiter can also change TeX semantics.
    i, j = 0, 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    while j < min(len(a), len(b)) - i and a[-1-j] == b[-1-j]:
        j += 1
    delta = a[i:len(a)-j] + b[i:len(b)-j]
    if b'_' in delta or not re.fullmatch(r"[\w .,;:!?()+/='\-，。？！、]*", delta.decode('utf-8', 'ignore')):
        return
    return changed


def trial_source(effective, old, text):
    """Patch only literal, untouched lines of a validated isolated overlay."""
    changes = _changes(old, text)
    if not changes:
        return
    staged, before, after = (s.split(b'\n') for s in (effective, old, text))
    if len(staged) != len(before) or any(staged[i] != before[i] for i in changes):
        return
    for i in changes:
        if any(k in (before[i] + after[i]).lower() for k in
               (b'dvipdfmx', b'compression', b'compresslevel', b'filemoddate', b'filesize', b'filedump')):
            return
        staged[i] = after[i]
    return b'\n'.join(staged)


def _anchor(lines, n):
    if (0 < n < len(lines)-1 and lines[n-1].strip() == br'\begin{align*}'
            and lines[n+1].strip() == br'\end{align*}'):
        return n + 2  # amsmath records the line collecting the completed body.
    return n + 1


def _pages(raw):
    starts = list(_PAGES.finditer(raw))
    if not starts or len(starts) > 4096:
        raise ValueError('Unsupported page count')
    pages = []
    for number, match in enumerate(starts, 1):
        end = raw.find(b'\n}' + match[1] + b'\n', match.end())
        if int(match[1]) != number or end < 0:
            raise ValueError('Inconsistent SyncTeX pages')
        pages.append((match.end(), end))
    return pages


def _locate(index, raw, pages, focus, line, *, span=False):
    paths = {focus.as_posix().encode(), (index.cwd / focus).as_posix().encode()}
    hits = [tag for tag, name in re.findall(br'\nInput:(\d+):([^\n]*)', raw) if name in paths]
    if len(hits) != 1:
        return
    # A source line split across pages cannot use a single-page checkpoint.
    expr = re.compile(br'\n[gkx(]' + hits[0] + b',%d:' % line)
    numbers = [i for i, (a, b) in enumerate(pages, 1) if expr.search(raw, a-1, b)]
    if span and numbers and numbers[-1] - numbers[0] + 1 == len(numbers):
        return numbers
    return numbers[0] if len(numbers) == 1 else None


# Conservative lexical filter for content that can be captured for later
# output. A saved box, float, footnote or user macro argument can live outside
# both the current page and XeTeX's contribution list.
_CONTEXT = re.compile(br'\\(begin|end)\{([A-Za-z*]+)\}|\\.|%[^\n]*|[{}]')
_FLOW = {b'document', b'abstract', b'itemize', b'enumerate', b'description',
         b'align', b'align*', b'equation', b'equation*', b'displaymath'}


def _flow_context(data, line):
    position = 0
    for _ in range(line):
        position = data.index(b'\n', position) + 1
    depth, stack = 0, []
    for m in _CONTEXT.finditer(data, 0, position):
        if m[1] == b'begin':
            stack.append(m[2])
        elif m[1] == b'end':
            if not stack or stack.pop() != m[2]:
                return False
        elif m[0] == b'{':
            depth += 1
        elif m[0] == b'}':
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and all(env in _FLOW for env in stack)


def plan(worker, data):
    old = getattr(worker, 'original', None)
    if not old:
        return
    changes = _changes(old, data)
    if not changes:
        return
    index = worker.info.sync
    if getattr(worker, 'layout', None):
        raw, pages = worker.layout
    else:
        raw = _unpack(index)
        pages = _pages(raw)
    if len(pages) < 12:
        return
    if worker.remainder is None and not data.startswith(worker.prefix):
        old_arg, new_arg = _ABSTRACT.search(old), _ABSTRACT.search(data)
        if (not getattr(worker, 'deferred_abstract', False)
                or not old_arg or not new_arg or not old[len(worker.prefix):].startswith(br'\maketitle')
                or old[:old_arg.start()] != data[:new_arg.start()]
                or old[old_arg.end():] != data[new_arg.end():]
                or re.search(br'\n\s*\n', new_arg[1])):
            return
        arg = b' '.join(new_arg[1].split())
        body = br'\abstract{' + arg + b'}' + old[len(worker.prefix):]
        lines = [worker.prefix.count(b'\n') + 1]
    else:
        body = data[len(worker.prefix):] if worker.remainder is None else worker.remainder
        if not _flow_context(old, changes[0]):
            return
        previous = old.split(b'\n')
        lines = [_anchor(previous, n) for n in changes]
    if getattr(worker, 'kernel', False) and len(index.boundaries) == len(pages)*8:
        locations = [_locate(index, raw, pages, worker.focus, n, span=True) for n in lines]
        if not all(locations):
            return
        hits = {i for group in locations for i in group}
        first, last = min(hits), max(hits)
        if last-first+1 != len(hits) or last >= len(pages):
            return
        tex_kernel.request(worker.out, first, last, index.boundaries)
        return Plan(first, len(pages), raw, body, last, worker.prepared_pdf, worker.chunks, tuple(pages))
    found = {_locate(index, raw, pages, worker.focus, line) for line in lines}
    if len(found) != 1:
        return
    page = found.pop()
    if not page or page > min(_MAX_PAGE, len(pages)-2):
        return
    return Plan(page, len(pages), raw, _STOP % (page + 1) + body)


def _merge_map(base, cut, plan, last=None):
    """Replace a contiguous span of source records, retaining later inputs."""
    raw, partial = plan.raw, _unpack(cut)
    old, new = plan.offsets or _pages(raw), _pages(partial)
    last = last or plan.page
    if not (1 <= plan.page <= last < len(old) == plan.total
            and len(new) == last + (not plan.through)):
        return
    # Match actual input tags, including paths and repeated loads. Refuse an
    # unexpected namespace rather than pointing into a different source file.
    def inputs(data, cwd, through):
        prefix = data[:through]
        entries = []
        for tag, name in re.findall(br'\nInput:(\d+):([^\n]*)', prefix):
            name = name.removeprefix(cwd.as_posix().encode() + b'/')
            # A new project can have a blank entry for the initially
            # absent .aux. Never normalize a tag with any page records.
            if name.endswith(b'.aux') and not re.search(br'\n.[ ]*' + tag + br',\d+:', prefix):
                name = b''
            entries.append((tag, name))
        return entries
    if inputs(raw, base.cwd, old[len(new)-1][1]) != inputs(partial, cut.cwd, new[-1][1]):
        return
    for i, (a, b) in enumerate(new):
        u, v = old[i]
        if not plan.page - 1 <= i < last and raw[u:v].rsplit(b'\n!', 1)[0] != partial[a:b].rsplit(b'\n!', 1)[0]:
            return
    u, v = old[plan.page-1][0], old[last-1][1]
    # Keep original Input records between pages: a cut's absolute paths
    # belong to a different, disposable directory.
    pieces = []
    for i in range(plan.page-1, last):
        if pieces:
            pieces.append(raw[old[i-1][1]:old[i][0]])
        pieces.append(partial[new[i][0]:new[i][1]])
    # This packed payload is internal to synctex.mapping, which reads only
    # source records sequentially, never SyncTeX's optional seek offsets.
    if plan.chunks:
        if len(plan.chunks) != len(old) + 1:
            return
        end = old[last][0]
        revised = b''.join(pieces) + raw[v:end]
        crc = zlib.crc32(raw[:u])
        crc = zlib.crc32(revised, crc)
        crc = zlib.crc32(raw[end:], crc)
        trailer = struct.pack('<II', crc, u + len(revised) + len(raw) - end)
        packed = (b'\x1f\x8b\x08\0\0\0\0\0\x04\xff' + b''.join(plan.chunks[:plan.page])
                  + _block(revised) + b''.join(plan.chunks[last+1:]) + b'\x03\0' + trailer)
    else:
        encoder = zlib.compressobj(1, wbits=31)
        packed = encoder.compress(raw[:u] + b''.join(pieces) + raw[v:]) + encoder.flush()
    if len(packed) <= synctex._PACKED:
        records = cut.boundaries + base.boundaries[last*8:] if plan.through else b''
        return synctex.Index(secrets.token_hex(16), base.cwd, packed, records)


def complete(main, base, original, seed, candidate, planned, job):
    """Return a complete, newly assembled output or force a normal full pass."""
    from . import page_pdf
    from . import build_graph
    cwd, out, deps = candidate
    rules = build_graph.inputs(main, out, deps)
    if not rules or not rules.issubset(base.rules | {k.as_posix() for k in seed}):
        return
    aux = Path(main.with_suffix('.aux').name)
    if not seed.get(aux) or not (out / aux).is_file():
        return
    for path in out.rglob('*'):
        if path.is_dir():
            continue
        name = path.relative_to(out)
        if name in (Path(main.stem + '.pdf'), Path(main.stem + '.synctex.gz')):
            continue
        if path.is_symlink() or name not in seed or path.stat().st_size > len(seed[name]):
            return
        written = path.read_bytes()
        if not written or not seed[name].startswith(written):
            return
    cut = synctex.capture(out / (main.stem + '.synctex.gz'), cwd)
    last = planned.page
    if cut and planned.through:
        actual = tex_kernel.trace(out)
        last = tex_kernel.convergence(base.sync.boundaries, actual, planned.page, planned.through)
        if not last:
            return
        cut = cut._replace(boundaries=actual)
    index = cut and _merge_map(base.sync, cut, planned, last)
    if not index:
        return
    job.check()
    result = out.parent / 'incremental.pdf'
    if page_pdf.merge(original, out / (main.stem + '.pdf'), result, planned.page, planned.total,
                      last=last, witness=not planned.through, prepared=planned.prepared):
        job.check()
        return Result(result, index, base.rules, seed, planned.page)
