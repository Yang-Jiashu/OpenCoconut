"""Synthetic catalogue, import and persistence tests. No access to user papers."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile

from backend import library
from backend import package
from backend import paths


TEX = b'\\documentclass{article}\n\\begin{document}Example\\end{document}'


class LibraryTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.templates = self.home/'templates'
        for patch in [mock.patch.object(Path, 'home', return_value=self.home),
                      mock.patch.object(library, 'TEMPLATES', self.templates),
                      mock.patch.dict(library._UPLOADS, clear=True),
                      mock.patch.dict(package._import_roots, clear=True)]:
            patch.start()
            self.addCleanup(patch.stop)
        self.projects = paths.projects_dir()
        self.state = paths.state_dir()

    def test_existing_installation_and_parallel_catalogues(self):
        self.assertEqual(self.projects, self.home/'OpenCoconut Projects')
        self.assertEqual(self.state.name, 'OpenCoconut')
        old_projects = self.home/'OpenOverleaf Projects'
        old_state = self.state.with_name('OpenOverleaf')
        old_state.mkdir(parents=True)
        main = old_projects/'paper'/'src'/'main.tex'
        main.parent.mkdir(parents=True)
        main.write_bytes(TEX)
        self.assertEqual(paths.state_dir(), old_state)
        self.assertEqual(paths.projects_dir(), old_projects)
        old = library.list_projects()[0]
        self.assertEqual(library.resolve_project(old['id']), main)
        self.assertEqual(package.project_root(main), old_projects/'paper')
        outside = self.home/'other'/'git.tex'
        outside.parent.mkdir()
        outside.write_bytes(TEX)
        external = library.register(outside)
        legacy = (old_state/'projects.json').read_bytes()

        # A second installation must still find old titles and external files.
        self.state.mkdir()
        self.projects.mkdir()
        current = library.import_tex('new.tex', BytesIO(TEX), len(TEX))
        library.register(current)
        self.assertEqual(len(library.list_projects()), 3)
        self.assertEqual(library.resolve_project(external['id']), outside)
        library.update_project(old['id'], {'title':'Edited'})
        self.assertIn('Edited', [p['title'] for p in library.list_projects()])
        self.assertEqual((old_state/'projects.json').read_bytes(), legacy)
        self.assertEqual(main.read_bytes(), TEX)

    def test_migration_discovery_and_metadata(self):
        external = self.home/'external'/'paper.tex'
        external.parent.mkdir()
        external.write_bytes(TEX)
        self.state.mkdir(parents=True)
        (self.state/'last.json').write_text(json.dumps({'main': str(external)}), encoding='utf8')
        entry = self.projects/'already-imported'/'main.tex'
        entry.parent.mkdir(parents=True)
        entry.write_bytes(TEX)
        recent, known = library.list_projects()
        self.assertEqual(library.resolve_project(recent['id']), external)
        self.assertEqual(library.resolve_project(known['id']), entry)
        self.assertNotIn('path', recent)
        key = known['id']
        library.update_project(key, {'pinned': True, 'title': '本地论文'})
        self.assertEqual(library.list_projects()[0]['title'], '本地论文')
        library.update_project(key, {'archived': True})
        self.assertTrue(library.list_projects()[-1]['archived'])
        self.assertEqual(entry.read_bytes(), TEX)
        self.assertEqual(library.register(entry)['id'], key)
        self.assertTrue(library.register(entry)['pinned'])
        library.update_project(key, {'archived': False})
        self.assertEqual(library.list_projects()[0]['id'], key)
        with self.assertRaises(ValueError):
            library.update_project(key, {'path': str(external)})
        with self.assertRaises(ValueError):
            library.update_project(key, {'title': 'ignored', 'archived': 'false'})
        self.assertEqual(library.list_projects()[0]['title'], '本地论文')

    def test_missing_or_replaced_file(self):
        main = library.import_tex('测试.tex', BytesIO(TEX), len(TEX))
        key = library.register(main)['id']
        main.unlink()
        self.assertTrue(library.list_projects()[0]['missing'])
        with self.assertRaises(ValueError):
            library.resolve_project(key)
        with self.assertRaises(ValueError):
            library.resolve_project(str(main))

    def test_symlink_paths(self):
        main = library.import_tex('paper.tex', BytesIO(TEX), len(TEX))
        key = library.register(main)['id']
        main.unlink()
        other = self.home/'external'/'outside.tex'
        other.parent.mkdir()
        other.write_bytes(TEX)
        base = self.templates/'minimal'
        base.mkdir(parents=True)
        (base/'main.tex').write_bytes(TEX)
        try:
            main.symlink_to(other)
            (self.projects/'alias').symlink_to(other.parent, target_is_directory=True)
            (base/'secret').symlink_to(other)
        except OSError:
            if os.name == 'nt':
                self.skipTest('Symbolic links require Windows Developer Mode or privileges')
            raise
        with self.assertRaises(ValueError):
            library.resolve_project(key)
        self.assertEqual(len(library.list_projects()), 1)
        created = library.create_project('minimal', 'Project')
        self.assertFalse((created.parent/'secret').exists())

    def test_template_and_file_import(self):
        base = self.templates/'minimal'
        (base/'assets').mkdir(parents=True)
        (base/'main.tex').write_bytes(TEX)
        (base/'assets'/'font.ttf').write_bytes(b'font')
        first = library.create_project('minimal', 'Paper')
        self.assertEqual(first, self.projects/'Paper/main.tex')
        self.assertEqual((first.parent/'assets/font.ttf').read_bytes(), b'font')
        first.write_text('different')
        self.assertEqual((base/'main.tex').read_bytes(), TEX)
        second = library.import_tex('Paper.tex', BytesIO(TEX), len(TEX))
        self.assertEqual(second, self.projects/'Paper (2)/Paper.tex')
        for name in ['../a.tex', '.x.tex', 'a.py', '/absolute.tex']:
            with self.assertRaises(ValueError):
                library.import_tex(name, BytesIO(TEX), len(TEX))
        with self.assertRaises(ValueError):
            library.import_tex('malformed.tex', BytesIO(bytes([255])), 1)
        with self.assertRaises(ValueError):
            library.create_project('../minimal', 'new')
        self.assertEqual(len(library.list_projects()), 2)

    def test_folder_session_and_export(self):
        token = library.begin_folder('Example')
        for path, data in [('src/paper.tex', TEX), ('fig/v.pdf', b'%PDF'), ('a.py', b'print()')]:
            library.upload_folder(token, path, BytesIO(data), len(data))
        self.assertEqual(library.list_projects(), [])
        main = library.finish_folder(token)
        self.assertEqual(main, self.projects/'Example/src/paper.tex')
        self.assertEqual(main.read_bytes(), TEX)
        if os.name != 'nt':
            self.assertFalse((self.projects/'Example/a.py').stat().st_mode & 0o111)
        record = library.register(main)
        self.assertEqual(len(library.list_projects()), 1)
        package._import_roots.clear()
        reopened = library.resolve_project(record['id'])
        out = package.export_zip(reopened)
        self.addCleanup(out.unlink)
        with ZipFile(out) as z:
            self.assertEqual(z.read('fig/v.pdf'), b'%PDF')
        with self.assertRaises(ValueError):
            library.finish_folder(token)

    def test_cancel_and_invalid_inputs(self):
        token = library.begin_folder('Demo')
        for name in ['../a.tex', 'dir/../x', '/absolute', '.hidden/a', 'dir/.secret', 'a\\b']:
            with self.assertRaises(ValueError):
                library.upload_folder(token, name, BytesIO(TEX), len(TEX))
        with self.assertRaises(ValueError):
            library.upload_folder(token, 'partial.tex', BytesIO(TEX), len(TEX) + 1)
        library.cancel_folder(token)
        with self.assertRaises(ValueError):
            library.upload_folder(token, 'ignored.tex', BytesIO(TEX), len(TEX))
        key = library.begin_folder('Invalid')
        library.upload_folder(key, 'notes.md', BytesIO(TEX), len(TEX))
        with self.assertRaises(ValueError):
            library.finish_folder(key)
        self.assertEqual(list(self.projects.iterdir()), [])

    def test_concurrent_registry(self):
        entries = [library.import_tex(f'paper{i}.tex', BytesIO(TEX), len(TEX)) for i in range(8)]
        with ThreadPoolExecutor(max_workers=4) as workers:
            registered = list(workers.map(library.register, entries))
        self.assertEqual({p['id'] for p in registered}, {p['id'] for p in library.list_projects()})

    def test_separate_launchers_and_folder_collisions(self):
        import subprocess
        import sys
        main = library.import_tex('shared.tex', BytesIO(TEX), len(TEX))
        key = library.register(main)['id']
        program = '''
from io import BytesIO
import sys
from backend import library
name, key = sys.argv[1:]
token = library.begin_folder("Imported")
text = b"\\\\documentclass{article}"
library.upload_folder(token, "main.tex", BytesIO(text), len(text))
library.register(library.finish_folder(token))
library.update_project(key, {name: "Custom" if name == "title" else True})
'''
        def launch(field):
            return subprocess.run([sys.executable, '-c', program, field, key],
                                  cwd=paths.BASE, check=True,
                                  env={**os.environ, 'HOME': str(self.home),
                                       'USERPROFILE': str(self.home)}, timeout=25)
        with ThreadPoolExecutor(max_workers=3) as workers:
            list(workers.map(launch, ('title', 'pinned', 'archived')))
        projects = library.list_projects()
        self.assertEqual(len(projects), 4)
        self.assertEqual({p['title'] for p in projects},
                         {'Custom', 'Imported', 'Imported (2)', 'Imported (3)'})
        renamed = next(p for p in projects if p['id'] == key)
        self.assertTrue(renamed['pinned'] and renamed['archived'])

    def test_app_root_and_display_title(self):
        base = self.home/'app'
        base.mkdir()
        main = base/'never.tex'
        main.write_bytes(TEX)
        with mock.patch.object(library, 'BASE', base):
            with self.assertRaises(ValueError):
                library.register(main)
        token = library.begin_folder('Model: A/B')
        library.upload_folder(token, 'main.tex', BytesIO(TEX), len(TEX))
        created = library.finish_folder(token)
        self.assertEqual(created.parent, self.projects/'Model- A-B')
        self.assertEqual(library.register(created)['title'], 'Model: A/B')
        library.update_project(library.register(created)['id'], {'title':'After restart'})
        self.assertEqual(library.register(created)['title'], 'After restart')

    def test_title_with_windows_device_name(self):
        base = self.templates/'minimal'
        base.mkdir(parents=True)
        (base/'main.tex').write_bytes(TEX)
        main = library.create_project('minimal', 'CON')
        self.assertNotEqual(main.parent.name.upper(), 'CON')
        self.assertEqual(library.register(main)['title'], 'CON')

    def test_windows_exclusive_rename_and_lock_cleanup(self):
        from types import SimpleNamespace
        root = self.home/'.import-test'
        root.mkdir()
        (self.home/'Paper').mkdir()
        filename = self.home/'projects.lock'
        crt = mock.Mock()
        with mock.patch.object(library, 'os', SimpleNamespace(name='nt')), \
                mock.patch.object(library, 'msvcrt', crt, create=True):
            with self.assertRaises(ValueError):
                with library._locked(filename):
                    raise ValueError('write failed')
            crt.locking.assert_has_calls([mock.call(mock.ANY, crt.LK_LOCK, 1),
                                          mock.call(mock.ANY, crt.LK_UNLCK, 1)])
            with mock.patch.object(type(root), 'rename', autospec=True,
                                   side_effect=[FileExistsError, None]) as rename:
                dest = library._publish_directory(root, 'Paper')
                self.assertEqual(dest, self.home/'Paper (2)')
                rename.assert_has_calls([mock.call(root, self.home/'Paper'), mock.call(root, dest)])
