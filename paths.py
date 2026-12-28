"""Shared per-user locations, launcher paths and portable project names."""
import re
import shutil
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def state_dir():
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/OpenOverleaf'
    if sys.platform == 'win32':
        return Path.home() / 'AppData/Local/OpenOverleaf'
    return Path.home() / '.local/state/OpenOverleaf'


def projects_dir():
    return Path.home() / 'OpenOverleaf Projects'


def engine_path():
    binary = BASE / ('engine.exe' if sys.platform == 'win32' else 'engine')
    if binary.is_file():
        return binary
    return Path(shutil.which('tectonic') or binary)


def safe_stem(name):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', name[:60]).strip('. ') or 'Project'
    if re.match(r'^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)', stem, re.I):
        stem = '-' + stem
    return stem
