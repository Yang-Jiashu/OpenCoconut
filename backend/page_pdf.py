"""Assemble a stopped TeX run only when its prefix agrees with a full PDF.

The caller verifies TeX state and source dependencies. Here we keep the
original page tree, outlines and link targets. A cut can contain forward
links whose destinations do not exist until the rest of the book is present.
"""
from contextlib import suppress
import io
import os
from pathlib import Path
import platform
import re
import sys
import tempfile
import threading

from . import pdf_delta
from .paths import VENDOR


_lock = threading.Lock()
_pdf = None
_MAX_BUFFER = 32 * 1024 * 1024


def available():
    global _pdf
    with _lock:
        if _pdf is None:
            tag = f'{sys.implementation.cache_tag}-{sys.platform}-{platform.machine()}'
            folder = VENDOR / 'page-engine' / tag
            if folder.is_dir() and str(folder) not in sys.path:
                sys.path.append(str(folder))
            try:
                import pikepdf
                _pdf = pikepdf
            except (ImportError, OSError, RuntimeError):
                return False
        return True


def _dest(target, indices, count=None):
    # A PDF page object has a different object number after a prior save.
    if not isinstance(target, _pdf.Array) or len(target) < 2:
        raise ValueError('Unsupported PDF destination')
    index = indices[target[0].objgen]
    if count is None or index < count:
        # pikepdf materializes a copy of every value when iterating
        # arrays. Skip the page graph at index 0, already resolved above.
        return index, [target[i] for i in range(1, len(target))]


def _outlines(root):
    # Compare the ordered outline tree, excluding only structural pointers.
    stack = [(root, 0)]
    seen, rows = set(), []
    while stack:
        node, depth = stack.pop()
        if node.objgen in seen:
            raise ValueError('Cyclic outline')
        seen.add(node.objgen)
        # Avoid materializing values for pointers back into the tree.
        fields = {k: node[k] for k in node.keys() - {'/Parent', '/First', '/Last', '/Prev', '/Next'}}
        rows.append((depth, fields))
        if '/Next' in node:
            stack.append((node.Next, depth))
        if '/First' in node:
            stack.append((node.First, depth + 1))
    return rows


def _navigation(doc, count=None):
    root = doc.Root
    if doc.is_encrypted or root.keys() - {
            '/Type', '/Pages', '/Outlines', '/PageMode', '/OpenAction', '/Names'}:
        raise ValueError('Unsupported PDF catalog')
    indices = {p.objgen: i for i, p in enumerate(doc.pages)}
    if len(indices) != len(doc.pages):
        raise ValueError('Duplicate pages')
    anchors = {}
    if '/Names' in root:
        if root.Names.keys() != {'/Dests'}:
            raise ValueError('Unsupported name tree')
        for key, value in _pdf.NameTree(root.Names.Dests, auto_repair=False).items():
            position = _dest(value, indices, count)
            if position is not None:
                anchors[key] = position
    action = _dest(root.OpenAction, indices) if '/OpenAction' in root else None
    outlines = _outlines(root.Outlines) if '/Outlines' in root else []
    # xdvipdfmx emits fresh timestamps on each invocation.
    info = {k: v for k, v in doc.docinfo.items() if k not in ('/CreationDate', '/ModDate')}
    return doc.pdf_version, info, root.get('/PageMode'), action, outlines, anchors


class _Prepared:
    """One private PDF awaiting a single merge, possibly on another thread."""

    def __init__(self, doc, data):
        self.lock = threading.Lock()
        self.doc = doc
        self.data = data
        self.navigation = _navigation(doc)

    def take(self, base):
        # Each export has a new filename. A path, timestamp, or page count is
        # insufficient to bind this mutable document to the current revision.
        with self.lock:
            if self.doc is None or base.stat().st_size != len(self.data):
                raise ValueError('Expired PDF')
            with base.open('rb') as stream:
                if stream.read(len(self.data) + 1) != self.data:
                    raise ValueError('Base PDF changed')
            doc, nav = self.doc, self.navigation
            self.doc = self.navigation = self.data = None
            return doc, nav

    def close(self):
        with self.lock:
            if self.doc is not None:
                self.doc.close()
                self.doc = self.navigation = self.data = None


def prepare(base):
    """Use idle time to parse a bounded snapshot and resolve its navigation."""
    if not available():
        return
    doc = None
    try:
        if base.stat().st_size > _MAX_BUFFER:
            return
        with base.open('rb') as stream:
            data = stream.read(_MAX_BUFFER + 1)
        if len(data) > _MAX_BUFFER:
            return
        # The source is a temporary export which may be unlinked immediately.
        doc = _pdf.open(io.BytesIO(data), attempt_recovery=False)
        return _Prepared(doc, data)
    except Exception:
        if doc is not None:
            doc.close()


def _fonts(fonts):
    # Subset tags vary with the glyphs used by the omitted pages.
    out = {}
    for key in fonts.keys():
        font = fonts[key]
        name = re.sub(r'^/[A-Z]{6}\+', '/', str(font.BaseFont))
        out[key] = (font.get('/Subtype'), name, font.get('/Encoding'))
    return out


def _contents(page):
    data = page.Contents
    streams = [data] if isinstance(data, _pdf.Stream) else list(data)
    return tuple(s.read_bytes() for s in streams)


def _links(before, after):
    # Changed line spacing can move a link without changing its action.
    # Carry over only its new geometry, never a foreign destination object.
    old, new = before.obj.get('/Annots', []), after.obj.get('/Annots', [])
    if len(old) != len(new):
        return False
    for a, b in zip(old, new):
        if (a.get('/Subtype') != '/Link' or a.keys() != b.keys() or '/QuadPoints' in a
                or any(a[k] != b[k] for k in a.keys() - {'/Rect'})):
            return False
        rect = list(b.Rect)
        if (len(rect) != 4 or not all(-100000 < x < 100000 for x in rect)
                or rect[0] > rect[2] or rect[1] > rect[3]):
            return False
        a.Rect = _pdf.Array(rect)
    return True


def _agrees(before, after, changed):
    # Compare boxes, rotation and raw annotation dictionaries, including
    # forward GoTo links that a reader of a stopped PDF cannot resolve yet.
    ignored = {'/Parent', '/Resources', '/Contents'}
    if changed:
        if not _links(before, after):
            return False
        ignored.add('/Annots')
    if (before.obj.keys() != after.obj.keys() or
            any(before[k] != after[k] for k in before.obj.keys() - ignored)):
        return False
    left, right = before.Resources, after.Resources
    if (left.keys() != right.keys() or
            any(left[k] != right[k] for k in left.keys() - {'/Font'}) or
            _fonts(left.get('/Font', {})) != _fonts(right.get('/Font', {}))):
        return False
    return True


def merge(base, cut, dest, page, total, last=None, *, witness=True, prepared=None):
    """Patch a 1-based inclusive span after verifying the untouched prefix.

    Ordinary stopped TeX runs must include an unchanged successor. Only a
    caller that verified convergence in the engine may omit that witness.
    """
    if last is None:
        last = page
    if not 1 <= page <= last < total or not available():
        return False
    temp = None
    try:
        if dest.resolve() in {base.resolve(), cut.resolve()}:
            return False
        options = dict(attempt_recovery=False, access_mode=_pdf.AccessMode.mmap)
        count = last + int(witness)
        source_doc, previous = prepared.take(base) if prepared else (_pdf.open(base, **options), None)
        with source_doc as full, _pdf.open(cut, **options) as part:
            if len(full.pages) != total or len(part.pages) != count:
                return False
            if prepared:
                *details, anchors = previous
                nav = (*details, {k: v for k, v in anchors.items() if v[0] < count})
            else:
                nav = _navigation(full, count)
            if nav != _navigation(part, count):
                return False
            changes = []
            for i, candidate in enumerate(part.pages, 1):
                target = full.pages[i - 1]
                changed = _contents(target) != _contents(candidate)
                # A native stop can include one final unchanged page. Never
                # accept an entirely unchanged span as a successful edit.
                if changed != (page <= i <= last) and (witness or i != last):
                    return False
                if not _agrees(target, candidate, changed):
                    return False
                if changed:
                    # The non-font resources already compared equal. Keep their
                    # original object numbers, including the large embedded
                    # image graphs. Import glyph subsets as an inseparable unit.
                    changes.append((target, target.Contents))
                    resources = _pdf.Dictionary(target.Resources)
                    if '/Font' in candidate.Resources:
                        resources.Font = full.copy_foreign(part.make_indirect(candidate.Resources.Font))
                    target.Resources = full.make_indirect(resources)
                    target.Contents = full.copy_foreign(part.make_indirect(candidate.Contents))
            if not changes:
                return False
            temp = tempfile.TemporaryDirectory(dir=dest.parent)
            tmp = Path(temp.name) / 'new.pdf'
            if not pdf_delta.write(_pdf, base, full, changes, tmp):
                # Periodic compaction, unsupported input or a disabled delta.
                for key in ('/OCCount', '/OCStart'):
                    if key in full.trailer:
                        del full.trailer[key]
                with tmp.open('wb') as stream:
                    if base.stat().st_size <= _MAX_BUFFER:
                        with io.BytesIO() as data:
                            full.save(data, stream_decode_level=_pdf.StreamDecodeLevel.none)
                            stream.write(data.getbuffer())
                    else:
                        full.save(stream)
            if full.get_warnings() or part.get_warnings():
                return False
        os.replace(tmp, dest)
        return True
    except Exception:
        # pikepdf uses independent exception types for passwords, decoding
        # and foreign objects. Any failure here requires an ordinary run.
        return False
    finally:
        if temp:
            with suppress(OSError):
                temp.cleanup()
