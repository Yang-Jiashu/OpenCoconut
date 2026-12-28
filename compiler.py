"""Serialized Tectonic builds with bounded, process-local caches."""
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple, Optional

from paths import engine_path

_ENGINE = engine_path().resolve()
_LOCK = threading.Lock()
_AUX = ('.aux', '.toc', '.out', '.lof', '.lot', '.nav', '.snm')
_CACHE_LIMIT = 8 * 1024 * 1024
_seed = {}
_result = None


class Build(NamedTuple):
    # A missing path means the browser already displays these exact bytes.
    path: Optional[Path]
    etag: Optional[str]


class _LastBuild(NamedTuple):
    main: Path
    comparable: bool
    stamp: Optional[dict]
    minute: int
    pdf: Optional[bytes]
    etag: Optional[str]


def _stamp(root):
    """Watch additions, removals, atomic replacements and external edits too."""
    files = {}
    folders = [root]
    budget = 64 * 1024 * 1024
    try:
        while folders:
            with os.scandir(folders.pop()) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    if (len(files) >= 10000 or getattr(info, 'st_reparse_tag', 0)
                            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
                        return None
                    # On Windows, ctime is creation time and mtime can be restored
                    # by a sync client. Include contents on filesystems with that risk.
                    key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    if stat.S_ISDIR(info.st_mode):
                        folders.append(entry.path)
                    elif os.name == 'nt':
                        budget -= info.st_size
                        if budget < 0:
                            return None
                        digest = hashlib.sha256()
                        with open(entry.path, 'rb') as stream:
                            for data in iter(lambda: stream.read(256 * 1024), b''):
                                digest.update(data)
                        key += (digest.digest(),)
                    files[entry.path] = key
    except OSError:
        return None
    return files


def _local_dependencies(out, deps):
    # Tectonic writes relative inputs under the absolute output prefix in
    # --makefile-rules. Unrecognized layouts and external inputs cannot be
    # reproduced reliably by a shadow tree.
    if not deps.is_file() or deps.stat().st_size > 1024 * 1024:
        return False
    raw = deps.read_bytes().replace(b'\\', b'/')
    if b'../' in raw or b' : ' not in raw:
        return False
    prefix = (out.as_posix() + '/').encode('utf8')
    return all(line.strip().startswith(prefix) for line in raw.splitlines()[1:] if line.strip())


def _snapshot(out, main, deps):
    if not _local_dependencies(out, deps):
        return {}
    budget = _CACHE_LIMIT
    files = {}
    primary = {main.with_suffix(s).name for s in (*_AUX, '.bbl')}
    for path in out.rglob('*'):
        rel = path.relative_to(out)
        if path.suffix != '.aux' and str(rel) not in primary:
            continue
        if not path.is_file() or path.is_symlink():
            continue
        budget -= path.stat().st_size
        if budget < 0 or len(files) >= 512:
            return {}
        files[rel] = path.read_bytes()
    return files


def _shadow(root, shadow, files):
    # Tectonic reads auxiliary files beside the input, never in --outdir.
    # Link sources and large figures without copying or writing to them.
    shadow.mkdir()
    for rel, data in files.items():
        dest = shadow / rel
        if not (root / rel.parent).is_dir():
            continue
        if rel.suffix == '.bbl' and (root / rel).exists():
            continue  # Respect manuscripts with an author-supplied bibliography.
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    folders = [Path('.')]
    links = 0
    copy_only = False
    budget = 48 * 1024 * 1024
    while folders:
        rel = folders.pop()
        for source in (root / rel).iterdir():
            dest = shadow / rel / source.name
            if dest.is_dir():
                folders.append(rel / source.name)
            elif not dest.exists():
                links += 1
                if links > 2048:
                    raise OSError('Too many links for incremental compilation')
                if not copy_only:
                    try:
                        dest.symlink_to(source, target_is_directory=source.is_dir())
                        continue
                    except (OSError, NotImplementedError):
                        # Some Windows accounts cannot create symlinks. Copy
                        # small workspaces into the disposable shadow instead.
                        copy_only = True
                info = source.lstat()
                if getattr(info, 'st_reparse_tag', 0) or source.is_symlink():
                    raise OSError('Cannot mirror links')
                if source.is_dir():
                    dest.mkdir()
                    folders.append(rel / source.name)
                else:
                    budget -= info.st_size
                    if budget < 0 or not stat.S_ISREG(info.st_mode):
                        raise OSError('Cannot mirror workspace')
                    shutil.copyfile(source, dest)
    return shadow


def _export(pdf):
    # Each response owns its path, even during simultaneous HTTP downloads.
    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp:
        path = Path(tmp.name)
    try:
        if isinstance(pdf, bytes):
            path.write_bytes(pdf)
        else:
            os.replace(pdf, path)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def _complete(pdf):
    if not pdf.is_file():
        return False
    with pdf.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            return False
        stream.seek(max(0, pdf.stat().st_size - 1024))
        return stream.read().rstrip().endswith(b'%%EOF')


def _can_compare(out, main, seed):
    # Only BibTeX runs require an unconditional second TeX pass. Leave the
    # normal convergence algorithm alone for all other document types.
    return (Path(main.with_suffix('.aux').name) in seed
            and Path(main.with_suffix('.bbl').name) in seed
            and not main.with_suffix('.bbl').exists()
            and all(p.relative_to(out) in seed or p == out / main.with_suffix('.pdf').name
                    for p in out.rglob('*') if p.is_file()))


def _compile(main, warm, probe, deadline, work):
    # A single pass is conclusive only at a fixed point: ALL auxiliary files,
    # including the newly generated bibliography, must be byte-for-byte equal.
    # Otherwise run the normal multi-pass engine, with clean retry on failure.
    for mode in ('probe', 'warm', 'clean'):
        if mode != 'clean' and not warm:
            continue
        if mode == 'probe' and (not probe or main.with_suffix('.bbl').exists()):
            continue
        tmp = work / mode
        tmp.mkdir()
        out = tmp / 'output'
        out.mkdir()
        deps = tmp / 'deps'
        cwd = main.parent
        args = [str(_ENGINE), '--untrusted', '-k']
        if mode == 'clean':
            for suffix in _AUX:
                args.extend(['--hide', main.with_suffix(suffix).name])
        else:
            try:
                cwd = _shadow(cwd, tmp / 'inputs', warm)
            except (OSError, NotImplementedError):
                warm = {}
                continue
            if mode == 'probe':
                args.extend(['-r', '0'])
        args.extend(['--makefile-rules', str(deps), '-o', str(out), '--', main.name])
        with tempfile.TemporaryFile() as log:
            run = subprocess.run(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                 timeout=deadline - time.monotonic())
            pdf = out / main.with_suffix('.pdf').name
            if run.returncode or not _complete(pdf):
                if mode != 'clean':
                    # A changed template may invalidate old .aux macros.
                    warm = {}
                    continue
                log.seek(max(0, log.tell() - 10000))
                raise ValueError(log.read().decode(errors='replace') or '没有生成完整 PDF')
        try:
            seed = _snapshot(out, main, deps)
            comparable = _can_compare(out, main, seed)
        except OSError:
            seed, comparable = {}, False
        if mode == 'probe' and (not comparable or seed != warm):
            # Newly computed labels are a better seed for the next pass.
            warm = seed
            continue
        return pdf, seed, comparable


def build(main: Path, *, force=False, displayed=None) -> Build:
    """A forced build bypasses both caches. The caller unlinks nonempty paths."""
    global _seed, _result
    main = main.resolve(strict=True)
    with _LOCK:
        stamp = _stamp(main.parent)
        minute = int(time.time() // 60)
        previous = _result if not force and _result and _result.main == main else None
        if (previous and previous.pdf and stamp is not None and stamp == previous.stamp
                and minute == previous.minute):
            return Build(None if displayed == previous.etag else _export(previous.pdf), previous.etag)
        warm = _seed if previous else {}
        probe = previous is not None and previous.comparable
        with tempfile.TemporaryDirectory() as work:
            pdf, seed, comparable = _compile(main, warm, probe, time.monotonic() + 600, Path(work))
            if stamp is not None and stamp != _stamp(main.parent):
                raise ValueError('项目在编译期间发生变化，请重新编译。')
            cached = tag = None
            if stamp is not None and seed and pdf.stat().st_size <= _CACHE_LIMIT:
                cached = pdf.read_bytes()
                tag = '"' + hashlib.sha256(cached).hexdigest() + '"'
            result = Build(_export(pdf), tag)
            _seed = seed
            _result = _LastBuild(main, comparable, stamp, minute, cached, tag)
            return result


def compile_pdf(main: Path, *, force=False) -> Path:
    """Return a complete PDF. The caller must unlink it when done."""
    return build(main, force=force).path
