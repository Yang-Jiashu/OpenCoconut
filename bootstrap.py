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

from paths import BASE, engine_path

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


def target(system, machine):
    machine = machine.lower()
    machine = {'amd64': 'x86_64', 'aarch64': 'arm64'}.get(machine, machine)
    try:
        return ENGINES[system, machine]
    except KeyError:
        raise RuntimeError(f'No prebuilt engine for {system}/{machine}. Install tectonic on PATH first.')


def download(url, dest, expected):
    print('Downloading', url.rsplit('/', 1)[-1], flush=True)
    for attempt in range(3):
        try:
            digest = hashlib.sha256()
            with urllib.request.urlopen(url, timeout=60) as response, dest.open('wb') as f:
                for chunk in iter(lambda: response.read(256 * 1024), b''):
                    digest.update(chunk)
                    f.write(chunk)
            if digest.hexdigest() != expected:
                raise RuntimeError(f'Checksum mismatch: {url}. No files from this archive installed.')
            return
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2 ** attempt)


def install(url, digest, members):
    # Only copy named members, never extract arbitrary archive paths.
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        folder = Path(tmp)
        archive = folder / 'download'
        download(url, archive, digest)
        zipped = url.endswith('.zip')
        pkg = zipfile.ZipFile(archive) if zipped else tarfile.open(archive, 'r:gz')
        with pkg:
            for name, output in members.items():
                with (pkg.open(name) if zipped else pkg.extractfile(name)) as src:
                    with (folder/output).open('wb') as dest:
                        shutil.copyfileobj(src, dest, 256 * 1024)
                if output == 'engine':
                    (folder/output).chmod(0o755)
        for output in members.values():
            os.replace(folder/output, BASE/output)


def ensure():
    for url, digest, members in BROWSER:
        if any(not (BASE/name).is_file() or not (BASE/name).stat().st_size
               for name in members.values()):
            install(url, digest, members)
    engine = engine_path()
    if not engine.is_file():
        asset, digest = target(sys.platform, platform.machine())
        binary = 'tectonic.exe' if sys.platform == 'win32' else 'tectonic'
        install(RELEASE + 'tectonic-' + VERSION + '-' + asset, digest, {binary:engine.name})
    subprocess.run([str(engine), '--version'], check=True, timeout=20)
