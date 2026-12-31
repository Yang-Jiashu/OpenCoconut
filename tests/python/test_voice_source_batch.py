"""Cold TeX retrieval uses the same file identity and text as a single read."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import history, server


class SourceBatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve() / 'project'
        (self.root / 'sections').mkdir(parents=True)
        self.main = self.root / 'main.tex'
        self.main.write_bytes(b'Main')
        self.child = self.root / 'sections' / 'data.ltx'
        self.child.write_bytes('文档\r\nResults 🥥\r'.encode())
        projects = patch.dict(server.projects, {'p': self.main})
        projects.start()
        self.addCleanup(projects.stop)

    def batch(self, files):
        return server.action(dict(op='voiceSourceBatch', id='p', files=files))['entries']

    def test_exact_text_and_stamps_without_walking_or_reading_unrequested_files(self):
        (self.root / 'unrelated.tex').write_text('Excluded')
        names = ['main.tex', 'sections/data.ltx']
        stamps = server.action(dict(op='voiceSourceStamps', id='p', files=names))
        with patch.object(os, 'walk', side_effect=AssertionError('walked project')), \
                patch.object(history, '_read', wraps=history._read) as read:
            entries = self.batch(names * 16)
        self.assertEqual([call.args[0] for call in read.call_args_list], [self.main, self.child])
        self.assertEqual(entries, {name: dict(stamp=stamps[name], text=server.action(
            dict(op='read', id='p', file=name))) for name in names})
        self.assertFalse((self.root / history.FOLDER).exists())

    def test_bad_files_are_omitted_individually_and_budget_is_charged_on_bad_encoding(self):
        (self.root / 'bad.tex').write_bytes(b'\xff' * 4)
        (self.root / 'large.tex').write_bytes(b'x' * 9)
        (self.root / 'next.tex').write_bytes(b'y')
        with patch.object(history, '_SOURCE_BATCH_BYTES', 8), \
                patch.object(history, '_read', wraps=history._read) as read:
            entries = self.batch(['missing.tex', 'large.tex', 'bad.tex', 'main.tex', 'next.tex'])
        self.assertEqual(list(entries), ['main.tex'])
        self.assertEqual(sum(call.args[1] for call in read.call_args_list), 8)

    def test_rejects_replaced_files_even_if_size_and_mtime_are_unchanged(self):
        original = history._read

        def replace(path, limit):
            raw = original(path, limit)
            if path == self.child:
                stamp = path.stat()
                new = path.with_name('replacement.tex')
                new.write_bytes(b'x' * len(raw))
                os.utime(new, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                new.replace(path)
            return raw

        with patch.object(history, '_read', side_effect=replace):
            self.assertEqual(list(self.batch(['sections/data.ltx', 'main.tex'])), ['main.tex'])
        self.assertTrue(self.batch(['sections/data.ltx'])['sections/data.ltx']['text'].startswith('x'))

    def test_no_unsafe_paths_or_non_source_files_are_opened(self):
        other = self.root.parent / 'other.tex'
        other.write_text('Outside the project')
        (self.root / '.private.tex').write_text('Hidden')
        (self.root / 'data.bib').write_text('Bibliography')
        (self.root / 'folder.tex').mkdir()
        invalid = ['../other.tex', str(other), 'sections\\data.ltx',
                   '.private.tex', 'data.bib', 'folder.tex', 'missing.tex']
        with patch.object(history, '_read', side_effect=AssertionError('unsafe read')):
            self.assertEqual(self.batch(invalid), {})
            with patch.object(os, 'access', return_value=False):
                self.assertEqual(self.batch(['main.tex']), {})

    def test_links_are_not_opened(self):
        other = self.root.parent / 'other.tex'
        other.write_text('Outside the project')
        try:
            os.link(other, self.root / 'hard.tex')
            (self.root / 'linked.tex').symlink_to(other)
            (self.root / 'linked').symlink_to(other.parent, target_is_directory=True)
        except OSError:
            self.skipTest('Links unavailable')
        with patch.object(history, '_read', side_effect=AssertionError('followed link')):
            self.assertEqual(self.batch(['hard.tex', 'linked.tex', 'linked/other.tex']), {})

    def test_limits(self):
        self.assertEqual(self.batch([]), {})
        for files in (None, 'main.tex', ['main.tex', 3], ['x' * 4097], ['main.tex'] * 33):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.batch(files)
