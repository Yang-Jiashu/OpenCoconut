"""The OS credential store is always mocked. No model requests leave the process."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import ai_models, credential_store, remembered_keys, voice


class RememberedKeysTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.store = {}
        for change in (patch.object(ai_models, '_SESSIONS', {}),
                       patch.object(voice, '_SESSIONS', {}),
                       patch.dict(os.environ, {'OPENCOCONUT_AI_KEY': '', 'OPENCOCONUT_AI_VOICE_KEY': ''}),
                       patch.object(credential_store, 'available', return_value=True),
                       patch.object(credential_store, 'get', side_effect=lambda k: self.store.get(k, '')),
                       patch.object(credential_store, 'put', side_effect=self.store.__setitem__),
                       patch.object(credential_store, 'delete', side_effect=lambda k: self.store.pop(k, None))):
            change.start()
            self.addCleanup(change.stop)

    def config(self, kind, command='get', **args):
        if kind is ai_models and command == 'save':
            args.setdefault('provider', 'compatible')
            args.setdefault('baseUrl', 'https://api.openai.com/v1')
            args.setdefault('model', 'demo')
        result = kind.settings(self.root, dict(command=command, includeStorage=True, **args))
        for file in self.root.iterdir():
            self.assertNotIn(b'fake-secret', file.read_bytes())
        self.assertNotIn('fake-secret', repr((result, kind._SESSIONS)))
        return result

    def restart(self, kind):
        kind._SESSIONS.clear()
        return self.config(kind)

    def test_remember_migrate_replace_uncheck_and_forget_for_both_clients(self):
        for kind in (ai_models, voice):
            with self.subTest(kind=kind.__name__):
                initial = self.config(kind, 'save', apiKey='fake-secret-1')
                self.assertFalse(initial['remembered'])
                self.assertTrue(initial['canRemember'])
                credential_store.get.assert_not_called()
                saved = self.config(kind, 'save', remember=True, revision=initial['revision'])
                self.assertTrue(saved['remembered'])
                self.assertEqual(list(self.store.values()), ['fake-secret-1'])
                with self.assertRaises(ValueError):
                    self.config(kind, 'save', revision=initial['revision'], apiKey='')
                self.assertTrue(self.restart(kind)['hasKey'])
                self.assertTrue(self.config(kind, 'save', model='new-model')['remembered'])
                self.config(kind, 'save', remember=True, apiKey='fake-secret-2')
                self.assertEqual(list(self.store.values()), ['fake-secret-2'])
                session = self.config(kind, 'save', remember=False)
                self.assertTrue(session['hasKey'])
                self.assertFalse(session['remembered'])
                self.assertFalse(self.store)
                self.assertFalse(self.restart(kind)['hasKey'])
                self.config(kind, 'save', remember=True, apiKey='fake-secret-3')
                self.config(kind, 'save', remember=True, apiKey='')
                self.assertFalse(self.store)
                self.assertFalse(self.restart(kind)['hasKey'])
                credential_store.get.reset_mock()

    def test_realtime_text_providers_and_base_paths_are_distinct_after_switching(self):
        text = self.config(ai_models, 'save', remember=True, apiKey='fake-secret-text')
        self.config(voice, 'save', remember=True, apiKey='fake-secret-realtime')
        self.assertFalse(self.config(ai_models, 'save', provider='ollama')['hasKey'])
        self.config(ai_models, 'save', provider='ollama', remember=True, apiKey='fake-secret-ollama')
        self.assertFalse(self.config(ai_models, 'save', baseUrl='https://api.openai.com/other')['hasKey'])
        self.config(ai_models, 'save', provider='codex')
        saved = self.restart(ai_models)
        self.assertFalse(saved['hasKey'])
        self.assertEqual(saved['savedTargets'], [
            dict(provider=p, baseUrl=text['baseUrl']) for p in ('compatible', 'ollama')])
        self.assertEqual(len(self.store), 3)
        for provider in ['compatible', 'ollama']:
            current = self.config(ai_models, 'save', provider=provider, baseUrl='https://API.OpenAI.com/v1/')
            self.assertTrue(current['hasKey'] and current['remembered'])
            with patch.object(ai_models, '_chat', return_value='ok') as chat:
                ai_models.ask(self.root, dict(prompt='sample', revision=current['revision']), None)
                secret = chat.call_args.args[0].key.value
                self.assertEqual(secret, 'fake-secret-' + ('text' if provider == 'compatible' else 'ollama'))
        self.config(ai_models, 'save', apiKey='')
        self.assertEqual(set(self.store.values()), {'fake-secret-realtime', 'fake-secret-ollama'})
        self.assertTrue(self.restart(voice)['remembered'])
        self.assertEqual(voice._SESSIONS[self.root / 'voice-model.json'].key.value, 'fake-secret-realtime')

    def test_environment_key_is_never_promoted_or_used_to_replace_a_missing_key(self):
        for kind, env in [(ai_models, 'OPENCOCONUT_AI_KEY'), (voice, 'OPENCOCONUT_AI_VOICE_KEY')]:
            self.config(kind, 'save')
            os.environ[env] = 'fake-secret-ambient'
            self.assertTrue(self.restart(kind)['hasKey'])
            with self.assertRaisesRegex(ValueError, '手动填写'):
                self.config(kind, 'save', remember=True)
            self.assertFalse(self.store)
            self.config(kind, 'save', remember=True, apiKey='fake-secret-manual')
            self.store.clear()  # Removed by the OS user outside the app.
            failed = self.restart(kind)
            self.assertTrue(failed['remembered'] and failed['storageError'])
            self.assertFalse(failed['hasKey'])
            self.config(kind, 'save', apiKey='', revision=failed['revision'])
            self.assertFalse(self.restart(kind)['hasKey'])

    def test_forgetting_a_different_endpoint_preserves_the_environment_binding(self):
        os.environ['OPENCOCONUT_AI_KEY'] = 'fake-secret-ambient'
        self.config(ai_models, 'save')
        self.assertTrue(self.restart(ai_models)['hasKey'])
        other = 'https://gateway.example/v1'
        self.config(ai_models, 'save', baseUrl=other, apiKey='fake-secret-other', remember=True)
        self.config(ai_models, 'save', baseUrl=other, apiKey='')
        self.assertFalse(self.restart(ai_models)['hasKey'])
        self.config(ai_models, 'save')
        self.assertTrue(self.restart(ai_models)['hasKey'])
        self.assertFalse(self.store)

    def test_vault_unavailable_keeps_configuration_editable_and_retries_on_get(self):
        for kind in (ai_models, voice):
            with patch.object(credential_store, 'available', return_value=False):
                initial = self.config(kind)
                self.assertFalse(initial['canRemember'])
                with self.assertRaises(ValueError):
                    self.config(kind, 'save', apiKey='fake-secret', remember=True)
                self.assertEqual(initial, self.config(kind))
                self.assertTrue(self.config(kind, 'save', apiKey='fake-secret')['hasKey'])
            self.config(kind, 'save', remember=True)
            with patch.object(credential_store, 'get', side_effect=ValueError('fake-secret')):
                locked = self.restart(kind)
                self.assertFalse(locked['hasKey'])
                self.assertTrue(locked['storageError'])
                self.assertEqual(self.config(kind), locked)
            self.assertTrue(self.config(kind)['hasKey'])

    def test_failed_key_or_metadata_write_does_not_commit_partial_credentials(self):
        for kind in (ai_models, voice):
            initial = self.config(kind, 'save', apiKey='fake-secret-before', remember=True)
            before = self.store.copy()
            with patch.object(remembered_keys.os, 'replace', side_effect=OSError):
                for key in ('fake-secret-after', ''):
                    with self.assertRaises(ValueError):
                        self.config(kind, 'save', remember=True, apiKey=key)
                    self.assertEqual(before, self.store)
            with patch.object(credential_store, 'put', side_effect=ValueError):
                with self.assertRaises(ValueError):
                    self.config(kind, 'save', remember=True, apiKey='fake-secret-after')
            for invalid in [1, 'yes', None]:
                with self.assertRaises(ValueError):
                    self.config(kind, 'save', remember=invalid)
            self.assertEqual(initial, self.config(kind))
            self.assertTrue(self.restart(kind)['hasKey'])
