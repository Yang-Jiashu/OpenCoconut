"""Replay a bounded layout of a disposable TeX input tree.

The caller supplies compiler._stamp's validated namespace and still checks the
stamp after typesetting. A plan owns no content, handles or temporary paths.
Every execution links live sources and fills write slots from this build.
"""
import os
import shutil
from functools import lru_cache
from pathlib import Path


_MAX_NAMES = 10000
_MAX_SLOTS = 1024
_MAX_CHARS = 256 * 1024
_MAX_LINKS = 2048


def status():
    """Report process-wide lookup counts without disclosing any cached paths."""
    cache = _plan.cache_info()
    return dict(enabled=os.environ.get('OPENCOCONUT_GRAPH') != '0',
                hits=cache.hits, misses=cache.misses, size=cache.currsize, capacity=cache.maxsize)


@lru_cache(maxsize=4)
def _plan(root, names, directories, seed, overrides):
    """Compile the directory, write and link instructions for this shape."""
    prefix = os.path.join(root, '')
    branches = {root}
    writes = {}
    for key in seed | overrides:
        rel = Path(key)
        if (not rel.parts or rel.anchor or '..' in rel.parts or rel.parts[0] == '.opencoconut'
                or str(rel) != key):
            return
        dest = prefix + key
        if dest in directories:
            return
        parent = os.path.dirname(dest)
        if parent != root and parent not in directories:
            continue  # As in _shadow, ignore auxiliary files of removed chapters.
        if rel.suffix == '.bbl' and dest in names and key not in overrides:
            continue  # The author's bibliography wins over the previous output.
        writes[dest] = rel
        while parent not in branches:
            if parent not in directories:
                return
            branches.add(parent)
            parent = os.path.dirname(parent)

    links = []
    for name in names:
        if not name.startswith(prefix):
            return
        if name in branches or name in writes or os.path.dirname(name) not in branches:
            continue  # Unmodified subtrees need just one directory link.
        rel = Path(name[len(prefix):])
        if (not rel.parts or rel.anchor or '..' in rel.parts or rel.parts[0] == '.opencoconut'
                or len(links) >= _MAX_LINKS):
            return
        links.append((rel, name, name in directories))
    # Lexical order places each parent before all its descendants.
    mkdir = tuple(Path(p[len(prefix):]) for p in sorted(branches - {root}))
    return mkdir, tuple(writes.values()), tuple(links)


def materialize(root, shadow, files, overlay, stamp):
    """Return True for a complete fresh tree, False for the ordinary fallback."""
    overlay = overlay or {}
    if (not stamp or not root.is_absolute() or len(stamp) > _MAX_NAMES
            or len(files) + len(overlay) > _MAX_SLOTS
            or shadow == root or root in shadow.parents):
        return False
    # Use exact path spellings even on case-insensitive hosts. Stamp values
    # other than directory markers do not affect a layout of live links.
    seed = frozenset(map(str, files))
    overrides = frozenset(map(str, overlay))
    if (sum(map(len, stamp)) + sum(map(len, seed)) + sum(map(len, overrides)) > _MAX_CHARS):
        return False
    dirs = frozenset(name for name, key in stamp.items() if key == ('dir',))
    plan = _plan(str(root), frozenset(stamp), dirs, seed, overrides)
    if plan is None:
        return False
    mkdir, writes, links = plan
    try:
        shadow.mkdir()
    except OSError:
        return False  # Never clean up a caller-owned directory.
    complete = False
    try:
        # Finish all writes before creating links. A collision must never
        # redirect a write through a link into the original manuscript.
        for rel in mkdir:
            (shadow / rel).mkdir()
        for rel in writes:
            with (shadow / rel).open('xb') as stream:
                stream.write(overlay[rel] if rel in overlay else files[rel])
        for rel, source, directory in links:
            (shadow / rel).symlink_to(source, target_is_directory=directory)
        complete = True
        return True
    except (OSError, ValueError, NotImplementedError):
        return False  # Includes Windows installations without link permission.
    finally:
        if not complete:
            shutil.rmtree(shadow)
