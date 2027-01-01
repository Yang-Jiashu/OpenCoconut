"""Local, bounded restart records for verified multi-file XeTeX builds.

Only data crosses an app restart. No pickles, process images or executable
restore programs. The file is private to the local user, outside the project
and never part of a project ZIP. A miss simply takes the usual build path.
"""
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import struct
import sys
import tempfile
import time

from . import build_graph, paths, synctex, tex_kernel, tex_snapshot

_MIB = 1024 * 1024
_LIMIT = 46 * _MIB
_HEADER = struct.Struct('>8sI')
_MAGIC = b'OCTEX001'
_ROOT_AUX = ('.out', '.toc', '.lof', '.lot', '.nav', '.snm', '.brf', '.bbl')


def _folder(main):
    if (not tex_snapshot.supported() or os.getenv('OPENCOCONUT_DISK_CHECKPOINT') == '0'
            or not main.is_relative_to(paths.projects_dir().resolve())):
        return
    root = paths.state_dir() / 'checkpoints'
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    meta = root.lstat()
    if stat.S_ISDIR(meta.st_mode) and meta.st_uid == os.getuid() and not meta.st_mode & 0o077:
        return root


def _path(root, main):
    return root / (hashlib.sha256(os.fsencode(main)).hexdigest() + '.ocp')


def _signature(main, stamp):
    # Match this exact managed project, not another import of the same paper.
    # The POSIX stamp includes inode, ctime, mtime and size of EVERY input.
    h = hashlib.sha256()

    def add(value):
        h.update(repr(value).encode('utf-8', 'backslashreplace') + b'\0')

    add((str(main), sorted(stamp.items()), sys.platform, time.strftime('%Y%m%d'),
         time.strftime('%Y%m%d', time.gmtime())))
    for flag in ('OPENCOCONUT_GRAPH', 'OPENCOCONUT_GRID', 'OPENCOCONUT_PREAMBLE',
                 'TECTONIC_CACHE_DIR', 'XDG_CACHE_HOME', 'SOURCE_DATE_EPOCH'):
        add(os.getenv(flag))
    for file in (tex_kernel.ENGINE, paths.engine_path()):
        st = file.stat()
        add((str(file), st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    # Packaging may replace the renderer without changing the app version.
    for file in sorted(Path(__file__).parent.glob('*.py')):
        add(file.name)
        h.update(file.read_bytes())
    cache = Path.home() / ('Library/Caches/Tectonic' if sys.platform == 'darwin' else '.cache/Tectonic')
    for folder in (cache/'urls', cache/'formats', cache/'redirects', Path.home()/'Library/Fonts',
                   Path('/Library/Fonts'), Path.home()/'.local/share/fonts', Path('/usr/share/fonts')):
        if folder.is_dir():
            add((str(folder), folder.stat().st_mtime_ns))
            if folder.parent == cache:
                for f in sorted(folder.iterdir()):
                    info = f.stat()
                    add((f.name, info.st_mtime_ns, info.st_size))
    return h.hexdigest()


def _local(value):
    if (not isinstance(value, str) or len(value) > 1024 or '\\' in value or ':' in value
            or '\0' in value or any(not p or p.startswith('.') for p in value.split('/'))):
        raise ValueError('Invalid checkpoint path')
    return Path(value)


def _aux(main, value):
    name = _local(value)
    if name.suffix != '.aux' and name not in {Path(main.stem + ext) for ext in _ROOT_AUX}:
        raise ValueError('Unexpected auxiliary file')
    return name


def _trim(root):
    items = sorted((p.lstat().st_mtime, p) for p in root.glob('*.ocp') if len(p.stem) == 64 and all(ch in '0123456789abcdef' for ch in p.stem))
    used = 0
    for i, (modified, file) in enumerate(reversed(items)):
        size = file.lstat().st_size
        if i >= 4 or used + size > 128 * _MIB or time.time() - modified > 86400:
            file.unlink(missing_ok=True)
        else:
            used += size


def save(main, info, seed, pdf):
    """Called by the map worker with its own export of the same generation."""
    if not info.comparable or info.strict or not info.graph or not seed or not info.sync.boundaries:
        return
    temp = None
    try:
        root = _folder(main)
        if not root:
            return
        names = [(p.as_posix(), len(data)) for p, data in seed.items()]
        if any(_aux(main, name) not in seed for name, _ in names):
            return
        index = info.sync
        meta = json.dumps(dict(key=_signature(main, info.stamp), rules=sorted(info.rules),
                               cwd=str(index.cwd), aux=names, sync=len(index.packed),
                               trace=len(index.boundaries), pdf=pdf.stat().st_size),
                          separators=(',', ':')).encode()
        if len(meta) > _MIB:
            return
        digest = hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=root, delete=False) as out:
            temp = Path(out.name)

            def emit(data):
                digest.update(data)
                out.write(data)

            emit(_HEADER.pack(_MAGIC, len(meta)))
            emit(meta)
            for data in seed.values():
                emit(data)
            emit(index.packed)
            emit(index.boundaries)
            with pdf.open('rb') as source:
                for block in iter(lambda: source.read(_MIB), b''):
                    emit(block)
            out.write(digest.digest())
            if out.tell() > _LIMIT:
                return
        temp.replace(_path(root, main))
        _trim(root)
    except (OSError, ValueError, TypeError, OverflowError):
        pass
    finally:
        if temp:
            with suppress(OSError):
                temp.unlink(missing_ok=True)


def load(main, stamp):
    """Return a fresh PDF path and source map only after checking the entire record."""
    if not stamp or len(stamp) < 2 or os.getenv('OPENCOCONUT_PREAMBLE') == '0':
        return
    try:
        root = _folder(main)
        if not root:
            return
        path = _path(root, main)
        with open(path, 'rb', opener=build_graph._open_source) as inp:
            st = os.fstat(inp.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                    or st.st_mode & 0o077 or st.st_size > _LIMIT):
                return
            header = inp.read(_HEADER.size)
            magic, length = _HEADER.unpack(header)
            if magic != _MAGIC or length > _MIB:
                return
            raw = inp.read(length)
            meta = json.loads(raw)
            if meta['key'] != _signature(main, stamp):
                return
            digest = hashlib.sha256(header + raw)

            def take(n, limit):
                if type(n) != int or not 0 <= n <= limit:
                    raise ValueError('Invalid checkpoint length')
                data = inp.read(n)
                if len(data) != n:
                    raise ValueError('Incomplete checkpoint')
                digest.update(data)
                return data

            if not 1 <= len(meta['aux']) <= 512 or not 1 <= len(meta['rules']) <= 10000:
                return
            rules = frozenset(_local(n).as_posix() for n in meta['rules'])
            seed = {}
            remaining = 8 * _MIB
            for name, length in meta['aux']:
                seed[_aux(main, name)] = take(length, remaining)
                remaining -= length
            if Path(main.stem + '.aux') not in seed or len(seed) != len(meta['aux']):
                return
            packed = take(meta['sync'], synctex._PACKED)
            boundaries = take(meta['trace'], 4096 * 8)
            if (not Path(meta['cwd']).is_absolute() or not packed.startswith(b'\x1f\x8b\x08')
                    or not boundaries or len(boundaries) % 8):
                return
            index = synctex.Index(secrets.token_hex(16), Path(meta['cwd']), packed, boundaries)
            data = take(meta['pdf'], 32 * _MIB)
            if (inp.read(33) != digest.digest() or not data.startswith(b'%PDF-')
                    or not data.rstrip().endswith(b'%%EOF')):
                return
            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as output:
                try:
                    output.write(data)
                    output.flush()
                except OSError:
                    Path(output.name).unlink(missing_ok=True)
                    raise
            return Path(output.name), seed, index, rules
    except (OSError, ValueError, KeyError, OverflowError, RecursionError, TypeError, struct.error):
        return
