"""Exercise project history on disposable, synthetic papers only."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from backend import history, package, snapshots


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(b'First\r\n')
        self.image = self.root / 'figures' / 'chart.pdf'
        self.image.parent.mkdir()
        self.image.write_bytes(b'%PDF\x00\x01')
        self.folder = self.root / history.FOLDER

    def act(self, op, **kwargs):
        return snapshots.action(self.main, dict(op='project'+op, **kwargs))

    def save(self, title='Draft', **kwargs):
        return self.act('Checkpoint', title=title, **kwargs)

    def restore(self, row, **kwargs):
        key = row['key']
        preview = self.act('Preview', key=key)
        return self.act('Restore', key=key, token=preview['token'], **kwargs)['backup']

    def test_preview_restore_binary_and_autobackup(self):
        self.assertEqual(self.act('History'), [])
        self.assertFalse(self.folder.exists())
        generated = self.root / 'main.pdf'
        private = self.root / '.notes'
        for path in (generated, private):
            path.write_bytes(b'old')
        checkpoint = self.save('送审稿', author='Alice', file='main.tex', old='First\r\n')
        self.assertEqual(self.act('History'), [checkpoint])
        self.assertEqual(checkpoint['count'], 2)
        self.assertEqual(checkpoint['bytes'], self.main.stat().st_size + self.image.stat().st_size)
        self.assertEqual(checkpoint['author'], 'Alice')
        self.assertFalse(checkpoint['automatic'])
        self.assertNotIn('files', checkpoint)
        for path in (generated, private):
            path.write_bytes(b'new')
        self.main.write_bytes(b'Second\n')
        self.image.unlink()
        self.image.parent.rmdir()
        extra = self.root / 'later.bib'
        extra.write_bytes(b'!\x00')
        preview = self.act('Preview', key=checkpoint['key'])
        self.assertEqual(preview['changes'], [
            dict(file='figures/chart.pdf', kind='restore'),
            dict(file='later.bib', kind='extra'),
            dict(file='main.tex', kind='modify')])
        self.assertFalse(self.image.exists())
        backup = self.restore(checkpoint, author='Bob')
        self.assertEqual(self.main.read_bytes(), b'First\r\n')
        self.assertEqual(self.image.read_bytes(), b'%PDF\x00\x01')
        self.assertEqual(extra.read_bytes(), b'!\x00')
        self.assertTrue(backup['automatic'])
        self.assertEqual(backup['author'], 'Bob')
        self.assertEqual(self.act('History'), [backup, checkpoint])
        self.restore(backup, prune=True)
        self.assertEqual(self.main.read_bytes(), b'Second\n')
        self.assertFalse(self.image.exists())
        self.assertEqual(extra.read_bytes(), b'!\x00')
        for path in (generated, private):
            self.assertEqual(path.read_bytes(), b'new')
        export = package.export_zip(self.main)
        self.addCleanup(export.unlink, missing_ok=True)
        with ZipFile(export) as archive:
            self.assertFalse(any(history.FOLDER in s for s in archive.namelist()))

    def test_prune_requires_explicit_true_and_is_recoverable(self):
        row = self.save()
        path = self.root/'extra.tex'
        path.write_bytes(b'new file')
        for prune in (False, 'true', 1, None):
            with self.assertRaisesRegex(ValueError, '没有需要回滚'):
                self.restore(row, prune=prune)
        self.assertEqual(self.act('History'), [row])
        backup = self.restore(row, prune=True)
        self.assertFalse(path.exists())
        self.restore(backup)
        self.assertEqual(path.read_bytes(), b'new file')
        self.assertTrue(self.main.exists())

    def test_stale_preview_wrong_snapshot_and_stale_file(self):
        a = self.save()
        self.main.write_bytes(b'Second')
        b = self.save('Second')
        token = self.act('Preview', key=a['key'])['token']
        for key, value in [(a['key'], ''), (a['key'], None), (b['key'], token)]:
            with self.assertRaisesRegex(ValueError, '变化'):
                self.act('Restore', key=key, token=value)
        with self.assertRaisesRegex(ValueError, '变化'):
            self.act('Restore', key=a['key'], token=token, file='main.tex', old='stale')
        with self.assertRaisesRegex(ValueError, '变化'):
            self.save(file='main.tex', old='stale')
        self.image.write_bytes(b'changed outside the application')
        with self.assertRaisesRegex(ValueError, '变化'):
            self.act('Restore', key=a['key'], token=token)
        self.assertEqual(self.main.read_bytes(), b'Second')
        self.assertEqual(self.act('History'), [b, a])

    def test_external_edit_during_staging_does_not_get_overwritten(self):
        row = self.save()
        self.main.write_bytes(b'new main')
        self.image.write_bytes(b'new image')
        original = snapshots._publish

        def race(*args):
            original(*args)
            self.image.write_bytes(b'edited elsewhere')

        with patch.object(snapshots, '_publish', side_effect=race), self.assertRaisesRegex(ValueError, '变化'):
            self.restore(row)
        self.assertEqual(self.image.read_bytes(), b'edited elsewhere')
        self.assertEqual(self.main.read_bytes(), b'new main')

    def test_keeping_extras_must_leave_the_merged_project_reversible(self):
        row = self.save()
        self.image.unlink()
        added = self.root / 'added.tex'
        added.write_bytes(b'new')
        with patch.object(snapshots, '_FILES', 2):
            with self.assertRaisesRegex(ValueError, '超过快照上限'):
                self.restore(row)
            self.assertFalse(self.image.exists())
            self.assertTrue(added.exists())
            backup = self.restore(row, prune=True)
            self.assertFalse(added.exists())
            self.restore(backup, prune=True)
        self.assertEqual(added.read_bytes(), b'new')
        self.assertFalse(self.image.exists())

    def test_capacity_dedup_and_deletion(self):
        first = self.save()
        second = self.save('same content')
        folder = next(self.folder.glob('snapshots-*'))
        self.assertEqual(len(list(folder.iterdir())), 3)  # two blobs and one index
        with patch.object(snapshots, '_NAMED', 2), self.assertRaises(ValueError):
            self.save()
        with patch.object(snapshots, '_FILES', 1), self.assertRaises(ValueError):
            self.save()
        self.act('Delete', key=first['key'])
        self.assertEqual(len(list(folder.iterdir())), 3)
        self.main.write_bytes(b'Second')
        with patch.object(snapshots, '_BACKUPS', 1):
            self.restore(second)
            self.main.write_bytes(b'Third')
            newest = self.restore(second)
        self.assertEqual(self.act('History'), [newest, second])
        for row in (second, newest):
            self.act('Delete', key=row['key'])
        self.assertEqual(self.act('History'), [])
        self.assertEqual([p.name for p in folder.iterdir()], ['index.json'])
        self.assertTrue(self.main.is_file())

    def test_failed_metadata_and_partial_write_keep_working_files(self):
        row = self.save()
        first = self.root / 'a.tex'
        first.write_bytes(b'keep')
        self.main.write_bytes(b'new main')
        self.image.write_bytes(b'new figure')
        with patch.object(history, '_write', side_effect=OSError('full')), self.assertRaises(OSError):
            self.restore(row, prune=True)
        self.assertEqual(self.act('History'), [row])
        replace = os.replace

        def fail_last(src, dest):
            if dest == self.main:
                raise OSError('simulated I/O error')
            replace(src, dest)

        with patch.object(os, 'replace', side_effect=fail_last), self.assertRaises(OSError):
            self.restore(row, prune=True)
        self.assertEqual(first.read_bytes(), b'keep')
        self.assertEqual(self.image.read_bytes(), b'new figure')
        self.assertEqual(self.main.read_bytes(), b'new main')

    def test_corrupt_catalog_or_blob_before_restore(self):
        row = self.save()
        self.main.write_bytes(b'new main')
        self.image.write_bytes(b'new figure')
        index = next(self.folder.glob('snapshots-*/index.json'))
        doc = json.loads(index.read_text(encoding='utf8'))
        files = doc['snapshots'][0]['files']
        blob = index.parent / files['main.tex'][0]
        blob.write_bytes(b'bad')
        with self.assertRaises(ValueError):
            self.restore(row)
        for unsafe in ['../unsafe.tex', '.secret', 'main.pdf', '/tmp/unsafe.tex']:
            files[unsafe] = files['main.tex']
            doc['checksum'] = history._digest(snapshots._json(doc['snapshots']))
            index.write_bytes(snapshots._json(doc))
            with self.assertRaises(ValueError):
                self.act('History')
            del files[unsafe]
        self.assertEqual(self.main.read_bytes(), b'new main')
        self.assertEqual(self.image.read_bytes(), b'new figure')

    def test_links_refused(self):
        row = self.save()
        self.image.unlink()
        self.image.parent.rmdir()
        with tempfile.TemporaryDirectory() as other:
            try:
                self.image.parent.symlink_to(other, target_is_directory=True)
            except OSError:
                self.skipTest('Symlink privileges required')
            with self.assertRaises(ValueError):
                self.restore(row)
            self.assertEqual(list(Path(other).iterdir()), [])
            self.image.parent.unlink()

    def test_hardlinks_refused_without_symlink_privileges(self):
        row = self.save()
        os.link(self.main, self.root/'alias.tex')
        with self.assertRaises(ValueError):
            self.save()
        self.assertEqual(self.act('History'), [row])
