"""Batch discovery uses an in-memory path index scoped to one catalogue read."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import library, package, paths


class CatalogueScaleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root/'papers'
        for change in (patch.object(paths, 'project_dirs', return_value=(self.home, root/'legacy')),
                       patch.object(paths, 'state_dirs', return_value=(root/'state', root/'old')),
                       patch.dict(package._import_roots, clear=True)):
            change.start()
            self.addCleanup(change.stop)

    def test_new_directories_are_indexed_together_and_existing_ids_survive(self):
        # A project registered via a nested main may later be discovered
        # from its outer directory. Never re-create it or lose user metadata.
        nested = self.home/'Nested'/'src'/'main.tex'
        nested.parent.mkdir(parents=True)
        nested.write_text(r'\documentclass{article}')
        key = library.register(nested)['id']
        library.update_project(key, {'title': '改名项目', 'pinned': True})
        for i in range(80):
            folder = self.home/str(i)
            folder.mkdir()
            (folder/'paper.TEX').write_text(r'\documentclass{article}')
        with patch.object(library, '_record', side_effect=AssertionError('per-directory linear scan')):
            first = library.list_projects()
            second = library.list_projects()
        self.assertEqual(len(first), 81)
        self.assertEqual(first, second)
        self.assertEqual(first[0]['id'], key)
        self.assertEqual(first[0]['title'], '改名项目')
        self.assertEqual(library.resolve_project(key), nested)

    def test_main_detection_does_not_probe_individual_image_files(self):
        self.home.mkdir()
        main = self.home/'main.tex'
        main.write_text(r'\documentclass{article}')
        asset = self.home/'plot.pdf'
        asset.write_bytes(b'pdf')
        original = Path.is_file

        def checked(path):
            self.assertNotEqual(path, asset)
            return original(path)

        with patch.object(Path, 'is_file', checked):
            self.assertEqual(library._detect(self.home), main)
        self.assertEqual(set(library._files(self.home)), {main, asset})
