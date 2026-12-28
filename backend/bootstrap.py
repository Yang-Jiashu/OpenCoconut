"""Download only the pinned binaries and browser assets needed by this host."""
import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from .paths import BASE, VENDOR, engine_path

VERSION = '0.17.0'
RELEASE = 'https://github.com/tectonic-typesetting/tectonic/releases/download/tectonic%400.17.0/'
ENGINES = {
    ('darwin', 'arm64'): ('aarch64-apple-darwin.tar.gz',
        'a3f1cac7c5678f01661a92212f58480ae3b0634115d880dbc59e2953ded45667'),
    ('darwin', 'x86_64'): ('x86_64-apple-darwin.tar.gz',
        '7c90ef5b6ddb1eb1937e4337add5237b79338e4b9676459fa91187d24d6cdf80'),
    ('win32', 'x86_64'): ('x86_64-pc-windows-msvc.zip',
        'f61ce51f0b0ade1015b7de7ef368541c5424e9756ecbd0d7af97d6d48030845f'),
    ('linux', 'x86_64'): ('x86_64-unknown-linux-musl.tar.gz',
        '8533d07f9ccbd7a65824b9e0459041bca34af1eb33daba48f59215593753a3b7'),
    ('linux', 'arm64'): ('aarch64-unknown-linux-musl.tar.gz',
        'b10954a95404f3ab2328d2fa59a5ebab8e657f893fab096f98be8db7c0c979b8')
}
BROWSER = [
    ('https://registry.npmjs.org/codemirror/-/codemirror-5.65.16.tgz',
     '396119102b345fc7a91b33fe395bf6b09fbf5703faf16e84a2241533919d6d39', {
        'package/lib/codemirror.js': 'cm.js',
        'package/lib/codemirror.css': 'codemirror.min.css',
        'package/mode/stex/stex.js': 'stex.js'}),
    ('https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-3.11.174.tgz',
     '11402926f38e7d5c71e63f4c3fdcfcb9172afd5bd202900994cecfa8ee7a98c4', {
        'package/build/pdf.min.js': 'pdf.min.js',
        'package/build/pdf.worker.min.js': 'worker.js'})
]

KATEX_URL = 'https://registry.npmjs.org/katex/-/katex-0.19.4.tgz'
KATEX_SHA256 = '7f8e10ce07b7eaf55bbe41e2e10e936fccbd153b936215c6cbf8b58f3ac4e9e7'
KATEX_FILES_SHA256 = '1e64f46bc0a4e4c7a90081b0906bfe806b1eb9aa60ac8fdfe71a7961addcc20f'
_FONTS = (
    'AMS-Regular', 'Caligraphic-Bold', 'Caligraphic-Regular', 'Fraktur-Bold',
    'Fraktur-Regular', 'Main-Bold', 'Main-BoldItalic', 'Main-Italic', 'Main-Regular',
    'Math-BoldItalic', 'Math-Italic', 'SansSerif-Bold', 'SansSerif-Italic',
    'SansSerif-Regular', 'Script-Regular', 'Size1-Regular', 'Size2-Regular',
    'Size3-Regular', 'Size4-Regular', 'Typewriter-Regular',
)
KATEX_ASSETS = frozenset({'katex/katex.min.js', 'katex/katex.min.css'} |
                         {f'katex/fonts/KaTeX_{font}.woff2' for font in _FONTS})
KATEX_MEMBERS = {'package/dist/' + name.removeprefix('katex/'): name for name in KATEX_ASSETS}
KATEX_MEMBERS['package/LICENSE'] = 'katex/LICENSE'


def katex_ready():
    # Hash installed files in sorted path order to detect incomplete installs
    # and refresh older versions without contacting npm on every startup.
    digest = hashlib.sha256()
    try:
        base = VENDOR.resolve()
        for name in sorted(KATEX_MEMBERS.values()):
            path = base / name
            if path.resolve() != path or not path.is_file() or path.stat().st_size > 1024 * 1024:
                return False
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    except (OSError, RuntimeError):
        return False
    return digest.hexdigest() == KATEX_FILES_SHA256


def target(system, machine):
    machine = machine.lower()
    machine = {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(machine, machine)
    try:
        return ENGINES[system, machine]
    except KeyError:
        raise RuntimeError(f'No prebuilt engine for {system}/{machine}. Install tectonic on PATH first.')


def download(url, dest, expected, *, optional=False):
    print('Downloading', url.rsplit('/', 1)[-1], flush=True)
    attempts = 1 if optional else 3
    for attempt in range(attempts):
        try:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=5 if optional else 60) as response, dest.open('wb') as f:
                for chunk in iter(lambda: response.read(256 * 1024), b''):
                    if optional and f.tell() + len(chunk) > 4 * 1024 * 1024:
                        raise RuntimeError('Optional package exceeds the download limit')
                    digest.update(chunk)
                    f.write(chunk)
            if digest.hexdigest() != expected:
                raise RuntimeError(f'Checksum mismatch: {url}. No files from this archive installed.')
            return
        except OSError:
            if attempt + 1 == attempts:
                raise
            time.sleep(2 ** attempt)


def install(url, digest, members, *, optional=False):
    # Only copy named members, never extract arbitrary archive paths.
    VENDOR.mkdir(exist_ok=True)
    base = VENDOR.resolve()
    with tempfile.TemporaryDirectory(dir=VENDOR) as tmp:
        folder = Path(tmp)
        archive = folder / 'download'
        download(url, archive, digest, optional=optional)
        zipped = url.endswith('.zip')
        pkg = zipfile.ZipFile(archive) if zipped else tarfile.open(archive, 'r:gz')
        with pkg:
            for name, output in members.items():
                if Path(output).anchor or '..' in Path(output).parts:
                    raise ValueError('Invalid asset destination')
                if not zipped and not pkg.getmember(name).isfile():
                    raise ValueError(f'Expected a regular file: {name}')
                (folder/output).parent.mkdir(parents=True, exist_ok=True)
                with (pkg.open(name) if zipped else pkg.extractfile(name)) as src:
                    with (folder/output).open('wb') as dest:
                        shutil.copyfileobj(src, dest, 256 * 1024)
                if output == 'engine':
                    (folder/output).chmod(0o755)
        for output in members.values():
            parent = (base/output).parent
            if parent.resolve() != parent:
                raise ValueError('Refusing to install through a linked directory')
            parent.mkdir(parents=True, exist_ok=True)
            os.replace(folder/output, base/output)


def _reuse_legacy(names):
    """Make an offline upgrade possible without changing the old installation."""
    for name in names:
        old, dest = BASE / name, VENDOR / name
        if dest.exists() or not old.is_file() or old.resolve() != old or not old.stat().st_size:
            continue
        if dest.parent.resolve() != dest.parent:
            raise ValueError('Refusing to install through a linked directory')
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=VENDOR) as tmp:
            staged = Path(tmp) / 'asset'
            shutil.copy2(old, staged)
            os.replace(staged, dest)


def ensure():
    for url, digest, members in BROWSER:
        _reuse_legacy(members.values())
        if any(not (VENDOR/name).is_file() or not (VENDOR/name).stat().st_size
               for name in members.values()):
            install(url, digest, members)
    _reuse_legacy(['engine.exe' if sys.platform == 'win32' else 'engine'])
    engine = engine_path()
    if not engine.is_file():
        asset, digest = target(sys.platform, platform.machine())
        binary = 'tectonic.exe' if sys.platform == 'win32' else 'tectonic'
        install(RELEASE + 'tectonic-' + VERSION + '-' + asset, digest, {binary:engine.name})
    subprocess.run([str(engine), '--version'], check=True, timeout=20)
    if not katex_ready():
        try:
            _reuse_legacy(KATEX_MEMBERS.values())
            if not katex_ready():
                install(KATEX_URL, KATEX_SHA256, KATEX_MEMBERS, optional=True)
            if not katex_ready():
                raise RuntimeError('Installed KaTeX files failed verification')
        except Exception as error:
            # Math hints are optional. Local editing and Tectonic still work offline.
            print(f'Optional KaTeX preview unavailable ({error}). Continuing without it.', file=sys.stderr)
