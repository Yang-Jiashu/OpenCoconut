"""Wrap large, noninterlaced RGB and RGBA PNGs as reusable PDF image objects.

PNG filters operate on each color channel independently. Split the already
filtered rows into RGB and a soft mask, carrying over each filter byte. PDF
predictor 15 decodes both streams losslessly. For RGB the validated IDAT
stream already has the required format. Never expand a whole bitmap.
"""
import hashlib
import io
import re
import struct
import threading
import zlib
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import hardware, png_accelerate

_MIB = 1024 ** 2
_LIMIT = 16 * _MIB
_MIN_PIXELS = 1_000_000
_PARALLEL_PIXELS = 8_000_000
_parallel = threading.Lock()
_MAX_IMAGES = 32
_cache = OrderedDict()
_files = OrderedDict()
# Full builds are the sole writer. A concurrent proof may snapshot completed
# entries, but must never wait for file I/O, PNG validation or compression.
_cache_lock = threading.Lock()
_INTENTS = (b'Perceptual', b'RelativeColorimetric', b'Saturation', b'AbsoluteColorimetric')
# Match the CalRGB approximation used by the PDF driver for PNG sRGB.
_SRGB = (b'[/CalRGB<</WhitePoint[.95046 1 1.08906]/Gamma[2.2 2.2 2.2]'
         b'/Matrix[.41239 .21264 .01933 .35758 .71517 .11919 .18048 .07219 .95053]>>]')


def _portable_split(rows, width, count):
    src, dst = 4 * width + 1, 3 * width + 1
    rgb, mask = bytearray(dst * count), bytearray((width + 1) * count)
    for i in range(count):
        row = rows[i * src:(i + 1) * src]
        start, end = i * dst, (i + 1) * dst
        rgb[start] = row[0]
        rgb[start+1:end:3] = row[1::4]
        rgb[start+2:end:3] = row[2::4]
        rgb[start+3:end:3] = row[3::4]
        mask[i * (width + 1):(i + 1) * (width + 1)] = row[::4]
    return rgb, mask


def _rows(stride, height, compressed, job):
    decoder = zlib.decompressobj()
    offset, count = 0, 0
    # Amortize Python/native calls. Bound decoded pixels to 512 KiB per
    # batch, even for panoramic figures and very high compression ratios.
    batch = min(64, max(1, (512 * 1024) // stride))
    pending = b''
    while count < height:
        if job:
            job.check()
        size = min(batch, height - count)
        limit = size * stride
        rows = b''
        while len(rows) < limit:
            if not pending and offset < len(compressed):
                pending = compressed[offset:offset + 65536]
                offset += len(pending)
            part = decoder.decompress(pending, limit - len(rows))
            if not part and (not pending or decoder.eof):
                raise ValueError('Truncated PNG')
            pending = decoder.unconsumed_tail
            rows += part
        if max(rows[::stride]) > 4:
            raise ValueError('Invalid PNG row')
        count += size
        yield rows, size, count == height
    # A zlib trailer can straddle two input blocks. Consume it without
    # accepting an extra pixel, a second stream, or a truncated checksum.
    while not decoder.eof and (pending or offset < len(compressed)):
        if not pending:
            pending = compressed[offset:offset + 65536]
            offset += len(pending)
        if decoder.decompress(pending, 1):
            raise ValueError('Excess PNG data')
        pending = decoder.unconsumed_tail
    if not decoder.eof or decoder.unused_data or offset != len(compressed):
        raise ValueError('Invalid PNG length')


def _deflate(channels, last):
    """Independent raw DEFLATE blocks, byte-aligned except for the final block."""
    result = []
    for data in channels:
        # PNG predictors leave long runs of zeros in diagrams. Sample the
        # batch cheaply and retain ordinary LZ matching for dense regions.
        sample = data[::97]
        sparse = sample.count(0) * 100 >= len(sample) * 97
        codec = zlib.compressobj(1 if sparse else 4, zlib.DEFLATED, -15, 8,
                                 zlib.Z_RLE if sparse else zlib.Z_DEFAULT_STRATEGY)
        result.append(codec.compress(data) + codec.flush(zlib.Z_FINISH if last else zlib.Z_SYNC_FLUSH))
    return result


def _parallel_split(width, height, compressed, job):
    # PDF FlateDecode needs one zlib stream per channel. Wrap the ordered
    # raw blocks in one RFC 1950 header and one cumulative Adler-32 trailer.
    streams = [io.BytesIO(), io.BytesIO()]
    for stream in streams:
        stream.write(b'\x78\x01')
    checksums = [1, 1]
    pending = deque()

    def collect():
        for stream, block in zip(streams, pending.popleft().result()):
            stream.write(block)
        if sum(s.tell() for s in streams) + 8 > _LIMIT:
            raise ValueError('Image cache budget exceeded')

    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows, size, last in _rows(width * 4 + 1, height, compressed, job):
            channels = png_accelerate.split(rows, width, size) or _portable_split(rows, width, size)
            pending.append(pool.submit(_deflate, channels, last))
            checksums = [zlib.adler32(data, old) for data, old in zip(channels, checksums)]
            if len(pending) == 4:  # At most four 512 KiB batches in flight.
                collect()
        while pending:
            if job:
                job.check()
            collect()
    for stream, checksum in zip(streams, checksums):
        stream.write(struct.pack('>I', checksum))
    return streams[0].getvalue(), streams[1].getvalue()


def _split(width, height, compressed, job=None, *, alpha=True):
    if not alpha:
        for _ in _rows(width * 3 + 1, height, compressed, job):
            pass  # Validate the original RGB stream without recompressing it.
        return compressed, None
    if (width * height >= _PARALLEL_PIXELS and hardware.profile().get('parallel')
            and _parallel.acquire(blocking=False)):
        try:
            return _parallel_split(width, height, compressed, job)
        except RuntimeError:
            if job:
                job.check()
            # A worker could not be started. Retry from the original bytes.
        finally:
            _parallel.release()
    streams = [io.BytesIO(), io.BytesIO()]
    encoders = [zlib.compressobj(4), zlib.compressobj(4)]
    for rows, size, _ in _rows(width * 4 + 1, height, compressed, job):
        channels = png_accelerate.split(rows, width, size) or _portable_split(rows, width, size)
        for stream, encoder, channel in zip(streams, encoders, channels):
            stream.write(encoder.compress(channel))
        if sum(s.tell() for s in streams) > _LIMIT:
            raise ValueError('Image cache budget exceeded')
    for stream, encoder in zip(streams, encoders):
        stream.write(encoder.flush())
    return streams[0].getvalue(), streams[1].getvalue()


def _stream(attrs, data):
    return (b'<<' + attrs + b' /Length %d>>\nstream\n' % len(data) + data + b'\nendstream')


def _pdf(w, h, dpi, rgb, alpha, icc, intent=None):
    size = b'%.7f %.7f' % (w * 72 / dpi, h * 72 / dpi)
    cs = b'/DeviceRGB'
    if icc:
        cs = b'[/ICCBased %d 0 R]' % (7 if alpha else 6)
    elif intent is not None:
        cs = _SRGB + b'/Intent/' + _INTENTS[intent]
    mask = b'/SMask 6 0 R' if alpha else b''
    attrs = (b'/Type/XObject/Subtype/Image/Width %d/Height %d/BitsPerComponent 8'
             b'/Filter/FlateDecode/DecodeParms<</Columns %d/BitsPerComponent 8'
             b'/Predictor 15/Colors ' % (w, h, w))
    x, y = size.split()
    objs = [b'<</Type/Catalog/Pages 2 0 R>>',
            b'<</Type/Pages/Count 1/Kids[3 0 R]>>',
            b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 ' + size +
            b']/Resources<</XObject<</Figure 5 0 R>>>>/Contents 4 0 R>>',
            _stream(b'', b'q ' + x + b' 0 0 ' + y + b' 0 0 cm /Figure Do Q'),
            _stream(attrs + b'3>>' + mask + b'/ColorSpace ' + cs, rgb)]
    if alpha:
        objs.append(_stream(attrs + b'1>>/ColorSpace/DeviceGray', alpha))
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
    # In the absence of pHYs, XeTeX takes one pixel to be one big point.
    offset, dpi, icc, intent, chunks = 8, 72, None, None, []
    w = h = 0
    while offset + 12 <= len(data):
        size, typ = struct.unpack_from('>I4s', data, offset)
        end = offset + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[offset+4:end]) != struct.unpack_from('>I', data, end)[0]:
            return
        part = data[offset+8:end]
        offset = end + 4
        if not w and typ != b'IHDR':
            return
        if typ == b'IHDR':
            if w or size != 13:
                return
            w, h, bits, color, comp, filter_type, interlace = struct.unpack('>IIBBBBB', part)
            if (color not in (2, 6) or (bits, comp, filter_type, interlace) != (8, 0, 0, 0)
                    or max(w, h) > 32768 or not _MIN_PIXELS <= w*h <= 128_000_000):
                return
        elif typ == b'pHYs':
            x, y, unit = struct.unpack('>IIB', part)
            if unit != 1 or x != y:
                return
            # Rounding to integer DPI shifts column baselines in XeTeX.
            dpi = x * .0254
        elif typ == b'sRGB':
            if size != 1 or part[0] >= len(_INTENTS) or icc:
                return
            intent = part[0]
        elif typ == b'iCCP':
            if intent is not None:
                return
            raw = part.split(b'\0', 1)[1]
            if not raw.startswith(b'\0'):
                return
            icc = zlib.decompressobj().decompress(raw[1:], _MIB)
            if (len(icc) >= _MIB or icc[16:20] != b'RGB ' or icc[36:40] != b'acsp'
                    or len(icc) != int.from_bytes(icc[:4], 'big')):
                return
        elif typ == b'IDAT':
            chunks.append(part)
        elif typ == b'iDOT' and size == 28:
            # Apple's optional index into IDAT is only a parallel decoding
            # hint. Decode every row in order and validate the stream as usual.
            continue
        elif typ == b'IEND':
            if not w or not dpi or not 36 <= dpi <= 2400 or not 0 < len(chunks) <= 8192:
                return
            rgb, alpha = _split(w, h, b''.join(chunks), job, alpha=color == 6)
            return _pdf(w, h, dpi, rgb, alpha, icc, intent)
        elif typ not in (b'tEXt', b'tIME', b'iTXt', b'zTXt', b'eXIf'):
            return


def _entry(digest):
    return Path('oo-image-' + digest[:24] + '.pdf'), _cache[digest]


def _ready(stamp):
    if not _cache_lock.acquire(blocking=False):
        return {}
    try:
        return {path: _entry(digest) for path, (version, digest) in _files.items()
                if stamp.get(str(path)) == version and digest in _cache}
    finally:
        _cache_lock.release()


def _image(path, job, stamp=None):
    with _cache_lock:
        if stamp is not None and path in _files:
            previous, digest = _files[path]
            if stamp == previous and digest in _cache:
                _files.move_to_end(path)
                _cache.move_to_end(digest)
                return _entry(digest)
    size = path.stat().st_size
    if size > _LIMIT:
        return
    with path.open('rb') as f:
        header = f.read(33)
        if len(header) < 33 or header[24:29] not in (b'\x08\x02\0\0\0', b'\x08\x06\0\0\0'):
            return
        w, h = struct.unpack_from('>II', header, 16)
        if w*h < _MIN_PIXELS:
            return
        data = header + f.read(size - len(header))
        if len(data) != size or f.read(1):
            return
    digest = hashlib.sha256(data).hexdigest()
    with _cache_lock:
        pdf = _cache.get(digest)
    if pdf is None:
        try:
            pdf = _wrap(data, job)
        except (ValueError, IndexError, struct.error, zlib.error):
            if job:
                job.check()
            return
        if not pdf or len(pdf) > _LIMIT:
            return
    with _cache_lock:
        if digest not in _cache:
            while _cache and (len(_cache) >= _MAX_IMAGES or sum(map(len, _cache.values())) + len(pdf) > _LIMIT):
                _cache.popitem(last=False)
            _cache[digest] = pdf
        _cache.move_to_end(digest)
        # Windows stamps already contain a digest. A concurrent replacement
        # between the scan and the read must not poison that mapping.
        if stamp is not None and (not isinstance(stamp[-1], bytes) or stamp[-1].hex() == digest):
            _files[path] = (stamp, digest)
            _files.move_to_end(path)
            if len(_files) > 128:
                _files.popitem(last=False)
        return _entry(digest)


_GRAPHICS = re.compile(rb'(?m)^([ \t]*\\includegraphics\[\s*width\s*=\s*[.0-9]*(?:\\(?:textwidth|linewidth|columnwidth)|pt|cm|mm|in|bp)\s*\]\{)([a-zA-Z0-9_./-]+\.png)\}')


def prepare(root, stamp, overlay, job=None, *, cached_only=False):
    """Add temporary files only for explicit width-constrained PNG inclusions."""
    if not stamp or not any(n.endswith('.png') for n in stamp):
        return
    ready = _ready(stamp) if cached_only else None
    if cached_only and not ready:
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
            if len(replacements) >= _MAX_IMAGES or left <= 0 or not path.is_file():
                return m[0]
            result = ready.get(path) if cached_only else _image(path, job, stamp[str(path)])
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
