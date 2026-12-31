"""Process-local LRU of TeX auxiliaries and PDF files. Callers hold the build lock."""
import hashlib
import tempfile
from collections import OrderedDict
from contextlib import suppress
from pathlib import Path
from typing import Optional

_MIB = 1024 * 1024
_CHUNK = 256 * 1024


def _copy(source, target, size, digest=None):
    """Bound each read and never publish a partial or growing file."""
    remaining = size
    while remaining:
        block = source.read(min(_CHUNK, remaining))
        if not block or target.write(block) != len(block):
            raise OSError('Incomplete PDF copy')
        if digest is not None:
            digest.update(block)
        remaining -= len(block)
    if source.read(1):
        raise OSError('PDF size changed')
    target.flush()


class _Entry:
    def __init__(self, seed, metadata):
        self.seed = seed
        self.metadata = metadata
        self.figure_labels = None  # Parsed on first lookup, discarded with the seed.
        self.etag = None
        self._pdf = None
        self._size = 0

    def _store_pdf(self, pdf, size):
        try:
            digest = hashlib.sha256()
            with pdf.open('rb') as source:
                self._pdf = tempfile.TemporaryFile()
                _copy(source, self._pdf, size, digest)
            self._size = size
            self.etag = '"' + digest.hexdigest() + '"'
        except (OSError, ValueError):
            self._discard_pdf()

    def _discard_pdf(self):
        if self._pdf is not None:
            with suppress(OSError):
                self._pdf.close()
            self._pdf = None
        self._size = 0
        self.etag = None

    def export(self) -> Optional[Path]:
        """Return an independent caller-owned PDF, or None to request a rebuild."""
        if self._pdf is None:
            return None
        path = None
        try:
            self._pdf.seek(0)
            with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as output:
                path = Path(output.name)
                _copy(self._pdf, output, self._size)
            return path
        except (OSError, ValueError):
            if path is not None:
                with suppress(OSError):
                    path.unlink(missing_ok=True)
            self._discard_pdf()
            return None


class BuildCache:
    """Most recent projects share bounded, separate disk and auxiliary budgets."""

    def __init__(self, max_projects=4, max_disk_bytes=96 * _MIB,
                 max_aux_bytes=16 * _MIB, max_pdf_bytes=32 * _MIB):
        self._entries = OrderedDict()
        if min(max_projects, max_disk_bytes, max_aux_bytes, max_pdf_bytes) < 0:
            raise ValueError('Cache limits cannot be negative')
        self._limit = max_projects
        self._disk_limit = max_disk_bytes
        self._aux_limit = max_aux_bytes
        self._pdf_limit = min(max_pdf_bytes, max_disk_bytes)

    def lookup(self, main) -> Optional[_Entry]:
        entry = self._entries.get(main)
        if entry is not None:
            self._entries.move_to_end(main)
        return entry

    def variants(self, main):
        """Older full builds compete for the same LRU slots as active builds."""
        return [v for k, v in reversed(self._entries.items())
                if isinstance(k, tuple) and k[0] == main]

    def activate(self, main, entry):
        if self._entries.get(main) is not entry:
            del self._entries[main, entry]
            current = self._entries.pop(main, None)
            if current:
                self._entries[main, current] = current
            self._entries[main] = entry

    def store(self, main, pdf: Optional[Path], seed: dict, metadata, *, retain=False) -> _Entry:
        """Keep the original build output untouched, even when caching fails."""
        old = self._entries.pop(main, None)
        if old is not None:
            if retain and old.etag:
                self._entries[main, old] = old
            else:
                old._discard_pdf()
        if not retain:
            for variant in self.variants(main):
                del self._entries[main, variant]
                variant._discard_pdf()
        if not self._limit:
            return _Entry({}, metadata)

        aux = sum(map(len, seed.values()))
        if aux > self._aux_limit:
            # A partial seed could silently change references on the next pass.
            seed, aux, pdf = {}, 0, None
        size = 0
        if pdf is not None and self._pdf_limit:
            with suppress(OSError):
                size = pdf.stat().st_size
            if size > self._pdf_limit:
                size = 0

        # The cache is deliberately small. Recounting also handles exports that
        # invalidated a broken PDF, without a second set of mutable counters.
        disk = sum(item._size for item in self._entries.values())
        used = sum(len(value) for item in self._entries.values() for value in item.seed.values())
        while self._entries and (len(self._entries) >= self._limit
                                 or disk + size > self._disk_limit
                                 or used + aux > self._aux_limit):
            _, victim = self._entries.popitem(last=False)
            disk -= victim._size
            used -= sum(map(len, victim.seed.values()))
            victim._discard_pdf()

        entry = _Entry(dict(seed), metadata)
        if size:
            entry._store_pdf(pdf, size)
        self._entries[main] = entry
        return entry

    def clear(self):
        for entry in self._entries.values():
            entry._discard_pdf()
        self._entries.clear()

    def __del__(self):
        self.clear()
