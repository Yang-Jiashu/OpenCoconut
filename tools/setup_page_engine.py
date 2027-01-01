"""Install the optional PDF page engine for this Python interpreter only."""
import argparse
from importlib.util import find_spec
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile


_VERSION = '9.11.0'


def destination():
    tag = f'{sys.implementation.cache_tag}-{sys.platform}-{platform.machine()}'
    return Path(__file__).resolve().parents[1] / 'vendor' / 'page-engine' / tag


def _installer():
    if find_spec('pip') is not None:
        return [sys.executable, '-m', 'pip', 'install']
    uv = shutil.which('uv')
    if uv:
        return [uv, 'pip', 'install', '--python', sys.executable]
    raise RuntimeError('Install pip for this Python interpreter or put uv on PATH.')


def _check(folder):
    # Ignore site packages, PYTHONPATH and the current directory so a global
    # installation cannot hide missing or incompatible native wheels.
    code = """
import io, sys
sys.path.insert(0, sys.argv[1])
import pikepdf
if pikepdf.__version__ != sys.argv[2]:
    raise RuntimeError('Unexpected pikepdf version')
stream = io.BytesIO()
with pikepdf.Pdf.new() as pdf:
    pdf.add_blank_page()
    pdf.save(stream)
stream.seek(0)
with pikepdf.Pdf.open(stream) as pdf:
    if len(pdf.pages) != 1:
        raise RuntimeError('PDF round trip failed')
"""
    subprocess.run([sys.executable, '-I', '-S', '-B', '-c', code, str(folder), _VERSION],
                   check=True)


def install():
    target = destination()
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise RuntimeError(f'Refusing to replace {target}')
    if target.exists() and any(target.iterdir()):
        try:
            _check(target)
        except subprocess.CalledProcessError:
            raise RuntimeError(f'Existing installation failed validation. Preserved {target}') from None
        print('Page engine already installed in', target)
        return

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        staging = Path(work) / 'packages'
        subprocess.run([*_installer(), '--only-binary=:all:', '--target', str(staging),
                        f'pikepdf=={_VERSION}'], check=True)
        _check(staging)
        if target.exists():
            target.rmdir()  # Only an empty directory can be removed.
        staging.rename(target)
    print('Installed page engine in', target)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        install()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as err:
        parser.exit(1, f'Page engine setup failed. {err}\n')
