"""Assemble a stopped TeX run only when its prefix agrees with a full PDF.

The caller verifies TeX state and source dependencies. Here we keep the
original page tree, outlines and link targets. A cut can contain forward
links whose destinations do not exist until the rest of the book is present.
"""
import os
import platform
import re
import sys
import tempfile
import threading

from .paths import VENDOR


_lock = threading.Lock()
_pdf = None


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
        return index, list(target)[1:]


def _outlines(root):
    # Compare the ordered outline tree, excluding only structural pointers.
    stack = [(root, 0)]
    seen, rows = set(), []
    while stack:
        node, depth = stack.pop()
        if node.objgen in seen:
            raise ValueError('Cyclic outline')
        seen.add(node.objgen)
        fields = {k: v for k, v in node.items()
                  if k not in ('/Parent', '/First', '/Last', '/Prev', '/Next')}
        rows.append((depth, fields))
        if '/Next' in node:
            stack.append((node.Next, depth))
        if '/First' in node:
            stack.append((node.First, depth + 1))
    return rows


def _navigation(doc, count):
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


def _fonts(fonts):
    # Subset tags vary with the glyphs used by the omitted pages.
    return {k: (font.get('/Subtype'), re.sub(r'^/[A-Z]{6}\+', '/', str(font.BaseFont)),
                font.get('/Encoding'))
            for k, font in fonts.items()}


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
    return (_contents(before) != _contents(after)) == changed


def merge(base, cut, dest, page, total):
    """Patch page (1-based) only after checking the next complete page."""
    if not 1 <= page < total or not available():
        return False
    tmp = None
    try:
        if dest.resolve() in {base.resolve(), cut.resolve()}:
            return False
        options = dict(attempt_recovery=False, access_mode=_pdf.AccessMode.mmap)
        with _pdf.open(base, **options) as full, _pdf.open(cut, **options) as part:
            if (len(full.pages) != total or len(part.pages) != page + 1 or
                    _navigation(full, page + 1) != _navigation(part, page + 1)):
                return False
            for i, candidate in enumerate(part.pages):
                if not _agrees(full.pages[i], candidate, i == page - 1):
                    return False
            target, source = full.pages[page - 1], part.pages[page - 1]
            # Import the matching glyph subsets and encodings as a unit.
            target.Resources = full.copy_foreign(part.make_indirect(source.Resources))
            target.Contents = full.copy_foreign(part.make_indirect(source.Contents))
            with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as stream:
                tmp = stream.name
                full.save(stream)
            if full.get_warnings() or part.get_warnings():
                return False
        os.replace(tmp, dest)
        tmp = None
        return True
    except Exception:
        # pikepdf uses independent exception types for passwords, decoding
        # and foreign objects. Any failure here requires an ordinary run.
        return False
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass
