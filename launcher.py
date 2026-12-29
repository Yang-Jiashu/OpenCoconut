"""Stable entry point shared by the Windows, macOS and Linux launchers."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def number(text):
    if not isinstance(text, str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,6})(?:\.(?:0|[1-9][0-9]{0,6})){2}', text):
        raise ValueError('Invalid stable version')
    return tuple(map(int, text.split('.')))


def active(root):
    """Only choose a complete, newer payload inside this ZIP installation."""
    if (root / '.git').exists():
        return root
    folder = root / '.opencoconut'
    try:
        version = (folder / 'current').read_text('ascii').strip()
        if number(version) <= number((root / 'VERSION').read_text('ascii').strip()):
            return root
        candidate = folder / 'versions' / version
        if candidate.resolve() != candidate or (candidate / 'VERSION').read_text('ascii').strip() != version:
            return root
        if all((candidate / file).is_file() for file in
               ('backend/cli.py', 'backend/server.py', 'backend/__init__.py', 'frontend/index.html')):
            return candidate
    except (OSError, ValueError):
        pass
    return root
