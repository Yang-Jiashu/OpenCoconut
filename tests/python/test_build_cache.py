"""Build cache tests using only temporary, synthetic files and small byte budgets."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import build_cache
from backend.build_cache import BuildCache


class BuildCacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.pdf = self.root / 'paper.pdf'
        self.pdf.write_bytes(b'123456')
        self.seed = {Path('paper.aux'): b'ABCD'}

    def cache(self, **limits):
        cache = BuildCache(**limits)
        self.addCleanup(cache.clear)
        return cache

    def exported(self, entry):
        result = entry.export()
        self.assertIsInstance(result, Path)
        self.addCleanup(result.unlink, missing_ok=True)
        self.assertEqual(result.suffix, '.pdf')
        return result

    def test_snapshot_hash_and_independent_exports(self):
        cache = self.cache()
        payload = b'%PDF-1.5\n' + b'x' * (build_cache._CHUNK + 2) + b'\n%%EOF'
        self.pdf.write_bytes(payload)
        metadata = object()
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded read')):
            entry = cache.store('a', self.pdf, self.seed, metadata)
        self.assertEqual(entry.etag, '"' + hashlib.sha256(payload).hexdigest() + '"')
        self.assertIs(entry.metadata, metadata)
        self.assertEqual(self.pdf.read_bytes(), payload)
        self.seed.clear()
        self.assertEqual(entry.seed, {Path('paper.aux'): b'ABCD'})
        self.pdf.unlink()
        first = self.exported(entry)
        first.write_bytes(b'edited')
        second = self.exported(entry)
        self.assertNotEqual(first, second)
        first.unlink()
        handle = entry._pdf
        cache.clear()
        self.assertTrue(handle.closed)
        self.assertIsNone(entry.etag)
        self.assertIsNone(entry.export())
        self.assertIsNone(cache.lookup('a'))
        self.assertEqual(second.read_bytes(), payload)

    def test_default_project_limit_and_recency(self):
        cache = self.cache()
        items = [cache.store(i, self.pdf, self.seed, i) for i in range(4)]
        self.assertIs(cache.lookup(0), items[0])
        oldest = items[1]._pdf
        cache.store(4, self.pdf, self.seed, 4)
        self.assertTrue(oldest.closed)
        self.assertIsNone(cache.lookup(1))
        self.assertIs(cache.lookup(0), items[0])
        self.assertEqual(cache.lookup(4).metadata, 4)

    def test_byte_budgets_and_multi_entry_eviction(self):
        for limit in [dict(max_disk_bytes=12), dict(max_aux_bytes=8)]:
            with self.subTest(limit=limit):
                cache = self.cache(**limit)
                for name in ('a', 'b'):
                    cache.store(name, self.pdf, self.seed, None)
                self.assertIsNotNone(cache.lookup('a'))
                cache.store('c', self.pdf, self.seed, None)
                self.assertIsNone(cache.lookup('b'))
                larger = self.root/'large.pdf'
                larger.write_bytes(b'x' * 12)
                cache.store('d', larger, {'aux': b'a' * 8}, None)
                self.assertIsNone(cache.lookup('a'))
                self.assertIsNone(cache.lookup('c'))
                self.assertEqual(self.exported(cache.lookup('d')).stat().st_size, 12)

    def test_replacement_discards_old_handle_without_evicting_other_projects(self):
        cache = self.cache(max_projects=2, max_disk_bytes=12, max_aux_bytes=8)
        first = cache.store('a', self.pdf, self.seed, 1)
        handle = first._pdf
        prior = self.exported(first)
        cache.store('b', self.pdf, self.seed, 2)
        self.pdf.write_bytes(b'abcdef')
        latest = cache.store('a', self.pdf, self.seed, 3)
        self.assertTrue(handle.closed)
        self.assertIsNone(first.export())
        self.assertEqual(prior.read_bytes(), b'123456')
        self.assertEqual(self.exported(latest).read_bytes(), b'abcdef')
        self.assertEqual(cache.lookup('b').metadata, 2)
        self.assertEqual(cache.lookup('a').metadata, 3)

    def test_oversize_and_disabled_limits(self):
        for limits in [dict(max_pdf_bytes=5), dict(max_disk_bytes=5), dict(max_aux_bytes=3)]:
            cache = self.cache(**limits)
            entry = cache.store('a', self.pdf, self.seed, 1)
            self.assertEqual(entry.metadata, 1)
            self.assertEqual(entry.seed, {} if 'max_aux_bytes' in limits else self.seed)
            self.assertIsNone(entry.export())
            self.assertIsNone(entry.etag)
        cache = self.cache(max_projects=0)
        self.assertIsNone(cache.store('a', self.pdf, self.seed, 1).etag)
        self.assertIsNone(cache.lookup('a'))

    def test_store_failure_disables_pdf_but_keeps_seed(self):
        cache = self.cache()
        old = cache.store('a', self.pdf, self.seed, 'old')
        with patch.object(tempfile, 'TemporaryFile', side_effect=OSError('full')):
            entry = cache.store('a', self.pdf, self.seed, 'new')
        self.assertIsNone(old.export())
        self.assertIs(cache.lookup('a'), entry)
        self.assertEqual(entry.seed, self.seed)
        self.assertIsNone(entry.etag)
        self.assertIsNone(cache.store('b', None, self.seed, 'no pdf').etag)
        self.assertIsNone(cache.store('c', self.root/'missing.pdf', {}, None).etag)
        self.assertEqual(self.pdf.read_bytes(), b'123456')

    def test_failed_export_leaves_no_partial_outputs(self):
        cache = self.cache()
        entry = cache.store('a', self.pdf, self.seed, None)
        handle = entry._pdf
        handle.truncate(2)
        with patch.object(tempfile, 'tempdir', str(self.root)):
            self.assertIsNone(entry.export())
        self.assertTrue(handle.closed)
        self.assertIsNone(entry.etag)
        self.assertEqual(list(self.root.iterdir()), [self.pdf])
        self.assertEqual(entry.seed, self.seed)
        self.assertTrue(cache.store('a', self.pdf, self.seed, None).etag)


if __name__ == '__main__':
    unittest.main()
