"""Shared per-user locations, launcher paths and portable project names."""
import re
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
FRONTEND = BASE / 'frontend'
VENDOR = BASE / 'vendor'


def _preferred(current, old):
    """Keep an existing installation in place. Never move a user's files."""
    return old if not current.is_dir() and old.is_dir() else current


def state_dirs():
    if sys.platform == 'darwin':
        parent = Path.home() / 'Library/Application Support'
    elif sys.platform == 'win32':
        parent = Path.home() / 'AppData/Local'
    else:
        parent = Path.home() / '.local/state'
    return parent / 'OpenCoconut', parent / 'OpenOverleaf'


def state_dir():
    return _preferred(*state_dirs())


def project_dirs():
    home = Path.home()
    return home / 'OpenCoconut Projects', home / 'OpenOverleaf Projects'


def projects_dir():
    return _preferred(*project_dirs())


def engine_path():
    binary = VENDOR / ('engine.exe' if sys.platform == 'win32' else 'engine')
    if binary.is_file():
        return binary
    return Path(shutil.which('tectonic') or binary)


def safe_stem(name):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', name[:60]).strip('. ') or 'Project'
    if re.match(r'^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', stem, re.I):
        stem = '-' + stem
    return stem
