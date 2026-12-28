import io
import tempfile
import unittest
from pathlib import Path
from workspace import manage, tree, upload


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

    def test_guards(self):
        (self.main.parent/'link').symlink_to(self.main.parent)
        for name in ['../x','link/x','/abs', '.git/config', 'main.tex']:
            with self.assertRaises(ValueError):
                upload(self.main, name, io.BytesIO(), 0)
        with self.assertRaises(ValueError):
            manage(self.main, dict(action='trash', path='main.tex'))
        with self.assertRaises(ValueError):
            upload(self.main, 'interrupted.bib', io.BytesIO(b'abc'), 10)
        self.assertEqual(tree(self.main)['files'], ['main.tex'])
