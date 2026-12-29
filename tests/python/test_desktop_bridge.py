"""Loopback only. No desktop client, microphone, or live model is needed."""
import json
import os
import socket
import sys
import tempfile
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from backend import desktop_bridge as bridge, server
from tools.benchmark_ui import local_editor


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.path = root / 'state' / 'desktop-bridge.json'
        editor = local_editor(root)
        editor.__enter__()
        self.addCleanup(editor.__exit__, None, None, None)
        projects = patch.dict(server.projects, {'a': root / 'a.tex', 'b': root / 'b.tex'})
        projects.start()
        self.addCleanup(projects.stop)
        self.pool = ThreadPoolExecutor(4)
        self.addCleanup(self.pool.shutdown)
        self.addCleanup(bridge.shutdown)

    def action(self, command, **args):
        data = dict(id='a', op='desktopBridge', command=command, owner=getattr(self, 'owner', None))
        return server.action(dict(data, **args))

    def arm(self):
        self.owner = self.action('open')['owner']
        self.token = json.loads(self.path.read_text())['token']

    def post(self, path='/desktop-tool', data=None, **headers):
        if data is None:
            data = dict(name='get_status', args={})
        headers.setdefault('X-OpenCoconut-Bridge', self.token)
        conn = HTTPConnection(server.host, timeout=5)
        try:
            conn.request('POST', path, json.dumps(data), headers)
            response = conn.getresponse()
            return json.load(response) if response.status == 200 else response.status
        finally:
            conn.close()

    def test_scoped_config_open_close(self):
        cfg = server.action(dict(op='desktopBridge', command='config'))
        item = cfg['config']['mcpServers']['opencoconut']
        self.assertEqual(item['command'], sys.executable)
        self.assertEqual(item['args'], ['-B', str(server.BASE / 'tools' / 'opencoconut_mcp.py')])
        self.assertFalse(self.path.exists())
        with self.assertRaises(KeyError):
            self.action('open', id='missing')
        self.arm()
        self.assertEqual(json.loads(self.path.read_text()), dict(token=self.token, port=int(server.host.split(':')[1])))
        self.assertEqual(len({server.TOKEN, self.token, self.owner}), 3)
        if os.name != 'nt':
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        for command, args in [('open', {}), ('open', {'id': 'b'}), ('poll', {'id': 'b'}),
                              ('close', {'owner': self.token}), ('reply', {'owner': server.TOKEN})]:
            with self.assertRaises(ValueError):
                self.action(command, **args)
        self.action('close')
        self.assertFalse(self.path.exists())
        old = self.token
        self.arm()
        self.assertIn('error', self.post(**{'X-OpenCoconut-Bridge': old}))

    def test_loopback_authority_is_separate(self):
        self.arm()
        for header in ['Origin', 'Referer', 'Sec-Fetch-Site', 'Host', 'X-Session', 'Transfer-Encoding']:
            self.assertEqual(self.post(**{header: 'spoofed'}), 403)
        self.assertEqual(self.post('/api', {'op': 'projects'}), 403)
        self.assertEqual(self.post('/api', {'op': 'projects'}, **{'X-Session': self.token}), 403)
        self.assertIn('error', self.post(**{'X-OpenCoconut-Bridge': server.TOKEN}))
        for data in [{'op': 'projects'}, {'name': 'delete', 'args': {}},
                     {'name': 'show_page', 'args': {'page': True}},
                     {'name': 'compile_and_show', 'args': {'page': -1}},
                     {'name': 'compile_and_show', 'args': {'page': 1, 'file': 'other.tex'}},
                     {'name': 'rewrite_selection', 'args': {'instruction': 'polish'}},
                     {'name': 'propose_edit', 'args': {'replacement': 'a' * 12001}},
                     {'name': 'read_selection', 'args': {'path': 'a.tex'}}]:
            self.assertIn('error', self.post(data=data))

    def test_http_delivery_and_revocation(self):
        self.arm()
        call = self.pool.submit(self.post)
        request = self.action('poll')['request']
        self.assertEqual(request['name'], 'get_status')
        self.assertEqual(request['args'], {})
        reply = dict(requestId=request['id'], result={'pages': 3})
        with self.assertRaises(ValueError):
            self.action('reply', **reply, id='b')
        self.action('reply', **reply)
        self.assertEqual(call.result(2), {'value': {'pages': 3}})
        with self.assertRaises(ValueError):
            self.action('reply', **reply)
        call = self.pool.submit(self.post)
        request = self.action('poll')['request']
        with patch.object(bridge, '_LIMIT', 1):
            self.assertIn('error', self.post())
        self.action('close')
        self.arm()
        self.assertIn('error', call.result(2))
        with self.assertRaises(ValueError):
            self.action('reply', requestId=request['id'], result={})

    def test_codex_grant_has_a_separate_scope_and_requires_edit_context(self):
        self.owner = self.action('openCodex')['owner']
        grant = self.path.with_name('codex-bridge.json')
        self.token = json.loads(grant.read_text())['token']
        self.assertFalse(self.path.exists())
        with self.assertRaises(ValueError):
            self.action('open')
        for name, args in [('interrupt_voice', {'source': 'system'}), ('go_to_line', {'line': True}),
                           ('propose_edit', {'replacement': 'missing context'}),
                           ('propose_edit', {'replacement': 'bad context', 'context': 'X' * 32})]:
            self.assertIn('error', self.post(data=dict(name=name, args=args)))
        for name, args in [('interrupt_voice', {}), ('go_to_line', {'line': 1}),
                           ('propose_edit', {'replacement': 'valid', 'context': 'a' * 32})]:
            self.assertTrue(bridge.valid(name, args, codex=True))
            self.assertFalse(bridge.valid(name, args))
        self.action('close')
        self.assertFalse(grant.exists())
        old = self.token
        self.arm()
        self.assertIn('error', self.post(**{'X-OpenCoconut-Bridge': old}))

    def test_expiry(self):
        self.arm()
        with patch.object(bridge, '_WAIT', 0.02), patch.object(bridge, '_POLL', 0.02):
            self.assertIn('error', self.post())
            self.assertIsNone(self.action('poll')['request'])
        self.action('close')
        with patch.object(bridge, '_IDLE', 0.05):
            self.arm()
            deadline = time.monotonic() + 2
            while self.path.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(self.path.exists())
            with self.assertRaises(ValueError):
                self.action('poll')

    def test_disconnected_worker_cannot_leave_queued_edits(self):
        self.arm()
        peer, worker = socket.socketpair()
        with peer, worker, patch.object(bridge, '_POLL', 0.02):
            with bridge._lock:
                pending = self.pool.submit(bridge.call, self.token,
                                           dict(name='propose_edit', args={'replacement': 'a'}), peer)
                self.assertTrue(bridge._lock.wait_for(lambda: bool(bridge._active.jobs), 2))
                worker.close()
            self.assertIsNone(self.action('poll')['request'])
            with self.assertRaises(ValueError):
                pending.result(2)
