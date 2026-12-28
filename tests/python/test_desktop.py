"""Platform paths, installer integrity and localhost smoke tests."""
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from subprocess import PIPE, Popen
from unittest.mock import patch

from backend import bootstrap
from backend import desktop
from backend import paths
from backend import server


class DesktopTests(unittest.TestCase):
    def test_targets(self):
        expected = [('darwin','arm64','aarch64-apple-darwin.tar.gz'),
                    ('darwin','x86_64','x86_64-apple-darwin.tar.gz'),
                    ('win32','AMD64','x86_64-pc-windows-msvc.zip'),
                    ('linux','aarch64','aarch64-unknown-linux-musl.tar.gz'),
                    ('linux','x86_64','x86_64-unknown-linux-musl.tar.gz')]
        for platform, machine, filename in expected:
            name, digest = bootstrap.target(platform, machine)
            self.assertEqual(name, filename)
            self.assertRegex(digest, r'^[a-f0-9]{64}$')
        with self.assertRaises(RuntimeError):
            bootstrap.target('unknown', 'unknown')

    def test_cli_model_and_secret_isolation(self):
        def fake(args, **opts):
            self.assertEqual(args[args.index('--model') + 1], 'test-model')
            self.assertNotIn('OPENCOCONUT_AI_KEY', opts['env'])
            self.assertTrue(opts['input'].endswith('sample'))
            self.assertNotIn('sample', args)
            Path(args[args.index('-o') + 1]).write_text('suggestion', encoding='utf8')
            return server.sp.CompletedProcess(args, 0)
        with patch.dict(os.environ, OPENCOCONUT_AI_KEY='test-only'), \
                patch.object(desktop, 'codex_cli', return_value='codex'), \
                patch.object(server.sp, 'run', side_effect=fake):
            self.assertEqual(server.assistant('sample', 'test-model'), 'suggestion')

    def test_asset_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(bootstrap,'VENDOR',Path(tmp)):
            with patch.object(urllib.request, 'urlopen', return_value=io.BytesIO(b'bad')):
                with self.assertRaisesRegex(RuntimeError, 'Checksum'):
                    bootstrap.install('https://example.invalid/test.zip', '0'*64, {'a':'b'})
            self.assertFalse(list(Path(tmp).iterdir()))

    def test_paths_and_mime(self):
        self.assertEqual(paths.safe_stem('Aux'), '-Aux')
        self.assertEqual(paths.safe_stem('Paper: A/B'), 'Paper- A-B')
        self.assertEqual(server.response_type(Path('test.js')), 'application/javascript')
        self.assertEqual(server.response_type(Path('test.zip')), 'application/zip')
        with patch.object(desktop.sp,'run') as command:
            command.return_value.returncode = 0
            command.return_value.stdout = ''
            self.assertIsNone(desktop.choose_main())

    @unittest.skipUnless((paths.VENDOR/'cm.js').exists() and paths.engine_path().is_file(),
                         'Run the installer first')
    def test_loopback(self):
        # Only read application resources. Never access the local project catalogue.
        process = Popen([sys.executable, '-X', 'utf8', 'run.py', '--no-browser'],
                        stdout=PIPE, cwd=paths.BASE, text=True, encoding='utf8')
        try:
            url = next(line.strip() for line in process.stdout if line.startswith('http://127.0.0.1:'))
            with urllib.request.urlopen(url,timeout=8) as r:
                html = r.read().decode()
            token = re.search(r'name="session" content="([^"]+)"', html)[1]
            for name in re.findall(r'(?:src|href)="([\w.-]+\.(?:js|css|svg))"',html):
                with urllib.request.urlopen(url + '/' + name,timeout=8) as r:
                    self.assertTrue(r.read())
            req = urllib.request.Request(url,b'{"op":"catalog"}',{'X-Session':token})
            with urllib.request.urlopen(req,timeout=8) as r:
                self.assertTrue(json.load(r)['value']['venues'])
        finally:
            process.terminate()
            process.wait(timeout=10)
            process.stdout.close()
