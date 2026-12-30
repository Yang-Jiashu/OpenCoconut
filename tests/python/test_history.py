"""Use synthetic sources. Never read a real project or its private history."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from backend import history, package, paths, workspace


class HistoryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root/'main.tex'
        self.main.write_bytes(b'First\r\n')
        self.folder = self.root/history.FOLDER
        peers = patch.dict(history._PEERS, clear=True)
        peers.start()
        self.addCleanup(peers.stop)

    def act(self, op, file='main.tex', **kw):
        return history.action(self.main, dict(op=op, file=file, **kw))

    def test_reversible_restore_and_stale_clients(self):
        self.assertEqual(self.act('history'), [])
        base = self.act('watch', peer='alice', author='Alice')
        self.assertFalse(self.folder.exists())
        self.assertEqual(self.act('watch', peer='bob', author='B')['peers'], ['Alice'])
        self.act('save', old=base['text'], text='Second', author='Alice')
        update = self.act('watch', stamp=base['stamp'])
        self.assertEqual((update['author'], update['text']), ('Alice', 'Second'))
        self.assertNotIn('text', self.act('watch', stamp=update['stamp']))
        self.act('checkpoint', title='Submission', old='Second', author='Bob')
        checkpoint = self.act('history')[0]
        self.assertEqual(checkpoint['author'], 'Bob')
        self.assertTrue(checkpoint['named'])
        self.act('save', old='Second', text='Third')
        with self.assertRaisesRegex(ValueError, '磁盘文件已变化'):
            self.act('restore', old='Second', key=checkpoint['key'])
        self.assertEqual(self.act('restore', old='Third', key=checkpoint['key']), 'Second')
        versions = self.act('history')
        self.assertEqual(self.act('version', key=versions[1]['key']), 'Third')
        self.act('restore', old='Second', key=versions[-1]['key'])
        self.assertEqual(self.main.read_bytes(), b'First\r\n')
        self.assertEqual(workspace.tree(self.main)['files'], ['main.tex'])
        export = package.export_zip(self.main)
        self.addCleanup(export.unlink, missing_ok=True)
        with ZipFile(export) as archive:
            self.assertEqual(archive.namelist(), ['main.tex'])

    def test_concurrent_processes_do_not_clobber_changes(self):
        code = '''
from backend import history
import sys
from pathlib import Path
try:
    history.action(Path(sys.argv[1]), dict(op="save", file="main.tex", old="First\\r\\n", text=sys.argv[2]))
except ValueError as exc:
    if "磁盘文件已变化" not in str(exc):
        raise
    sys.exit(5)
'''
        def write(text):
            return subprocess.run([sys.executable, '-B', '-X', 'utf8', '-c', code, str(self.main), text],
                                  cwd=paths.BASE, timeout=15).returncode
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(write, ('Alice', 'Bob'))), [0,5])
        self.assertIn(self.main.read_text(), ('Alice', 'Bob'))
        self.assertEqual(len(self.act('history')), 2)

    def test_labeled_saves_named_management_and_legacy_manifest(self):
        old = 'First\r\n'
        for origin in ('voice', 'voiceUndo', 'voiceRedo', 'ai', 'merge', 'manual'):
            self.act('save', old=old, text=origin, origin=origin)
            latest, last = self.act('history')[:2]
            self.assertEqual(latest['origin'], origin)
            self.assertTrue(latest['current'])
            self.assertFalse(last['current'])
            old = origin
        index = self.folder/'index.json'
        doc = json.loads(index.read_bytes())
        del doc['versions'][0]['origin']
        index.write_bytes(json.dumps(doc).encode())
        self.assertEqual(self.act('history')[0]['origin'], 'manual')
        voice_key = self.act('history')[-2]['key']
        stamp = history._stamp(self.main)
        self.act('nameVersion', key=voice_key, title='Draft')
        self.act('nameVersion', key=voice_key, title='Camera-ready', old=old)
        pinned = self.act('history')[-2]
        self.assertEqual((pinned['title'], pinned['origin'], pinned['named']), ('Camera-ready', 'voice', True))
        self.assertEqual(self.act('version', key=voice_key), 'voice')
        self.act('unpinVersion', key=voice_key)
        self.assertEqual(self.act('history')[-2], {**pinned, 'named':False})
        self.assertEqual(history._stamp(self.main), stamp)
        for invalid in ('', ' ', 'bad\ntitle', 'x'*81):
            with self.assertRaises(ValueError):
                self.act('nameVersion', key=voice_key, title=invalid)
        with self.assertRaisesRegex(ValueError, '磁盘文件已变化'):
            self.act('nameVersion', key=voice_key, title='Draft', old='stale')
        for origin in ('restore', 'checkpoint', 'beforeRestore', 'undoVersion', '<script>', []):
            with self.assertRaises(ValueError):
                self.act('save', old=old, text='spoofed', origin=origin)
        self.assertEqual(history._stamp(self.main), stamp)

    def test_undo_exact_restore_survives_reopen_rename_and_checkpoint(self):
        self.act('save', old='First\r\n', text='Latest', origin='voice')
        original = self.act('history')[-1]
        restored = self.act('restore', old='Latest', key=original['key'], origin='voiceRestore', details=True)
        head, backup, prior, _ = self.act('history')
        self.assertEqual(restored, {'text':'First\r\n', 'key':head['key']})
        self.assertEqual(head['origin'], 'voiceRestore')
        self.assertTrue(head['canUndo'])
        self.assertEqual((backup['origin'], backup['title']), ('beforeRestore','回滚前'))
        self.assertNotEqual(backup['key'], prior['key'])
        self.assertEqual(self.act('version', key=backup['key']), 'Latest')
        self.assertEqual(len(list(self.folder.glob('*.z'))), 2)
        self.act('nameVersion', key=head['key'], title='Restored')
        self.act('checkpoint', old='First\r\n', title='Voiced', origin='voice')
        self.assertEqual(self.act('history')[0]['origin'], 'voiceCheckpoint')
        self.assertTrue(self.act('history')[1]['canUndo'])
        with self.assertRaises(ValueError):
            self.act('undoVersion', old='First\r\n', key=backup['key'])
        # No process-local undo stack or selected editor range is required.
        code = '''
import json,sys
from pathlib import Path
from backend import history
result = history.action(Path(sys.argv[1]), dict(op='undoVersion', file='main.tex',
                        old='First\\r\\n', key=sys.argv[2], details=True))
print(json.dumps(result))
'''
        reply = subprocess.check_output([sys.executable,'-B','-X','utf8','-c',code,
                                         str(self.main),head['key']], cwd=paths.BASE, timeout=15)
        rows = self.act('history')
        self.assertEqual(json.loads(reply), {'text':'Latest','key':rows[0]['key']})
        self.assertFalse(any(r['canUndo'] for r in rows))
        self.assertEqual(rows[0]['origin'], 'undoVersion')
        self.assertEqual(self.main.read_bytes(), b'Latest')
        with self.assertRaises(ValueError):
            self.act('undoVersion', old='Latest', key=head['key'])
        self.assertEqual(self.act('restore', key=prior['key'], old='Latest', details=True),
                         {'text':'Latest', 'key':None})
        self.assertEqual(self.act('history'), rows)

    def test_undo_rejects_stale_external_replacement_and_later_edits(self):
        self.act('save', old='First\r\n', text='Second')
        self.act('restore', old='Second', key=self.act('history')[-1]['key'])
        key = self.act('history')[0]['key']
        self.main.write_bytes(b'External')
        self.assertFalse(any(r['canUndo'] for r in self.act('history')))
        for old in ('First\r\n','External'):
            with self.assertRaises(ValueError):
                self.act('undoVersion', old=old, key=key)
        self.assertEqual(self.main.read_bytes(), b'External')
        self.act('save', old='External', text='First\r\n')
        with self.assertRaises(ValueError):
            self.act('undoVersion', old='First\r\n', key=key)
        # Restoring a previous rollback must not accumulate nested prefixes.
        self.act('save', old='First\r\n', text='Second')
        self.act('restore', old='Second', key=key, origin='voiceRestore')
        self.assertEqual(self.act('history')[0]['title'], '语音恢复版本 · 修改前')

    def test_restore_capacity_and_corrupt_backup_do_not_lose_current_source(self):
        self.act('checkpoint', old='First\r\n', title='Keep')
        key = self.act('history')[0]['key']
        self.act('save', old='First\r\n', text='Second')
        rows = self.act('history')
        with patch.object(history, '_MAX_NAMED', 1), self.assertRaises(ValueError):
            self.act('nameVersion', key=rows[0]['key'], title='Overflow')
        with patch.object(history, '_MAX_VERSIONS', 2), self.assertRaises(ValueError):
            self.act('restore', old='Second', key=key)
        with patch.object(history, '_MAX_STORAGE', 1), self.assertRaises(ValueError):
            self.act('restore', old='Second', key=key)
        self.assertEqual(self.act('history'), rows)
        self.assertEqual(self.main.read_bytes(), b'Second')
        with patch.object(history, '_MAX_VERSIONS', 3):
            self.act('restore', old='Second', key=key)
            head, backup, pin = self.act('history')
            self.assertEqual(pin['key'], key)
            self.assertEqual(self.act('version', key=backup['key']), 'Second')
            blob = self.folder/(history._digest(b'Second') + '.z')
            blob.write_bytes(b'corrupt')
            with self.assertRaises(ValueError):
                self.act('undoVersion', old='First\r\n', key=head['key'])
            self.assertEqual(self.main.read_bytes(), b'First\r\n')

    def test_metadata_and_source_failures_leave_previous_history_intact(self):
        self.act('checkpoint', title='First draft', old='First\r\n')
        previous = self.act('history')
        write = history._write
        for failing in ('index.json', self.main.name):
            def blocked(path, *args):
                if path.name == failing:
                    raise OSError('disk full')
                return write(path, *args)
            with patch.object(history, '_write', blocked), self.assertRaises(OSError):
                self.act('save', old='First\r\n', text='rejected')
            self.assertEqual(self.main.read_bytes(), b'First\r\n')
            self.assertEqual(self.act('history'), previous)
            self.assertEqual(len(list(self.folder.rglob('*.z'))), 1)

    def test_utf16_review_offsets_conflicts_and_decisions(self):
        original = '🙂\r\nRed and blue.'
        self.main.write_bytes(original.encode())
        self.act('comment', old=original, quote='Red', start=4, author='A', body='Note')
        comment = self.act('reviews')[0]
        self.assertEqual(comment['line'], 2)
        self.act('resolve', key=comment['key'], author='B')
        for quote, start, body in [('Red',4,'Green'),('blue',12,'purple')]:
            self.act('suggest', old=original, quote=quote, start=start, body=body, author='A')
        blue, red, note = self.act('reviews')
        self.assertEqual(note['status'], 'resolved')
        first = self.act('accept', old=original, key=red['key'], author='B')
        self.assertEqual(first, '🙂\r\nGreen and blue.')
        with self.assertRaises(ValueError):
            self.act('accept', old=first, key=red['key'])
        self.act('save', old=first, text='Green and gray.')
        with self.assertRaisesRegex(ValueError, '原选段'):
            self.act('accept', old='Green and gray.', key=blue['key'])
        self.act('reject', key=blue['key'], author='B')
        blue, red, note = self.act('reviews')
        self.assertEqual((blue['status'], red['status'], red['by']), ('rejected', 'accepted', 'B'))
        self.assertEqual(self.main.read_text(), 'Green and gray.')

    def test_scoped_queries_and_mutations(self):
        (self.root/'other.tex').write_text('private')
        self.act('comment', file='other.tex', old='private', start=0, quote='private', body='secret')
        self.act('checkpoint', file='other.tex', old='private', title='secret')
        self.assertEqual(self.act('reviews'), [])
        self.assertEqual(self.act('history'), [])
        self.assertEqual(self.act('watch')['open'], 0)
        for op, query in [('version','history'), ('restore','history'), ('resolve','reviews'),
                          ('nameVersion','history'), ('unpinVersion','history'), ('undoVersion','history')]:
            key = self.act(query, file='other.tex')[0]['key']
            with self.assertRaises(ValueError):
                self.act(op, old='First\r\n', key=key)
        for bad in ['../main.tex', '.opencoconut/index.json', '/main.tex']:
            with self.assertRaises(ValueError):
                self.act('watch', file=bad)

    def test_adjacent_revisions_can_be_accepted_independently(self):
        original = 'Blue and green'
        self.main.write_text(original)
        self.act('suggest', old=original, quote='Blue', start=0, body='Orange')
        self.act('suggest', old=original, quote='green', start=9, body='gold')
        right, left = self.act('reviews')
        first = self.act('accept', old=original, key=left['key'])
        second = self.act('accept', old=first, key=right['key'])
        self.assertEqual(second, 'Orange and gold')

    def test_checkpoint_retained_when_old_auto_saves_rotate(self):
        self.act('checkpoint', title='named', old='First\r\n')
        prev = 'First\r\n'
        with patch.object(history, '_MAX_VERSIONS', 4):
            for i in range(10):
                self.act('save', old=prev, text=str(i))
                prev = str(i)
            rows = self.act('history')
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[-1]['title'], 'named')
            self.assertEqual(len(list(self.folder.rglob('*.z'))), 4)

    def test_rejects_malicious_metadata_and_corrupt_snapshots(self):
        self.act('save', old='First\r\n', text='new')
        key = self.act('history')[0]['key']
        for blob in self.folder.rglob('*.z'):
            blob.write_bytes(b'invalid')
        with self.assertRaises(ValueError):
            self.act('restore', key=key, old='new')
        path = next(self.folder.rglob('index.json'))
        data = json.loads(path.read_text())
        data['versions'][0]['digest'] = '../../main.tex'
        path.write_text(json.dumps(data))
        with self.assertRaises(ValueError):
            self.act('version', key=key)
        self.assertEqual(self.main.read_text(), 'new')

    def test_does_not_follow_links_or_hard_links(self):
        with tempfile.TemporaryDirectory() as external:
            try:
                self.folder.symlink_to(external, target_is_directory=True)
            except OSError:
                self.skipTest('Creating symlinks requires platform privileges')
            with self.assertRaises(ValueError):
                self.act('save', old='First\r\n', text='new')
            self.assertEqual(list(Path(external).iterdir()), [])
            self.folder.unlink()
            os.link(self.main, self.root/'alias.tex')
            with self.assertRaises(ValueError):
                self.act('save', old='First\r\n', text='new')


if __name__ == '__main__':
    unittest.main()
