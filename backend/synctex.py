"""A bounded, lazy line index for Tectonic's PDF SyncTeX output."""
import io
import os
import re
import secrets
import zlib
from pathlib import Path
from typing import NamedTuple

from . import workspace


_PACKED = 4 * 1024 * 1024
_EXPANDED = 24 * 1024 * 1024
_MAX_POINTS = 40000
# Tectonic writes scaled TeX points, relative to the physical page's top left.
_SCALE = 72 / 72.27 / 65536
_HEADER = b'Output:pdf\nMagnification:1000\nUnit:1\nX Offset:0\nY Offset:0\nContent:\n'
_POINT = re.compile(rb'([gxk(])(\d{1,8}),(\d{1,8}):(-?\d{1,10}),(-?\d{1,10})'
                    rb'(?::(-?\d{1,10})(?:,(-?\d{1,10}),-?\d{1,10})?)?$')


class Index(NamedTuple):
    token: str
    cwd: Path
    packed: bytes
    boundaries: bytes = b''


def capture(path, cwd):
    """Keep only a small gzip payload in the originating build cache entry."""
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > _PACKED:
            return None
        with path.open('rb') as stream:
            packed = stream.read(_PACKED + 1)
        if len(packed) <= _PACKED and packed.startswith(b'\x1f\x8b\x08'):
            return Index(secrets.token_hex(16), cwd.resolve(), packed)
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _source(raw, cwd, main):
    # The temporary shadow may have vanished. Strip its prefix lexically,
    # then apply the same checks as the editor to the *original* workspace.
    try:
        name = raw.decode('utf8')
        # Windows may print a verbatim drive path or dereference the input
        # symlink into the real project. Test only known prefixes lexically.
        if os.name == 'nt':
            name = re.sub(r'^[/\\]{2}\?[/\\](?=[A-Za-z]:[/\\])', '', name)
        path = Path(name)
        if path.is_absolute():
            if path.is_relative_to(cwd):
                path = path.relative_to(cwd)
            else:
                path = path.relative_to(main.parent)
        relative = path.as_posix()
        if workspace.editable(workspace.location(main, relative)):
            return relative
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _parse(raw, cwd, main):
    if not raw.startswith(b'SyncTeX Version:1\n') or _HEADER not in raw or b'\nPostamble:\n' not in raw:
        return {}
    sources, result = {}, {}
    page = count = 0
    boxes = []
    pending = last = None

    def add(tag, number, x, y):
        nonlocal count, last
        name = sources.get(tag)
        if not name or not number or x < 0 or y < 0:
            return
        # Collapse adjacent word breaks, retaining horizontally separated
        # anchors so inverse searches can distinguish columns on one baseline.
        key = (name, number, page, y)
        if last and key == last[0] and abs(x - last[1]) * _SCALE < 90:
            return
        last = (key, x)
        if count >= _MAX_POINTS:
            raise ValueError('Too many SyncTeX anchors')
        result.setdefault(name, []).append([number, page, round(x*_SCALE, 2), round(y*_SCALE, 2)])
        count += 1

    for row in io.BytesIO(raw):
        if len(row) > 8192:
            return {}
        op = row[:1]
        if row.startswith(b'Input:'):
            # New inputs can appear between pages, not just in the header.
            _, tag, path = row.rstrip(b'\n').split(b':', 2)
            if len(sources) >= 4096 or tag in sources or not tag.isdigit() or len(tag) > 8:
                return {}
            sources[tag] = _source(path, cwd, main) if path else None
        elif op in (b'{', b'}'):
            page = int(row[1:]) if op == b'{' else 0
            if not 0 <= page <= 100000:
                return {}
            boxes.clear()
            pending = None
        elif page and op == b')':
            if pending:
                add(*pending)
                pending = None
            if boxes:
                boxes.pop()
        elif page and op in (b'(', b'g', b'k', b'x'):
            m = _POINT.match(row)
            if not m:
                continue
            tag, number, x, y = m[2], int(m[3]), int(m[4]), int(m[5])
            if op == b'(':
                if len(boxes) >= 512:
                    return {}
                width, height = int(m[6] or 0), int(m[7] or 0)
                visible = width > 0 and height > 0
                boxes.append(x + width if visible else 0)
                pending = (tag, number, x, y) if visible else None
            elif not boxes or x < boxes[-1]:
                # The enclosing hbox often names the paragraph *end*, even
                # another file. Prefer interior glue, kern and text positions.
                pending = None
                add(tag, number, x, y)
    return result


def mapping(index, main):
    """Return only editable project-relative paths, never raw SyncTeX paths."""
    try:
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = decoder.decompress(index.packed, _EXPANDED + 1)
        if not decoder.eof or decoder.unused_data or len(raw) > _EXPANDED:
            return {}
        return _parse(raw.replace(b'\r\n', b'\n'), index.cwd, main)
    except (OSError, ValueError, zlib.error):
        return {}
