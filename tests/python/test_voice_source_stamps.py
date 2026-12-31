"""Cache validation stays scoped to the named TeX files in one open project."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import server, workspace


class SourceStampTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve() / 'project'
        (self.root / 'sections').mkdir(parents=True)
        main = self.root / 'paper.tex'
        main.write_text('Main')
        self.child = self.root / 'sections' / 'data.ltx'
        self.child.write_text('Original')
        self.other = self.root.parent / 'other.tex'
        self.other.write_text('Private')
        projects = patch.dict(server.projects, {'p': main})
        projects.start()
        self.addCleanup(projects.stop)

    def stamps(self, files):
        return server.action(dict(op='voiceSourceStamps', id='p', files=files))

    def test_observes_changes_replacements_and_deletions_without_reading(self):
        names = ['paper.tex', 'sections/data.ltx']
        with patch.object(Path, 'open', side_effect=AssertionError('read file')), \
                patch.object(os, 'walk', side_effect=AssertionError('enumerated project')):
            before = self.stamps(names)
            self.assertEqual(self.stamps(names), before)
        self.assertTrue(all(isinstance(before[k], str) and before[k] for k in names))
        self.child.write_text('Revised source')
        changed = self.stamps(names)
        self.assertEqual(changed[names[0]], before[names[0]])
        self.assertNotEqual(changed[names[1]], before[names[1]])
        stamp = self.child.stat()
        replacement = self.child.with_name('replacement.ltx')
        replacement.write_text('Updated source')
        os.utime(replacement, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        replacement.replace(self.child)
        self.assertNotEqual(self.stamps(names)[names[1]], changed[names[1]])
        self.child.unlink()
        self.assertEqual(self.stamps(names), {names[0]: before[names[0]], names[1]: None})

    def test_rejects_unavailable_and_non_source_paths_individually(self):
        (self.root / 'data.bib').write_text('References')
        (self.root / '.hidden.tex').write_text('Hidden')
        (self.root / 'folder.tex').mkdir()
        with (self.root / 'large.tex').open('wb') as f:
            f.truncate(workspace.MAX_TEXT + 1)
        bad = ['../other.tex', str(self.other), 'sections/../../other.tex',
               'sections\\data.ltx', 'folder.tex', 'data.bib', 'large.tex', '.hidden.tex']
        self.assertEqual(self.stamps(bad), dict.fromkeys(bad))
        with patch.object(os, 'access', return_value=False):
            self.assertIsNone(self.stamps(['paper.tex'])['paper.tex'])

    def test_symlinks_and_linked_directories_are_not_followed(self):
        try:
            (self.root / 'linked.tex').symlink_to(self.other)
            (self.root / 'linked').symlink_to(self.root.parent, target_is_directory=True)
        except OSError:
            self.skipTest('Symlinks unavailable')
        links = ['linked.tex', 'linked/other.tex']
        self.assertEqual(self.stamps(links), dict.fromkeys(links))

    def test_limits(self):
        self.assertEqual(self.stamps([]), {})
        self.assertTrue(self.stamps(['paper.tex'] * 96)['paper.tex'])
        for files in (None, 'paper.tex', [3], ['a' * 4097], ['paper.tex'] * 97):
            with self.subTest(files=files), self.assertRaises(ValueError):
                self.stamps(files)
