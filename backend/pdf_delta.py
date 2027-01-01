"""Bounded incremental updates of unencrypted xdvipdfmx output.

Only used for already validated text edits. Keep original object numbers,
append new content, font subsets, page dictionaries and moved link rectangles,
and point a sparse xref stream back at the previous one. Historical contents
are not safe to hand out on download. Blank the superseded single-use page
streams at their known offsets in a private clone, never in the source PDF.
"""
import os
import re
import secrets
import shutil
import struct
import sys

_LIMIT = 32 * 1024 * 1024
_MAX_APPEND = 1024 * 1024
_MAX_UPDATES = 12
_MARKER = b'%OpenCoconut-delta-v1\n'
_TAIL = re.compile(rb'startxref\n(\d{1,10})\n%%EOF\n\Z')


def _check(ok):
    if not ok:
        raise ValueError('Unsupported incremental PDF')


def _clone(base, output):
    # The caller supplies a nonexistent file in a private temporary directory.
    # Never link to a cache entry. A failed clone simply uses a regular copy.
    if sys.platform == 'darwin':
        try:
            import ctypes
            if not ctypes.CDLL(None).clonefile(os.fsencode(base), os.fsencode(output), 0):
                return
        except (AttributeError, OSError):
            pass
    elif sys.platform == 'linux':
        try:
            import fcntl
            with base.open('rb') as source, output.open('xb') as dest:
                fcntl.ioctl(dest.fileno(), 0x40049409, source.fileno())  # FICLONE
            return
        except OSError:
            pass
    shutil.copyfile(base, output)


def _offsets(stream, doc, previous, pending, depth):
    """Resolve only the old content objects through authoritative xref rows."""
    for _ in range(depth + 1):
        stream.seek(previous)
        number = re.match(rb'(\d{1,6}) 0 obj\n', stream.read(20))
        _check(number)
        xref = doc.get_object(int(number[1]), 0)
        _check(xref.Type == '/XRef' and 0 < xref.Size <= 50000)
        kind, width, gen = xref.W
        _check(kind == 1 and 1 <= width <= 4 and 1 <= gen <= 2)
        stride = kind + width + gen
        rows = xref.read_bytes()
        index = list(xref.get('/Index', [0, xref.Size]))
        _check(len(index) % 2 == 0 and len(index) <= 1024)
        pos = 0
        for start, length in zip(index[::2], index[1::2]):
            _check(0 <= start < start + length <= xref.Size)
            for n in list(pending):
                if start <= n < start + length:
                    at = pos + stride * (n - start)
                    row = rows[at:at + stride]
                    _check(len(row) == stride and row[0] == 1 and not any(row[-gen:]))
                    yield n, int.from_bytes(row[1:1+width], 'big'), pending.pop(n)
            pos += length * stride
        _check(pos == len(rows))
        if not pending:
            return
        _check(0 < xref.Prev < previous)
        previous = xref.Prev
    raise ValueError('Missing page content')


def _scrub(stream, doc, previous, old, depth):
    for n, offset, obj in _offsets(stream, doc, previous, old, depth):
        _check(obj.keys() == {'/Length', '/Filter'} and obj.Filter == '/FlateDecode'
               and 0 < obj.Length <= _MAX_APPEND)
        raw = obj.read_raw_bytes()
        _check(len(raw) == obj.Length)
        prefix = b'%d 0 obj\n' % n
        stream.seek(offset)
        _check(stream.read(len(prefix)) == prefix)
        header = stream.readline(80)
        _check(header in (b'<</Filter/FlateDecode/Length %d>>\n' % len(raw),
                          b'<< /Length %d /Filter /FlateDecode >>\n' % len(raw),
                          b'<< /Filter /FlateDecode /Length %d >>\n' % len(raw)))
        body = b'stream\n' + raw + b'\nendstream\nendobj\n'
        _check(stream.read(len(body)) == body)
        blank = b'<< /Length 0 >>\nstream\n\nendstream\nendobj\n'
        stream.seek(offset + len(prefix))
        stream.write(blank.ljust(len(header) + len(body)))


def _encode(pdf, obj):
    if not isinstance(obj, pdf.Stream):
        return obj.unparse(resolved=True)
    _check(0 <= obj.Length <= _MAX_APPEND)
    raw = obj.read_raw_bytes()
    _check(obj.Length == len(raw))
    return obj.stream_dict.unparse(resolved=True) + b'\nstream\n' + raw + b'\nendstream'


def _append(pdf, doc, updates, start, previous, depth):
    trailer = doc.trailer
    # QPDF can materialize inherited page properties as new indirect objects.
    # Include every such object as well as the newly imported glyph subsets.
    number, gen = doc.make_indirect(pdf.Dictionary()).objgen
    _check(gen == 0 and trailer.Size <= number < 50000 and number - trailer.Size <= 1024)
    ids = sorted(set(range(trailer.Size, number)).union(updates))
    delta = bytearray(_MARKER)
    index, positions = [], bytearray()
    for n in [*ids, number]:
        if index and index[-2] + index[-1] == n:
            index[-1] += 1
        else:
            index.extend([n, 1])
        pos = start + len(delta)
        positions += struct.pack('>BIH', 1, pos, 0)
        delta += b'%d 0 obj\n' % n
        if n == number:
            break
        obj = doc.get_object(n, 0)
        _check(obj.objgen == (n, 0))
        delta += _encode(pdf, obj) + b'\nendobj\n'
        _check(len(delta) <= _MAX_APPEND)
    first = bytes(trailer.ID[0])
    _check(len(first) == 16 and trailer.Info.objgen[1] == trailer.Root.objgen[1] == 0)
    _check(trailer.Info.objgen[0] > 0 and trailer.Root.objgen[0] > 0 and len(index) <= 128)
    delta += (b'<< /Type /XRef /Length %d /W [1 4 2] /Index [%s] /Info %d 0 R '
              b'/Root %d 0 R /Size %d /ID [<%s><%s>] /Prev %d /OCStart %d /OCCount %d >>\nstream\n'
              % (len(positions), b' '.join(str(i).encode() for i in index), trailer.Info.objgen[0],
                 trailer.Root.objgen[0], number+1, first.hex().encode(), secrets.token_hex(16).encode(),
                 previous, start, depth+1))
    delta += positions + b'\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n' % pos
    _check(len(delta) <= _MAX_APPEND and start + len(delta) <= _LIMIT)
    return delta


def _objects(pdf, doc, changes):
    old, updates = {}, set()
    for page, before in changes:
        contents = [before] if isinstance(before, pdf.Stream) else list(before)
        _check(len(contents) == 1 and isinstance(contents[0], pdf.Stream))
        n, gen = contents[0].objgen
        _check(0 < n < doc.trailer.Size and gen == 0 and n not in old)
        old[n] = contents[0]
        # The array and individual links can each be direct or indirect.
        annots = page.obj.get('/Annots')
        for obj in [page.obj, *([annots, *annots] if annots is not None else [])]:
            n, gen = obj.objgen
            _check(gen == 0)
            if n:
                updates.add(n)
    _check(0 < len(updates) <= 256)
    # A content stream referenced by another page is not safe to erase.
    for page in doc.pages:
        contents = page.Contents
        # Avoid copying stream contents just to read their object numbers.
        if isinstance(contents, pdf.Stream):
            _check(contents.objgen[0] not in old)
        else:
            _check(isinstance(contents, pdf.Array))
            _check(all(contents[i].objgen[0] not in old for i in range(len(contents))))
    return old, updates


def write(pdf, base, doc, changes, output):
    """Return False for any unsupported shape. Caller owns the private path."""
    if os.getenv('OPENCOCONUT_PDF_DELTA') == '0':
        return False
    try:
        trailer = doc.trailer
        depth = trailer.get('/OCCount', 0)
        size = base.stat().st_size
        _check(0 < size <= _LIMIT and doc.pdf_version == '1.5' and not doc.is_encrypted
               and trailer.Type == '/XRef' and 0 <= depth < _MAX_UPDATES
               and bool(depth) == ('/Prev' in trailer))
        old, updates = _objects(pdf, doc, changes)
        _clone(base, output)
        with output.open('r+b') as stream:
            _check(stream.read(9) == b'%PDF-1.5\n')
            stream.seek(-48, os.SEEK_END)
            tail = _TAIL.search(stream.read(48))
            _check(tail and stream.tell() == size)
            previous = int(tail[1])
            _check(0 < previous < size)
            delta = _append(pdf, doc, updates, size, previous, depth)
            _scrub(stream, doc, previous, old, depth)
            stream.seek(size)
            stream.write(delta)
        return True
    except Exception:
        # Unsupported PDF object types, revisions or clone errors all use
        # the regular QPDF writer, with the same already validated pages.
        output.unlink(missing_ok=True)
        return False
