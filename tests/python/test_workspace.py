import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import workspace
from backend.workspace import manage, tree, upload


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name).resolve()/'main.tex'
        self.main.write_text('hello')

    def test_lifecycle(self):
        manage(self.main, dict(action='create', path='chapters/a.tex'))
        upload(self.main, 'chapters/font.ttf', io.BytesIO(b'font'), 4)
        self.assertEqual(tree(self.main)['editable'], ['chapters/a.tex','main.tex'])
        manage(self.main, dict(action='rename', path='chapters', to='pieces'))
        manage(self.main, dict(action='trash', path='pieces'))
        snapshot = tree(self.main)
        self.assertEqual(snapshot['files'], ['main.tex'])
        manage(self.main, dict(action='restore', trashId=snapshot['trash'][0]['id']))
        self.assertEqual((self.main.parent/'pieces/font.ttf').read_bytes(), b'font')

    def test_author_bibliography_is_editable(self):
        text = br'\begin{thebibliography}{1}\end{thebibliography}'
        upload(self.main, 'main.bbl', io.BytesIO(text), len(text))
        self.assertIn('main.bbl', tree(self.main)['editable'])

    def test_new_and_legacy_trash_can_be_restored_together(self):
        root = self.main.parent
        for name in ['old.tex', 'new.tex']:
            (root/name).write_text(name)
            manage(self.main, dict(action='trash', path=name))
            if name == 'old.tex':
                (root/workspace.TRASH).rename(root/'.openoverleaf-trash')
        deleted = tree(self.main)['trash']
        self.assertEqual({x['path'] for x in deleted}, {'old.tex', 'new.tex'})
        for item in deleted:
            manage(self.main, dict(action='restore', trashId=item['id']))
            self.assertEqual((root/item['path']).read_text(), item['path'])

    def test_guards(self):
        for name in ['../x', '/abs', '.git/config', 'main.tex', 'c:/drive.tex',
                     'c:relative.tex', 'chapter.tex:stream', 'dir\\x']:
            with self.assertRaises(ValueError):
                upload(self.main, name, io.BytesIO(), 0)
        with self.assertRaises(ValueError):
            manage(self.main, dict(action='trash', path='main.tex'))
        with self.assertRaises(ValueError):
            upload(self.main, 'interrupted.bib', io.BytesIO(b'abc'), 10)
        self.assertEqual(tree(self.main)['files'], ['main.tex'])

    def test_directory_link(self):
        try:
            (self.main.parent/'link').symlink_to(self.main.parent, target_is_directory=True)
        except OSError:
            if os.name == 'nt':
                self.skipTest('Windows symlink privilege unavailable')
            raise
        with self.assertRaises(ValueError):
            upload(self.main, 'link/x', io.BytesIO(), 0)
        self.assertEqual(tree(self.main)['dirs'], [])

    def test_windows_names(self):
        for name in ['AUX.tex', 'CoN', 'LPT1.txt', 'file.', 'a<.tex', 'name ', 'foo:bar']:
            self.assertTrue(workspace._bad_name(name, windows=True))
        self.assertFalse(workspace._bad_name('实验 1.tex', windows=True))

    @patch.object(workspace, '_DIR_FD', False)
    def test_portable_upload_and_restore(self):
        name = '插图/图表.pdf'
        upload(self.main, name, io.BytesIO(b'pdf'), 3)
        manage(self.main, dict(action='trash', path=name))
        deleted = tree(self.main)['trash'][0]
        self.assertEqual(deleted['path'], name)
        manage(self.main, dict(action='restore', trashId=deleted['id']))
        self.assertEqual((self.main.parent/name).read_bytes(), b'pdf')
        with self.assertRaises(ValueError):
            upload(self.main, 'broken.pdf', io.BytesIO(b'pdf'), 5)
        self.assertEqual(list(self.main.parent.glob('.upload-*')), [])

    @patch.object(workspace, '_DIR_FD', False)
    def test_collision_during_staging(self):
        dest = self.main.parent/'notes.txt'

        class OtherWriter(io.BytesIO):
            def read(self, n):
                dest.write_bytes(b'existing')
                return super().read(n)

        with self.assertRaises(FileExistsError):
            upload(self.main, 'notes.txt', OtherWriter(b'new'), 3)
        self.assertEqual(dest.read_bytes(), b'existing')
        self.assertEqual(list(self.main.parent.glob('.upload-*')), [])
