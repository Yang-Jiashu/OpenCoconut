"""Record Tectonic's actual local inputs after a successful full compilation.

Only authorize a replay when the file namespace is identical. A new file can
change TeX's search result, even if the previous run never opened that name.
No path from a makefile is ever opened directly.
"""
import hashlib
import os
import re
from typing import NamedTuple

_MAX_RULES = 1024 * 1024
_MAX_TEXT = 16 * 1024 * 1024
_VOLATILE = (b'filemoddate', b'creationdate', b'elapsedtime', b'randomseed',
             b'uniformdeviate', b'normaldeviate')
_MEDIA = ('.pdf', '.jpg', '.jpeg', '.png', '.eps', '.gif', '.bmp',
          '.ttf', '.otf', '.pfb', '.woff', '.woff2')
_SOURCE = ('.tex', '.ltx', '.cls', '.sty')


def inputs(main, out, rules):
    """Parse only the one-rule, one-path-per-continuation format Tectonic emits."""
    if not rules.is_file() or rules.stat().st_size > _MAX_RULES:
        return None
    raw = rules.read_bytes().decode('utf-8').replace('\r\n', '\n').rstrip('\n')
    lines = raw.split(' \\\n')
    if not lines or len(lines) > 10000 or ' : ' not in lines[0]:
        return None
    outputs, name = lines[0].rsplit(' : ', 1)
    if not outputs or name != main.name or '\n' in outputs:
        return None
    # A TeX input that was also written is omitted on the right hand
    # side as a circular dependency. It must not be classified as unused.
    if re.search(r'\.tex(?:\s|$)', outputs, re.I):
        return None
    prefix = '  ' + out.as_posix() + '/'
    names = {name}
    for line in lines[1:]:
        if os.name == 'nt':
            line = line.replace('\\', '/')
        if not line.startswith(prefix):
            return None
        name = line[len(prefix):]
        if (not name or any(part in ('', '.', '..') for part in name.split('/'))
                or any(c in name for c in ('\\', ':', '\n', '\r', '\0'))):
            return None
        names.add(name)
    return names


class Graph(NamedTuple):
    # Absolute keys must match the directory scan, including case and spelling.
    sources: dict
    unused: frozenset

    def matches(self, original, current, digests):
        if not original or not current or original.keys() != current.keys():
            return False
        for path, key in current.items():
            if original[path] == key:
                continue
            if key[0] == 'dir' or original[path][0] == 'dir':
                return False
            if path in self.unused:
                continue
            digest = self.sources.get(path)
            if digest is None or key[2] != original[path][2]:
                return False
            if path not in digests:
                digests[path] = _hash(path, key[2])
            if digest != digests[path]:
                return False
        return True


def _open_source(name, flags):
    return os.open(name, flags | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))


def _hash(name, size):
    if size > _MAX_TEXT:
        return None
    with open(name, 'rb', opener=_open_source) as stream:
        raw = stream.read(size + 1)
    lower = raw.lower()
    if len(raw) != size or any(token in lower for token in _VOLATILE):
        return None
    return hashlib.sha256(raw).digest()


def capture(main, rules, stamp, previous=None):
    """Remember source and template digests for undo, with stamps for assets and data."""
    if not rules or not stamp:
        return None
    active = {str(main.parent / name) for name in rules}
    # Includes aliases, untracked resources and generated image overlays. A
    # conservative all-source fingerprint can still service exact undo.
    exact = (not active.issubset(stamp) or str(main.with_suffix('.bbl')) in stamp
             or any(name.endswith('.png') for name in stamp))
    required, unused = {}, set()
    budget = _MAX_TEXT
    old = previous and previous.graph
    for name, key in stamp.items():
        if key[0] == 'dir':
            continue
        lower = name.lower()
        source = lower.endswith(_SOURCE)
        # An overlay can hide the dependency on the original class or style.
        # In exact mode fingerprint it too, but never mark an unlisted
        # template as unused. A change to its bytes must force typesetting.
        if name not in active and not (exact and source):
            if lower.endswith('.tex'):
                unused.add(name)
            continue
        if lower.endswith(_MEDIA):
            continue
        budget -= key[2]
        if budget < 0:
            return None
        if old and name in old.sources and previous.stamp.get(name) == key:
            required[name] = old.sources[name]
        else:
            # Check other active text files for volatile macros too, but
            # only source files can replay after their timestamp changes.
            digest = _hash(name, key[2])
            if digest is None:
                return None
            if source:
                required[name] = digest
    return Graph(required, frozenset(unused))
