"""Check the real guest HTTP boundary without a browser or external services."""
import http.client
import json
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

from backend import compiler, package, sharing, workspace


class GuestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(b'First\r\n')
        (self.root / 'private.tex').write_bytes(b'private')
        self.lock = threading.Lock()
        self.info = self.action('start', file='main.tex')
        self.room = sharing._ROOM
        self.addCleanup(self.close)

    def close(self):
        self.action('stop', room=self.info['room'])
        self.room.thread.join(3)

    def action(self, command, **args):
        return sharing.action(self.main, dict(command=command, **args), self.lock)

    def request(self, data=None, headers=None, status=200, path='/'):
        conn = http.client.HTTPConnection('127.0.0.1', self.info['port'], timeout=3)
        auth = {'X-Invite': self.info['room'], 'Origin': self.room.origin}
        try:
            if data is None:
                conn.request('GET', path)
            else:
                auth.update(headers or {})
                conn.request('POST', path, body=json.dumps(data), headers=auth)
            res = conn.getresponse()
            raw = res.read()
            self.assertEqual(res.status, status)
            return raw if data is None else json.loads(raw)
        finally:
            conn.close()

    def test_guest_api_is_single_source_only(self):
        self.assertIn(b'guest.js', self.request())
        self.assertNotIn(b'session', self.request())
        self.request(path='/private.tex', status=404)
        self.assertEqual(self.request({'op':'join'})['value'], {'file':'main.tex'})
        for headers in [{'X-Invite':''}, {'X-Invite':'wrong'}, {'Origin':'https://example.com'},
                        {'Host':'example.com'}]:
            self.request({'op':'read'}, headers=headers, status=403)
        for op in ('ai', 'aiSettings', 'build', 'history', 'restore', 'accept', 'reject', 'resolve', 'share',
                   'version', 'manage', 'integration', 'tree', 'projects', 'export', 'checkpoint',
                   'nameVersion', 'unpinVersion', 'undoVersion', 'projectHistory', 'projectPreview',
                   'projectRestore', 'projectCheckpoint', 'projectDelete'):
            self.request(dict(op=op), status=403)
        for name in ('private.tex', '../another.tex', '.opencoconut/index.json'):
            self.request(dict(op='watch', file=name), status=403)
        self.assertEqual(self.request({'op':'read'})['value'], 'First\r\n')
        self.assertIsNone(self.request({'op':'watch','peer':'a'})['value'].get('author'))

    def test_guest_commits_and_reviews_preserve_owner_drafts(self):
        base = self.request(dict(op='watch', peer='guest'))['value']
        self.request(dict(op='comment', author='A', body='Note', quote='First', start=0, old=base['text']))
        review = self.request(dict(op='reviews'))['value'][0]
        self.assertEqual(review['author'], '访客 · A')
        self.assertTrue(self.request(dict(op='save', old=base['text'], text='Second',
                                          origin='voiceRestore', compiledBase=True))['value'])
        rows = sharing.edit(self.main, dict(op='history', file='main.tex'))
        self.assertEqual(rows[0]['origin'], 'manual')
        self.assertFalse(any(r['compiled'] or r['canUndo'] for r in rows))
        self.assertIn('error', self.request(dict(op='save', old=base['text'], text='Stale')))
        self.assertEqual(self.main.read_bytes(), b'Second')
        sharing.edit(self.main, dict(op='save', file='main.tex', old='Second', text='Third'))
        changed = self.request(dict(op='watch', stamp=base['stamp']))['value']
        self.assertEqual(changed['text'], 'Third')
        self.assertEqual(changed['open'], 1)
        self.assertNotIn('text', self.request(dict(op='watch', stamp=changed['stamp']))['value'])

    def test_owners_file_restore_and_undo_keep_a_valid_invitation(self):
        self.assertTrue(sharing.active(self.main))
        self.assertFalse(sharing.active(self.root/'private.tex'))
        def edit(op, **args):
            return sharing.edit(self.main,dict(op=op,file='main.tex',**args))

        edit('save',old='First\r\n',text='Second')
        before = edit('history')[-1]
        result = edit('restore',key=before['key'],old='Second',details=True)
        self.assertEqual(self.request(dict(op='read'))['value'], 'First\r\n')
        edit('undoVersion',key=result['key'],old='First\r\n')
        self.assertEqual(self.request(dict(op='read'))['value'], 'Second')

    def test_new_file_at_reused_path_does_not_inherit_invitation(self):
        self.main.rename(self.root/'old.tex')
        self.main.write_bytes(b'other paper')
        self.request(dict(op='read'), status=403)
        self.assertIsNone(self.action('status'))

    def test_rotation_and_expiry(self):
        with self.assertRaises(ValueError):
            self.action('start', file='private.tex')
        with self.assertRaises(ValueError):
            self.action('stop', room='stale')
        self.assertEqual(self.action('status')['room'], self.info['room'])
        self.room.expires = time.monotonic() - 1
        self.room.thread.join(3)
        self.assertTrue(self.room.closed)
        self.assertIsNone(self.action('status'))

    def test_stop_and_unsupported_types(self):
        self.action('stop', room=self.info['room'])
        self.room.thread.join(3)
        self.assertTrue(self.room.closed)
        self.assertIsNone(self.action('status'))
        (self.root / 'other.txt').write_bytes(b'text')
        with self.assertRaises(ValueError):
            self.action('start', file='other.txt')

    def test_comments_are_not_inputs_or_in_exports(self):
        before = compiler._stamp(self.root)
        self.request(dict(op='comment', old='First\r\n', body='Note', quote='First', start=0))
        self.assertEqual(before, compiler._stamp(self.root))
        self.assertNotIn('.opencoconut', workspace.tree(self.main)['dirs'])
        export = package.export_zip(self.main)
        self.addCleanup(export.unlink)
        with zipfile.ZipFile(export) as archive:
            self.assertEqual(sorted(archive.namelist()), ['main.tex', 'private.tex'])
