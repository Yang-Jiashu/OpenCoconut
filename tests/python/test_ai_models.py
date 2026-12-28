"""Model routing tests. Only a temporary settings directory and a loopback stub."""
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend import ai_models


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append((self.path, self.headers.get('Authorization'), payload))
        status, reply = self.server.response
        self.send_response(status)
        if 300 <= status < 400:
            self.send_header('Location', '/not-authorized')
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Stub)
        cls.url = 'http://127.0.0.1:' + str(cls.server.server_port)
        thread = threading.Thread(target=cls.server.serve_forever, args=(.02,), daemon=True)
        thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(thread.join, 2)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {}
        # The model code never reads the real process's credentials in tests.
        for change in (patch.object(ai_models, 'os', SimpleNamespace(environ=self.env, replace=os.replace)),
                       patch.object(ai_models, '_SESSIONS', {})):
            change.start()
            self.addCleanup(change.stop)
        self.server.requests = []
        self.server.response = 200, json.dumps({'choices':[{'message':{'content':'精简文本'}}]}).encode()
        self.cli = Mock(return_value='codex answer')

    def get(self):
        return ai_models.settings(self.root, dict(command='get'))

    def save(self, provider='compatible', model='demo', base=None, **args):
        url = self.url + '/v1' if base is None else base
        return ai_models.settings(self.root, dict(command='save', provider=provider, model=model,
                                                 baseUrl=url, **args))

    def ask(self, config, **args):
        return ai_models.ask(self.root, dict(revision=config['revision'], prompt='私人段落', **args), self.cli)

    def restart(self):
        ai_models._SESSIONS.clear()
        return self.get()

    def test_default_and_selected_codex_never_contact_a_gateway(self):
        initial = self.get()
        self.assertEqual((initial['provider'], initial['model'], initial['hasKey']), ('codex', '', False))
        self.assertEqual(initial, self.get())
        self.assertEqual(ai_models.ask(self.root, {'prompt':'old client'}, self.cli),'codex answer')
        self.cli.assert_called_once_with('old client', '')
        selected = self.save('codex','model-a',revision=initial['revision'])
        self.assertEqual(selected['baseUrl'],'')
        self.assertEqual(self.ask(selected),'codex answer')
        self.cli.assert_called_with('私人段落', 'model-a')
        with self.assertRaises(ValueError):
            ai_models.ask(self.root, {'prompt':'missing revision'}, self.cli)
        self.assertFalse(self.server.requests)

    def test_compatible_uses_bearer_and_session_key_only(self):
        config = self.save(apiKey='example-test-key')
        self.assertTrue(config['hasKey'])
        self.assertEqual(set(config), {'provider','model','baseUrl','hasKey','revision'})
        self.assertNotIn('example-test-key', repr(config))
        for file in self.root.iterdir():
            self.assertNotIn(b'example-test-key', file.read_bytes())
        updated = self.save(base=self.url+'/v1/', model='next', revision=config['revision'])
        self.assertNotEqual(config['revision'], updated['revision'])
        self.assertTrue(updated['hasKey'])
        self.assertEqual(self.ask(updated), '精简文本')
        endpoint, auth, payload = self.server.requests[0]
        self.assertEqual((endpoint, auth), ('/v1/chat/completions','Bearer example-test-key'))
        self.assertEqual(payload['model'], 'next')
        self.assertEqual(payload['messages'][-1], {'role':'user','content':'私人段落'})
        self.assertFalse(payload['stream'])
        self.assertFalse(self.restart()['hasKey'])
        self.cli.assert_not_called()

    def test_ollama_chat_and_no_rebinding_between_providers(self):
        self.save(apiKey='old-key')
        config = self.save('ollama', 'demo:8b', self.url+'/v1')
        self.assertFalse(config['hasKey'])
        config = self.save('ollama', 'demo:8b', self.url.replace('127.0.0.1','localhost'))
        self.server.response = 200, b'{"done":true,"message":{"content":"local reply"}}'
        self.assertEqual(self.ask(config),'local reply')
        self.assertEqual(self.server.requests[0][:2], ('/api/chat', None))
        self.assertEqual(self.server.requests[0][2]['model'], 'demo:8b')
        with_key = self.save('ollama', 'demo:8b', self.url, apiKey='local-key')
        self.ask(with_key)
        self.assertEqual(self.server.requests[1][1], 'Bearer local-key')
        self.assertFalse(self.save('ollama','demo:8b',self.url,apiKey='')['hasKey'])

    def test_environment_key_pins_once_and_never_follows_a_changed_address(self):
        saved = self.save()
        self.env['OPENCOCONUT_AI_KEY'] = 'environment-only'
        self.assertFalse(self.get()['hasKey'])
        active = self.restart()
        self.assertTrue(active['hasKey'])
        self.assertNotEqual(active['revision'], saved['revision'])
        self.ask(active)
        self.assertEqual(self.server.requests[0][1],'Bearer environment-only')
        changed = self.save(base=self.url+'/other/v1')
        self.assertFalse(changed['hasKey'])
        changed = self.restart()
        self.assertFalse(changed['hasKey'])
        self.ask(changed)
        self.assertIsNone(self.server.requests[1][1])
        self.save(apiKey='')
        self.assertFalse(self.restart()['hasKey'])
        self.assertNotIn(b'environment-only', next(self.root.iterdir()).read_bytes())

    def test_explicit_clear_disables_ambient_key_at_original_destination(self):
        self.save(apiKey='manual-key')
        self.env['OPENCOCONUT_AI_KEY'] = 'ambient-key'
        self.assertTrue(self.restart()['hasKey'])
        self.assertFalse(self.save(apiKey='')['hasKey'])
        self.assertFalse(self.restart()['hasKey'])

    def test_keyless_ollama_does_not_reserve_a_future_key_and_custom_prefixes_work(self):
        self.save('ollama', 'local:8b', self.url)
        self.save(base=self.url+'/v1beta/openai')
        self.env['OPENCOCONUT_AI_KEY'] = 'future-key'
        config = self.restart()
        self.ask(config)
        self.assertEqual(self.server.requests[-1][:2],
                         ('/v1beta/openai/chat/completions','Bearer future-key'))
        for prefix in ('/api/v3', '/compatible-mode/v1', ''):
            config = self.save(base=self.url+prefix)
            self.ask(config)
            self.assertEqual(self.server.requests[-1][:2], (prefix+'/chat/completions',None))

    def test_environment_present_before_first_save_cannot_follow_later_edits(self):
        self.env['OPENCOCONUT_AI_KEY'] = 'reserved'
        self.save()
        self.save(base=self.url+'/other')
        self.assertFalse(self.restart()['hasKey'])

    def test_invalid_urls_models_and_header_values_never_reach_network(self):
        initial = self.get()
        for base in ('http://example.org/v1', 'http://127.0.0.2/v1', 'http://localhost.example/v1',
                     'http://[::1]other/v1', 'http://localhost:0/v1', 'https://example.org:65536/v1',
                     'https://user:pass@host/v1', 'https://example.org/v1?key=private',
                     'https://example.org/v1#secret', 'https://example.org/v1/chat/completions',
                     'https://example.org/../../v1', 'https://example.org/\n/v1', 'file:///v1'):
            with self.subTest(base=base), self.assertRaises(ValueError):
                self.save(base=base)
        for args in [dict(model=''), dict(model='-tool'),dict(model='a b'),dict(model='x'*257),
                     dict(apiKey='example\nX-Fake: extra'),dict(provider='other')]:
            with self.assertRaises(ValueError):
                self.save(**args)
        self.assertEqual(self.get(), initial)
        self.assertFalse(self.server.requests)
        self.assertEqual(self.save(base='http://[::1]:8000/v1')['baseUrl'], 'http://[::1]:8000/v1')
        self.assertEqual(self.save(base='https://example.org/v1')['baseUrl'], 'https://example.org/v1')

    def test_redirect_malformed_failure_and_partial_responses_are_not_applied_or_echoed(self):
        cfg = self.save(apiKey='example-test-key')
        for code, reply in [(307, b'example-test-key'),(401, b'example-test-key'),(500, b'example-test-key'),
                            (200, b'example-test-key'),(200,b'{}'),
                            (200,b'{"choices":[{"finish_reason":"length","message":{"content":"partial"}}]}')]:
            self.server.response = code, reply
            with self.assertRaises(ValueError) as err:
                self.ask(cfg)
            self.assertNotIn('example-test-key',str(err.exception))
            self.assertNotIn('私人段落',str(err.exception))
        self.assertEqual(len(self.server.requests), 6)
        self.assertEqual({row[0] for row in self.server.requests},{'/v1/chat/completions'})
        self.cli.assert_not_called()

    def test_transport_and_cli_errors_are_sanitized(self):
        secret = 'private-transport-details'
        config = self.save()
        with patch.object(ai_models.http.client, 'HTTPConnection', side_effect=ValueError(secret)):
            with self.assertRaises(ValueError) as err:
                self.ask(config)
            self.assertNotIn(secret, str(err.exception))
        self.cli.side_effect = RuntimeError(secret)
        with self.assertRaises(ValueError) as err:
            self.ask(self.save('codex',''))
        self.assertNotIn(secret, str(err.exception))

    def test_inflight_reply_and_stale_tabs_do_not_cross_provider_changes(self):
        first = self.get()
        started, release = threading.Event(), threading.Event()

        def wait_for_edit(prompt, model):
            started.set()
            release.wait(3)
            return 'prior reply'

        self.cli.side_effect = wait_for_edit
        with ThreadPoolExecutor(1) as pool:
            prior = pool.submit(self.ask, first)
            self.assertTrue(started.wait(2))
            current = self.save(revision=first['revision'])
            release.set()
            with self.assertRaisesRegex(ValueError, '设置已变更'):
                prior.result(timeout=3)
        with self.assertRaises(ValueError):
            self.ask(first)
        with self.assertRaises(ValueError):
            self.save('ollama','local',self.url, revision=first['revision'])
        self.assertEqual(self.get(), current)
        self.assertFalse(self.server.requests)


if __name__ == '__main__':
    unittest.main()
