"""Wrap large, noninterlaced RGBA PNGs as reusable PDF image objects.

PNG filters operate on each color channel independently. Split the already
filtered rows into RGB and a soft mask, carrying over each filter byte. PDF
predictor 15 decodes both streams losslessly. Never expand a whole bitmap.
"""
import hashlib
import io
import re
import struct
import zlib
from collections import OrderedDict
from pathlib import Path

_MIB = 1024 ** 2
_LIMIT = 16 * _MIB
_cache = OrderedDict()


def _split(width, height, compressed, job=None):
    stride = width * 4 + 1
    rgb = bytearray(1 + 3 * width)
    streams = [io.BytesIO(), io.BytesIO()]
    encoders = [zlib.compressobj(4), zlib.compressobj(4)]
    decoder = zlib.decompressobj()
    offset, count = 0, 0
    # Limit unconsumed_tail copies and handle arbitrary IDAT boundaries.
    pending, row = b'', b''
    while pending or offset < len(compressed) or row:
        if not pending:
            pending = compressed[offset:offset + 65536]
            offset += len(pending)
        before = len(row)
        row += decoder.decompress(pending, stride - len(row))
        pending = decoder.unconsumed_tail
        if len(row) < stride:
            if len(row) == before:
                raise ValueError('Truncated PNG')
            continue
        if count >= height or row[0] > 4:
            raise ValueError('Invalid PNG row')
        if job and count % 64 == 0:
            job.check()
        rgb[0] = row[0]
        rgb[1::3], rgb[2::3], rgb[3::3] = row[1::4], row[2::4], row[3::4]
        streams[0].write(encoders[0].compress(rgb))
        streams[1].write(encoders[1].compress(row[::4]))
        if sum(s.tell() for s in streams) > _LIMIT:
            raise ValueError('Image cache budget exceeded')
        count += 1
        row = b''
    if count != height or not decoder.eof or decoder.unused_data:
        raise ValueError('Invalid PNG length')
    for stream, encoder in zip(streams, encoders):
        stream.write(encoder.flush())
    return streams[0].getvalue(), streams[1].getvalue()


def _stream(attrs, data):
    return (b'<<' + attrs + b' /Length %d>>\nstream\n' % len(data) + data + b'\nendstream')


def _pdf(w, h, dpi, rgb, alpha, icc):
    size = b'%.7f %.7f' % (w * 72 / dpi, h * 72 / dpi)
    cs = b'[/ICCBased 7 0 R]' if icc else b'/DeviceRGB'
    attrs = (b'/Type/XObject/Subtype/Image/Width %d/Height %d/BitsPerComponent 8'
             b'/Filter/FlateDecode/DecodeParms<</Columns %d/BitsPerComponent 8'
             b'/Predictor 15/Colors ' % (w, h, w))
    x, y = size.split()
    objs = [b'<</Type/Catalog/Pages 2 0 R>>',
            b'<</Type/Pages/Count 1/Kids[3 0 R]>>',
            b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 ' + size +
            b']/Resources<</XObject<</Figure 5 0 R>>>>/Contents 4 0 R>>',
            _stream(b'', b'q ' + x + b' 0 0 ' + y + b' 0 0 cm /Figure Do Q'),
            _stream(attrs + b'3>>/SMask 6 0 R/ColorSpace ' + cs, rgb),
            _stream(attrs + b'1>>/ColorSpace/DeviceGray', alpha)]
    if icc:
        objs.append(_stream(b'/N 3/Filter/FlateDecode', zlib.compress(icc)))
    f = io.BytesIO()
    f.write(b'%PDF-1.5\n%\xe2\xe3\xcf\xd3\n')
    offsets = []
    for i, obj in enumerate(objs, 1):
        offsets.append(f.tell())
        f.write(b'%d 0 obj\n' % i + obj + b'\nendobj\n')
    start = f.tell()
    f.write(b'xref\n0 %d\n0000000000 65535 f \n' % (len(objs) + 1))
    for pos in offsets:
        f.write(b'%010d 00000 n \n' % pos)
    f.write(b'trailer\n<</Root 1 0 R/Size %d>>\nstartxref\n%d\n%%%%EOF\n' % (len(objs) + 1, start))
    return f.getvalue()


def _wrap(data, job=None):
    """Only the supported subset is cached. All other assets stay native."""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        return
    offset, dpi, icc, chunks = 8, None, None, []
    w = h = 0
    while offset + 12 <= len(data):
        size, typ = struct.unpack_from('>I4s', data, offset)
        end = offset + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[offset+4:end]) != struct.unpack_from('>I', data, end)[0]:
            return
        part = data[offset+8:end]
        offset = end + 4
        if typ == b'IHDR':
            w, h, bits, color, comp, filter_type, interlace = struct.unpack('>IIBBBBB', part)
            if ((bits, color, comp, filter_type, interlace) != (8, 6, 0, 0, 0)
                    or max(w, h) > 32768 or not 8_000_000 <= w*h <= 128_000_000):
                return
        elif typ == b'pHYs':
            x, y, unit = struct.unpack('>IIB', part)
            if not unit or x != y:
                return
            dpi = round(x * .0254)
        elif typ == b'iCCP':
            raw = part.split(b'\0', 1)[1]
            if not raw.startswith(b'\0'):
                return
            icc = zlib.decompressobj().decompress(raw[1:], _MIB)
            if (len(icc) >= _MIB or icc[16:20] != b'RGB ' or icc[36:40] != b'acsp'
                    or len(icc) != int.from_bytes(icc[:4], 'big')):
                return
        elif typ == b'IDAT':
            chunks.append(part)
        elif typ == b'IEND':
            if not w or not dpi or not 36 <= dpi <= 2400 or not 0 < len(chunks) <= 8192:
                return
            return _pdf(w, h, dpi, *_split(w, h, b''.join(chunks), job), icc)
        elif typ not in (b'tEXt', b'tIME', b'iTXt', b'zTXt'):
            return


def _image(path, job):
    size = path.stat().st_size
    if size > _LIMIT:
        return
    with path.open('rb') as f:
        header = f.read(33)
        if len(header) < 33 or header[24:29] != b'\x08\x06\0\0\0':
            return
        w, h = struct.unpack_from('>II', header, 16)
        if w*h < 8_000_000:
            return
        data = header + f.read(size - len(header))
        if len(data) != size or f.read(1):
            return
    digest = hashlib.sha256(data).hexdigest()
    if digest in _cache:
        _cache.move_to_end(digest)
    else:
        try:
            pdf = _wrap(data, job)
        except (ValueError, IndexError, struct.error, zlib.error):
            if job:
                job.check()
            return
        if not pdf or len(pdf) > _LIMIT:
            return
        while _cache and (len(_cache) >= 8 or sum(map(len, _cache.values())) + len(pdf) > _LIMIT):
            _cache.popitem(last=False)
        _cache[digest] = pdf
    return Path('oo-image-' + digest[:24] + '.pdf'), _cache[digest]


_GRAPHICS = re.compile(rb'(?m)^([ \t]*\\includegraphics\[\s*width\s*=\s*[.0-9]*(?:\\(?:textwidth|linewidth|columnwidth)|pt|cm|mm|in|bp)\s*\]\{)([a-zA-Z0-9_./-]+\.png)\}')


def prepare(root, stamp, overlay, job=None):
    """Add temporary files only for explicit width-constrained PNG inclusions."""
    if not stamp or not any(n.endswith('.png') for n in stamp):
        return
    replacements = {}
    left = _LIMIT
    def substitute(m):
        nonlocal left
        name = m[2].decode('ascii')
        path = root / name
        if name.startswith('/') or '..' in path.parts or str(path) not in stamp:
            return m[0]
        if path not in replacements:
            if len(replacements) >= 32 or left <= 0 or not path.is_file():
                return m[0]
            result = _image(path, job)
            if result and result[0] not in overlay:
                if len(result[1]) > left:
                    return m[0]
                left -= len(result[1])
            replacements[path] = result
        result = replacements[path]
        if not result or (root / result[0]).exists():
            return m[0]
        rel, pdf = result
        overlay[rel] = pdf
        return m[1] + rel.name.encode() + b'}'

    budget = 16 * _MIB
    for name in stamp:
        if not name.endswith('.tex'):
            continue
        path = Path(name)
        budget -= path.stat().st_size
        if budget < 0:
            break
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        text = overlay.get(rel)
        if text is None:
            text = path.read_bytes()
        if b'.png' in text:
            adapted = _GRAPHICS.sub(substitute, text)
            if adapted != text:
                overlay[rel] = adapted
