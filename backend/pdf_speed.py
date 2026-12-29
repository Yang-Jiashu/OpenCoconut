"""Use faster lossless Flate encoding for image-heavy local builds."""
import re
import struct
import zlib
from pathlib import Path

from . import raster

# Register on the first shipped page. A naked \special in vertical mode
# could change page breaks. Keep all source line numbers intact for SyncTeX.
_SETTING = br'\AtBeginDvi{\special{dvipdfmx:config z 1}}'
_CLASS = re.compile(
    rb'(?m)^[ \t]*\\documentclass(?:\[[^\]\r\n%\\]*\])?\{[a-zA-Z0-9._-]+\}'
    rb'(?=[ \t]*(?:%[^\n]*)?\r?$)')
_BEGIN = re.compile(rb'(?m)^[ \t]*\\begin\{document\}[ \t]*(?:%[^\n]*)?\r?$')
_CONFLICT = re.compile(
    rb'dvipdfmx\s*:\s*config|compressionlevel|compresslevel|pdf_compress|'
    rb'pdf(?:object)?compression|pdfvariable\s+(?:obj)?compress|'
    rb'\\(?:catcode|atbegindvi)\b|'
    rb'\\(?:[egx]?def|let|(?:re)?newcommand\*?)\s*\{?\s*\\(?:special|begin|document)\b')
_TEXT = ('.tex', '.ltx', '.cls', '.sty', '.def', '.cfg', '.clo')
_LIMIT = 8 * 1024 * 1024


def _large_png(stamp):
    remaining = 64
    for name in stamp:
        if not name.lower().endswith('.png'):
            continue
        if not remaining:
            break
        remaining -= 1
        with open(name, 'rb') as stream:
            header = stream.read(33)
        if (len(header) != 33 or header[:16] != b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'
                or zlib.crc32(header[12:29]) != int.from_bytes(header[29:], 'big')):
            continue
        w, h = struct.unpack_from('>II', header, 16)
        if max(w, h) <= 32768 and 1_000_000 <= w * h <= 128_000_000:
            return True
    return False


# Both compression and the PNG wrapper can change the bytes of a .tex
# file. Leave the input tree alone if a template reads its own sources.
_READS_SOURCE = re.compile(
    rb'filesize|filedump|filemoddate|mdfivesum|\\(?:file_size|file_get|file_mdfive|ior_|'
    rb'openin|readline|verbatiminput|lstinputlisting|inputminted)', re.I)


def prepare(main, stamp, overlay, job=None, *, cached_only=False):
    """Apply image optimizations only to disposable source copies."""
    if not stamp or str(main) not in stamp or not any(n.lower().endswith('.png') for n in stamp):
        return
    budget = _LIMIT
    source = None
    graphics = conflict = False
    try:
        for name in stamp:
            if not name.lower().endswith(_TEXT):
                continue
            path = Path(name)
            data = overlay.get(path.relative_to(main.parent))
            if data is None:
                if path.stat().st_size > budget:
                    return
                with path.open('rb') as stream:
                    data = stream.read(budget + 1)
            budget -= len(data)
            if budget < 0 or _READS_SOURCE.search(data):
                return
            if _CONFLICT.search(data.lower()):
                conflict = True
            if not graphics and br'\includegraphics' in data:
                graphics = bool(re.search(rb'(?m)^[^%\r\n]*\\includegraphics\b', data))
            if path == main:
                source = data
        if not conflict and graphics and _large_png(stamp):
            _set_compression(main, source, overlay)
    except (OSError, ValueError):
        return
    raster.prepare(main.parent, stamp, overlay, job, cached_only=cached_only)


def _set_compression(main, source, overlay):
    if (not source or source.count(br'\documentclass') != 1
            or source.count(br'\begin{document}') != 1):
        return
    declaration, begin = _CLASS.search(source), _BEGIN.search(source)
    if (not declaration or not begin or declaration.end() >= begin.start()
            or declaration.start() > 16384 or br'\iffalse' in source[:begin.start()]
            or br'\begin{comment}' in source[:begin.start()]):
        return
    # Avoid inactive declarations in conditionals or macro definitions.
    # Permit the common case of simple one-line macro definitions above it.
    for line in source[:declaration.start()].splitlines():
        line = line.strip()
        if not line or line.startswith(b'%'):
            continue
        if not re.fullmatch(rb'\\def\\[a-zA-Z]+\{[^%]*\}', line):
            return
        depth = 0
        for token in re.findall(rb'[{}]', line[:-1]):
            depth += 1 if token == b'{' else -1
            if depth <= 0:
                return
        if depth != 1:
            return
    # Don't split a class declaration from a release date on the next line.
    pos = declaration.start()
    overlay[Path(main.name)] = source[:pos] + _SETTING + source[pos:]
