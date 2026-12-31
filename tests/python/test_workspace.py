import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import history, workspace
from backend.workspace import manage, tree, upload


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name).resolve()/'main.tex'
        self.main.write_text('hello')

    def test_inventory_keeps_assets_and_skips_hidden_links_and_oversized_sources(self):
        folder = self.main.parent / 'figures'
        folder.mkdir()
        (folder / 'plot.pdf').touch()
        (folder / 'legend.TEX').touch()
        (folder / '.private.tex').touch()
        with (folder / 'long.tex').open('wb') as out:
            out.truncate(workspace.MAX_TEXT + 1)
        try:
            (folder / 'alias.tex').symlink_to(self.main)
            (folder / 'recursive').symlink_to(self.main.parent, target_is_directory=True)
        except OSError:
            if os.name != 'nt':
                raise
        self.assertEqual(tree(self.main), dict(
            files=['figures/legend.TEX', 'figures/long.tex', 'figures/plot.pdf', 'main.tex'],
            dirs=['figures'], editable=['figures/legend.TEX', 'main.tex'], trash=[]))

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

    def revision(self, name, op='history', **kwargs):
        return history.action(self.main, dict(op=op, file=name, **kwargs))

    def test_rename_keeps_rollback_and_reviews_with_the_file(self):
        old, new = 'a.tex', 'drafts/b.tex'
        (self.main.parent/old).write_bytes(b'First\r\n')
        self.revision(old, 'checkpoint', old='First\r\n', title='First')
        key = self.revision(old)[0]['key']
        self.revision(old, 'save', old='First\r\n', text='Second', origin='voice')
        self.revision(old, 'restore', old='Second', key=key)
        self.revision(old, 'comment', old='First\r\n', quote='First', start=0, body='Note')
        rows, reviews = self.revision(old), self.revision(old, 'reviews')
        manage(self.main, dict(action='rename', path=old, to=new))
        self.assertEqual((self.main.parent/new).read_bytes(), b'First\r\n')
        self.assertEqual(self.revision(new), rows)
        self.assertEqual(self.revision(new, 'reviews'), reviews)
        self.assertTrue(rows[0]['canUndo'])
        self.assertEqual(self.revision(new, 'undoVersion', old='First\r\n', key=rows[0]['key']), 'Second')
        manage(self.main, dict(action='create', path=old))
        self.assertEqual(self.revision(old), [])
        self.assertEqual(self.revision(old, 'reviews'), [])

    def test_rename_directory_is_scoped_to_live_children(self):
        root = self.main.parent
        for name in ('part/a.tex', 'part/nested/b.tex', 'part/removed.tex', 'part-2/a.tex'):
            manage(self.main, dict(action='create', path=name))
            self.revision(name, 'checkpoint', old='', title=name)
            self.revision(name, 'comment', old='', quote='', start=0, body=name)
        archive = root/history.FOLDER/'snapshots-test'/'index.json'
        archive.parent.mkdir()
        archive.write_bytes(b'{"path":"part/a.tex"}')
        manage(self.main, dict(action='trash', path='part/removed.tex'))
        manage(self.main, dict(action='rename', path='part', to='draft/part'))
        self.assertEqual(archive.read_bytes(), b'{"path":"part/a.tex"}')
        manage(self.main, dict(action='restore', trashId=tree(self.main)['trash'][0]['id']))
        for name in ('draft/part/a.tex', 'draft/part/nested/b.tex', 'part/removed.tex', 'part-2/a.tex'):
            self.assertEqual(self.revision(name)[0]['title'], name.removeprefix('draft/'))
            self.assertEqual(self.revision(name, 'reviews')[0]['body'], name.removeprefix('draft/'))

    def test_rename_does_not_mix_histories_when_target_is_in_trash(self):
        for name in ('previous/a.tex','current/a.tex'):
            manage(self.main, dict(action='create', path=name))
        self.revision('previous/a.tex', 'comment', old='', quote='', start=0, body='Private')
        manage(self.main, dict(action='trash', path='previous'))
        for old, new in [('current/a.tex', 'previous/a.tex'), ('current', 'previous')]:
            with self.assertRaisesRegex(ValueError, '历史版本或批注'):
                manage(self.main, dict(action='rename', path=old, to=new))
        self.assertEqual(self.revision('current/a.tex', 'reviews'), [])
        manage(self.main, dict(action='restore', trashId=tree(self.main)['trash'][0]['id']))
        self.assertEqual(self.revision('previous/a.tex', 'reviews')[0]['body'], 'Private')

    def test_failed_rename_leaves_source_and_history_intact(self):
        root = self.main.parent
        (root/'a.tex').write_bytes(b'First')
        self.revision('a.tex', 'save', old='First', text='Saved')
        rows = self.revision('a.tex')
        index = root/history.FOLDER/'index.json'
        original = index.read_bytes()
        for fault in [patch.object(history, '_write', side_effect=OSError('disk full')),
                      patch.object(Path, 'rename', side_effect=OSError('rename failed'))]:
            with fault, self.assertRaises(OSError):
                manage(self.main, dict(action='rename', path='a.tex', to='b.tex'))
            self.assertEqual((root/'a.tex').read_bytes(), b'Saved')
            self.assertFalse((root/'b.tex').exists())
            self.assertEqual(index.read_bytes(), original)
            self.assertEqual(self.revision('a.tex'), rows)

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
