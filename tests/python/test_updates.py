"""Stable releases only. Test install and restart without network or home access."""
import hashlib
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import launcher
from backend import updates


def archive(version='0.2.0', extra=None):
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, 'w') as bundle:
        for name in ('backend/cli.py','backend/server.py','backend/__init__.py',
                     'frontend/index.html','frontend/js/app.js','third_party/cpmo/duplex.js','VERSION'):
            bundle.writestr('OpenCoconut-'+version+'/'+name, version)
        if extra:
            bundle.writestr('OpenCoconut-'+version+'/'+extra, 'bad')
    return raw.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root/'VERSION').write_text('0.1.0')
        (self.root/'paper.tex').write_text('Private')
        self.app = updates.Updater(self.root, self.root, self.root/'state')
        self.raw = archive()
        self.url = 'https://github.com/'+updates.REPO+'/releases/download/v0.2.0/OpenCoconut-0.2.0.zip'
        self.asset = dict(name='OpenCoconut-0.2.0.zip',browser_download_url=self.url,
                          digest='sha256:'+hashlib.sha256(self.raw).hexdigest())
        self.release = dict(tag_name='v0.2.0',draft=False,prerelease=False,assets=[self.asset])

    def fetch(self, url, limit):
        if url == updates.API:
            return json.dumps(self.release).encode()
        self.assertEqual(url, self.url)
        return self.raw

    def test_numeric_version_order_and_rejections(self):
        self.assertGreater(launcher.number('1.10.0'), launcher.number('1.9.9'))
        for value in ('0.1.0-beta','../other','1.2','01.1.1','-1.0.0',None):
            with self.assertRaises(ValueError):
                launcher.number(value)
        with patch.object(updates,'fetch',self.fetch):
            self.release['prerelease'] = True
            with self.assertRaises(ValueError):
                updates.latest()
            self.release['prerelease'] = False
            self.asset['browser_download_url'] = 'https://other.invalid/app.zip'
            with self.assertRaises(ValueError):
                updates.latest()

    def test_notify_install_restart_and_recover_missing_file(self):
        with patch.object(updates,'fetch',self.fetch), patch.object(self.app,'prepare') as setup:
            self.app.check()
            setup.assert_not_called()
            self.assertTrue(self.app.action('status')['available'])
            self.assertEqual(launcher.active(self.root), self.root)
            self.app.check(install=True)
            setup.assert_called_once()
        self.assertEqual(self.app.action('status')['pending'],'0.2.0')
        new_root = launcher.active(self.root)
        self.assertNotEqual(new_root,self.root)
        self.assertEqual((self.root/'VERSION').read_text(),'0.1.0')
        self.assertEqual((self.root/'paper.tex').read_text(),'Private')
        next_app = updates.Updater(self.root,new_root,self.root/'state')
        self.assertEqual(next_app.action('status')['pending'],'')
        with patch.object(updates.threading,'Thread') as thread:
            next_app.action('startup')
            thread.assert_not_called()
        (new_root/'backend/server.py').unlink()
        self.assertEqual(launcher.active(self.root),self.root)

    def test_public_api_quota_falls_back_to_stable_asset(self):
        limit = updates.urllib.error.HTTPError(updates.API,403,'quota',{},None)
        sha = hashlib.sha256(self.raw).hexdigest()
        payload = (sha+'  OpenCoconut-0.2.0.zip\n'+sha+'  opencoconut-0.2.0.vsix\n').encode()
        with patch.object(updates, 'fetch', side_effect=[limit, payload]) as get:
            self.assertEqual(updates.latest(), ('0.2.0',self.url,sha))
            self.assertTrue(get.call_args.args[0].endswith('/releases/latest/download/SHA256SUMS'))
        with patch.object(updates, 'fetch', side_effect=[limit, payload*2]), self.assertRaises(ValueError):
            updates.latest()

    def test_digest_and_setup_failure_keep_old_version(self):
        self.app.action('mode','auto')
        with patch.object(updates,'fetch',self.fetch), patch.object(self.app,'prepare',side_effect=OSError) as prepare:
            self.raw += b'extra'
            self.app.check()
            prepare.assert_not_called()
            self.assertTrue(self.app.error)
            self.raw = self.raw[:-5]
            self.app.check()
            prepare.assert_called_once()
            self.assertEqual(launcher.active(self.root),self.root)
            self.assertFalse((self.root/'.opencoconut/current').exists())

    def test_reject_unsafe_archive_and_staged_pointer(self):
        for name in ('../other','D:/test','/root','a/../../target','NUL','a/aux.txt'):
            with tempfile.TemporaryDirectory() as work, self.assertRaises(ValueError):
                updates.unpack(archive(extra=name),Path(work),'0.2.0')
        # zipfile.writestr normalizes backslashes on Windows. Patch both
        # local and central headers to exercise the same raw ZIP on every OS.
        raw = archive(extra='bad+file')
        for sep in (b'\\',b'\0'):
            with tempfile.TemporaryDirectory() as work, self.assertRaises(ValueError):
                updates.unpack(raw.replace(b'bad+file',b'bad'+sep+b'file'),Path(work),'0.2.0')
        updates.atomic(self.root/'.opencoconut/current','../outside')
        self.assertEqual(launcher.active(self.root),self.root)

    def test_git_is_not_modified_and_manual_stays_offline(self):
        (self.root/'.git').mkdir()
        app = updates.Updater(self.root,self.root,self.root/'state')
        with patch.object(updates.threading,'Thread') as thread:
            app.action('mode','off')
            app.action('startup')
            with self.assertRaises(ValueError):
                app.action('mode','auto')
            with self.assertRaises(ValueError):
                app.action('install')
            thread.assert_not_called()
        with patch.object(updates,'fetch',self.fetch):
            app.check()
            self.assertTrue(app.action('status')['available'])
        self.assertFalse((self.root/'.opencoconut').exists())
