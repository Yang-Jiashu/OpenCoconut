"""Credential adapter tests never touch real keychains or network services."""
import ctypes as c
import os
import subprocess
import unittest
from unittest.mock import patch

from backend import credential_store as store


ACCOUNT = 'abcdef' * 10
KEY = 'test-secret_123'


class CredentialStoreTests(unittest.TestCase):
    def test_availability_without_access(self):
        with patch.object(store.sys, 'platform', 'darwin'), patch.object(c, 'CDLL') as library:
            self.assertTrue(store.available())
            library.return_value.SecItemCopyMatching.assert_not_called()
            library.side_effect = OSError()
            self.assertFalse(store.available())
        with patch.object(store.sys, 'platform', 'linux'), patch.object(os, 'access', return_value=True):
            with patch.dict(os.environ, {}, clear=True):
                self.assertFalse(store.available())
                os.environ['XDG_RUNTIME_DIR'] = '/run/user/fake'
                self.assertTrue(store.available())
        with patch.object(store.sys, 'platform', 'unsupported'):
            self.assertFalse(store.available())
            with self.assertRaises(ValueError):
                store.put(ACCOUNT, KEY)

    def test_invalid_arguments_and_unsafe_output(self):
        with patch.object(store.sys, 'platform', 'darwin'), patch.object(store, '_mac') as handler:
            for account in ('', 'a'*129, KEY, 'not hex', None):
                with self.assertRaises(ValueError):
                    store.delete(account)
            for key in ('', 'x'*8193, KEY+'\n', None):
                with self.assertRaises(ValueError):
                    store.put(ACCOUNT, key)
            handler.assert_not_called()
            for handler.return_value in (b'abc def', b'x'*8193, b'a\0b', b'\xff'):
                with self.assertRaises(ValueError):
                    store.get(ACCOUNT)

    def test_secret_tool_uses_stdin_and_separates_misses_from_errors(self):
        with patch.object(store.sys, 'platform', 'linux'), patch.object(subprocess, 'run') as run, \
                patch.dict(os.environ, {'OPENCOCONUT_AI_VOICE_KEY': KEY}):
            run.return_value = subprocess.CompletedProcess([], 0, b'', b'')
            self.assertIsNone(store.put(ACCOUNT, KEY))
            (command,), options = run.call_args
            self.assertEqual(command, ['/usr/bin/secret-tool', 'store', '--label=OpenCoconut',
                                       'service', store._SERVICE, 'account', ACCOUNT])
            self.assertNotIn(KEY, repr(command))
            self.assertNotIn(KEY, repr(options['env']))
            self.assertEqual(options['input'], KEY.encode())
            self.assertFalse(options.get('shell'))
            self.assertLessEqual(options['timeout'], 15)
            run.return_value = subprocess.CompletedProcess([], 0, KEY.encode(), b'')
            self.assertEqual(store.get(ACCOUNT), KEY)
            self.assertEqual(run.call_args.args[0][1], 'lookup')
            run.return_value = subprocess.CompletedProcess([], 1, b'', b'')
            self.assertEqual(store.get(ACCOUNT), '')
            self.assertIsNone(store.delete(ACCOUNT))
            self.assertEqual(run.call_args.args[0][1], 'clear')
            with self.assertRaises(ValueError):
                store.put(ACCOUNT, KEY)
            run.return_value = subprocess.CompletedProcess([], 1, b'', KEY.encode())
            with self.assertRaises(ValueError) as caught:
                store.get(ACCOUNT)
            self.assertNotIn(KEY, str(caught.exception))
            for error in (OSError(KEY), subprocess.TimeoutExpired(KEY, 5)):
                run.side_effect = error
                with self.assertRaises(ValueError) as caught:
                    store.put(ACCOUNT, KEY)
                self.assertNotIn(KEY, str(caught.exception))

    def test_windows_blob_size_persistence_and_cleanup(self):
        buf = c.create_string_buffer(KEY.encode())
        record = store._Credential(CredentialBlob=c.addressof(buf), CredentialBlobSize=len(KEY))
        target = store._SERVICE + ':' + ACCOUNT

        def write(ptr, flags):
            item = ptr._obj
            self.assertEqual((item.TargetName, item.Type, item.Persist, flags), (target, 1, 2, 0))
            self.assertEqual(c.string_at(item.CredentialBlob, item.CredentialBlobSize), KEY.encode())
            return 1

        def read(name, kind, flags, out):
            self.assertEqual((name, kind, flags), (target, 1, 0))
            c.cast(out, c.POINTER(c.POINTER(store._Credential)))[0] = c.pointer(record)
            return 1

        with patch.object(store.sys, 'platform', 'win32'), patch.object(c, 'WinDLL', create=True) as dll, \
                patch.object(c, 'get_last_error', create=True, return_value=1168) as err:
            api = dll.return_value
            api.CredWriteW.side_effect = write
            store.put(ACCOUNT, KEY)
            with self.assertRaises(ValueError):
                store.put(ACCOUNT, 'x' * 2561)
            api.CredWriteW.assert_called_once()
            api.CredReadW.side_effect = read
            self.assertEqual(store.get(ACCOUNT), KEY)
            api.CredFree.assert_called_once()
            record.CredentialBlobSize = 9000
            with self.assertRaises(ValueError):
                store.get(ACCOUNT)
            self.assertEqual(api.CredFree.call_count, 2)
            api.CredReadW.side_effect = None
            api.CredReadW.return_value = api.CredDeleteW.return_value = 0
            self.assertEqual(store.get(ACCOUNT), '')
            self.assertIsNone(store.delete(ACCOUNT))
            err.return_value = 5  # access denied
            with self.assertRaises(ValueError):
                store.delete(ACCOUNT)

    def test_keychain_add_only_if_missing_and_release_results(self):
        buf = c.create_string_buffer(KEY.encode())

        def read(query, result):
            result._obj.value = 99
            return 0

        with patch.object(store.sys, 'platform', 'darwin'), patch.object(c, 'CDLL') as framework, \
                patch.object(store, '_constant', return_value=1) as constant:
            api = framework.return_value
            api.CFStringCreateWithCString.return_value = 10
            api.CFDictionaryCreate.return_value = 20
            api.CFDataCreate.return_value = 30
            api.SecItemUpdate.side_effect = [-25300, 0, -25308]  # missing, success, locked
            api.SecItemAdd.return_value = 0
            store.put(ACCOUNT, KEY)
            api.CFDataCreate.assert_called_once_with(None, KEY.encode(), len(KEY))
            self.assertIn('kSecUseAuthenticationUIFail', [a.args[1] for a in constant.call_args_list])
            store.put(ACCOUNT, KEY)
            with self.assertRaises(ValueError):
                store.put(ACCOUNT, KEY)
            api.SecItemAdd.assert_called_once()
            api.SecItemCopyMatching.side_effect = read
            api.CFDataGetLength.return_value = len(KEY)
            api.CFDataGetBytePtr.return_value = c.addressof(buf)
            self.assertEqual(store.get(ACCOUNT), KEY)
            api.CFRelease.assert_any_call(99)
            api.SecItemCopyMatching.side_effect = [-25300, -25308]
            self.assertEqual(store.get(ACCOUNT), '')
            with self.assertRaises(ValueError):
                store.get(ACCOUNT)
            api.SecItemDelete.side_effect = [0, -25300, -25308]
            store.delete(ACCOUNT)
            store.delete(ACCOUNT)
            with self.assertRaises(ValueError):
                store.delete(ACCOUNT)
