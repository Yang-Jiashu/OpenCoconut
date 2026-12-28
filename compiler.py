"""One local Tectonic job at a time, with a bounded last-success cache."""

import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from paths import engine_path

_ENGINE = engine_path().resolve()
_LOCK = threading.Lock()
_AUX = ('.aux', '.toc', '.out', '.lof', '.lot', '.nav', '.snm')
_CACHE_LIMIT = 8 * 1024 * 1024
_last_main = None
_seed = {}


def _snapshot(out, main, deps):
    # A shadow root cannot reproduce inputs outside the project. Build these
    # documents in their original directory on every invocation.
    if not deps.is_file() or deps.stat().st_size > 1024 * 1024:
        return {}
    if b'../' in deps.read_bytes().replace(b'\\', b'/'):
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
                dest.symlink_to(source, target_is_directory=source.is_dir())
    return shadow


def _export(pdf):
    # Each request owns its own path, even if a new build starts before the
    # previous HTTP response has finished streaming.
    fd, filename = tempfile.mkstemp(suffix='.pdf')
    os.close(fd)
    try:
        os.replace(pdf, filename)
    except OSError:
        os.unlink(filename)
        raise
    return Path(filename)


def compile_pdf(main: Path) -> Path:
    """Return a fresh PDF. The caller must unlink the result after streaming."""
    global _last_main, _seed
    main = main.resolve(strict=True)
    with _LOCK:
        deadline = time.monotonic() + 600
        warm = _seed if main == _last_main else {}
        for incremental in ([True, False] if warm else [False]):
            with tempfile.TemporaryDirectory() as work:
                tmp = Path(work)
                cwd = main.parent
                args = [str(_ENGINE), '--untrusted', '-k']
                if incremental:
                    try:
                        cwd = _shadow(cwd, tmp / 'inputs', warm)
                    except (OSError, NotImplementedError):
                        # Windows may require extra privileges to create symlinks.
                        # Use the source root unchanged and write into a clean output.
                        continue
                else:
                    for suffix in _AUX:
                        args.extend(['--hide', main.with_suffix(suffix).name])
                out = tmp / 'output'
                out.mkdir()
                deps = tmp / 'deps'
                args.extend(['--makefile-rules', str(deps), '-o', str(out), '--', main.name])
                with tempfile.TemporaryFile() as log:
                    run = subprocess.run(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                         timeout=deadline - time.monotonic())
                    pdf = out / main.with_suffix('.pdf').name
                    if run.returncode or not pdf.is_file():
                        if incremental:
                            continue  # A changed template may invalidate old .aux macros.
                        log.seek(max(0, log.tell() - 10000))
                        raise ValueError(log.read().decode(errors='replace') or '没有生成 PDF')
                try:
                    _seed = _snapshot(out, main, deps)
                except OSError:
                    _seed = {}
                _last_main = main
                return _export(pdf)
