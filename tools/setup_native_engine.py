"""Build and test the optional OpenCoconut XeTeX executable on macOS or Linux.

Requires Cargo, a C/C++ toolchain, patch, pkg-config and development libraries.
See tools/native_build/README.md. Leaves the stock vendor/engine untouched.
"""
import argparse
import gzip
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import urlopen


BASE = Path(__file__).resolve().parents[1]
NATIVE = BASE / 'native' / 'xetex'
DEST = BASE / 'vendor' / 'page-engine'
TECTONIC = ('https://codeload.github.com/tectonic-typesetting/tectonic/tar.gz/'
            'refs/tags/tectonic%400.17.0',
            '30adda98f67dd5389844f6023adeeb54b5475c17a54b777900644468fbc9765d')
HARFBUZZ = ('https://codeload.github.com/harfbuzz/harfbuzz/tar.gz/'
            '894a1f72ee93a1fd8dc1d9218cb3fd8f048be29a',
            '17eda8a9861d347a6e95cd2b3112301ce90dcc649b0e96623cc89c6ca4180e66')


def unpack(archive, target, spec):
    """Only extract regular files from an authenticated, single-root snapshot."""
    url, expected = spec
    if not archive.exists():
        print('Fetching', url, flush=True)
        with urlopen(url, timeout=90) as response, archive.open('xb') as out:
            shutil.copyfileobj(response, out)
    with archive.open('rb') as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError(f'SHA-256 mismatch for {archive.name}')
    with tarfile.open(archive, 'r:gz') as snapshot:
        for entry in snapshot:
            if not entry.isfile():
                continue
            path = Path(entry.name)
            if path.is_absolute() or '..' in path.parts or len(path.parts) < 2:
                raise ValueError('Invalid source path')
            new = target.joinpath(*path.parts[1:])
            new.parent.mkdir(exist_ok=True, parents=True)
            with snapshot.extractfile(entry) as src, new.open('xb') as dst:
                shutil.copyfileobj(src, dst)


def prepare(work, archives):
    source = work / 'tectonic'
    unpack(archives / 'tectonic.tar.gz', source, TECTONIC)
    unpack(archives / 'harfbuzz.tar.gz', source / 'crates/bridge_harfbuzz/harfbuzz', HARFBUZZ)
    for name in ('engine.patch', 'dvipdfmx.patch'):
        with (NATIVE / name).open('rb') as patch:
            subprocess.run(['patch', '-p1', '-f', '-F', '0'], cwd=source, stdin=patch, check=True)
    for name in ('oc_boundary.h', 'oc_snapshot.h'):
        shutil.copyfile(NATIVE / name, source / 'crates/engine_xetex/xetex' / name)
    return source


def smoke(binary, work, offline=False):
    """Exercise both complete output and a bounded cut on synthetic input."""
    version = subprocess.check_output([binary, '--version'], text=True).strip()
    if version != 'Tectonic 0.17.0':
        raise ValueError(f'Unexpected Tectonic version {version}')
    trace, limit = work / 'trace.bin', work / 'limit.bin'
    env = dict(os.environ, OC_XETEX_TRACE_V1=str(trace))
    env.pop('OC_XETEX_CUT_V1', None)
    env.pop('OC_XETEX_FOCUS_V1', None)
    project = work / 'test'
    project.mkdir()
    (project / 'check.tex').write_bytes(
        br'\documentclass{article}\begin{document}One\newpage Two\newpage Three\end{document}')
    args = [binary, '--untrusted', '--synctex', '--reruns', '0', 'check.tex']
    if offline:
        args.insert(1, '--only-cached')
    prefix = None
    for pages in (3, 2):
        subprocess.run(args, cwd=project, env=env, check=True, stdin=subprocess.DEVNULL, timeout=120)
        with gzip.open(project / 'check.synctex.gz') as archive:
            actual = len(re.findall(br'(?m)^\{\d+$', archive.read()))
        data = trace.read_bytes()
        if actual != pages or len(data) != 8 * pages or not (project / 'check.pdf').stat().st_size:
            raise ValueError(f'Native self-test expected {pages} pages, got {actual}')
        if pages == 3:
            # The hard cap is page three. Stopping on page two must come
            # from a matching nonzero page-builder state.
            prefix = data[:16]
            limit.write_bytes(struct.pack('=II', 2, 3) + data)
            env['OC_XETEX_CUT_V1'] = str(limit)
            (project / 'check.pdf').unlink()
            (project / 'check.synctex.gz').unlink()
            trace.unlink()
        elif data != prefix or not any(data[-8:]):
            raise ValueError('XeTeX did not reproduce the expected boundary')


def install(archives, offline):
    if sys.platform not in ('darwin', 'linux'):
        raise RuntimeError('The optional engine requires macOS or Linux.')
    required = ['cargo', 'patch', 'pkg-config']
    missing = [name for name in required if not shutil.which(name)]
    if missing:
        raise RuntimeError('Install the missing build tools first: ' + ', '.join(missing))
    target = DEST / 'oc-tectonic'
    DEST.mkdir(parents=True, exist_ok=True)
    if DEST.is_symlink() or target.is_symlink():
        raise RuntimeError(f'Refusing to replace a link in {DEST}')
    with tempfile.TemporaryDirectory() as folder, tempfile.TemporaryDirectory(dir=DEST) as stage:
        work = Path(folder).resolve()
        source = prepare(work, archives or work)
        build = ['cargo', 'build', '--locked', '--release', '--bin', 'tectonic',
                 '--target-dir', work / 'target']
        if offline:
            build.append('--offline')
        subprocess.run(build, check=True, cwd=source)
        candidate = Path(stage) / target.name
        shutil.copy2(work / 'target/release/tectonic', candidate)
        smoke(candidate, work, offline)
        candidate.replace(target)
    print('Installed', target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archives', type=Path, help='Directory with both pinned source archives')
    parser.add_argument('--offline', action='store_true', help='Require local archives, crates and TeX cache')
    args = parser.parse_args()
    if args.archives and not all((args.archives / name).is_file()
                                 for name in ('tectonic.tar.gz', 'harfbuzz.tar.gz')):
        parser.error('--archives needs tectonic.tar.gz and harfbuzz.tar.gz')
    if args.offline and not args.archives:
        parser.error('--offline requires --archives')
    try:
        install(args.archives, args.offline)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError, tarfile.TarError) as err:
        parser.exit(1, f'Native build failed. {err}\n')
