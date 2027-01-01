"""Check the release assets and both VSIX distributions without a registry."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

from backend import package, updates
from tools import package_release


class ExtensionPackageTests(unittest.TestCase):
    def test_codex_plugin_includes_project_license(self):
        root = package_release.ROOT
        plugin = root / 'plugins/opencoconut'
        info = json.loads((plugin / '.codex-plugin/plugin.json').read_text(encoding='utf8'))
        text = (root / 'LICENSE').read_text(encoding='utf8')
        self.assertEqual((plugin / 'LICENSE').read_text(encoding='utf8'), text)
        self.assertIn('SPDX-License-Identifier: ' + info['license'] + '\n', text)

    def test_update_command_and_implementation_ship_together(self):
        for marketplace in (True, False):
            with self.subTest(marketplace=marketplace), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp)

                def inspect_package(args, *, cwd, check):
                    manifest = json.loads((cwd / 'package.json').read_text(encoding='utf8'))
                    self.assertEqual(manifest['license'], 'SEE LICENSE IN LICENSE.txt')
                    self.assertEqual((cwd / 'LICENSE.txt').read_bytes(),
                                     (package_release.ROOT / 'LICENSE').read_bytes())
                    features = manifest['contributes']
                    commands = {c['command'] for c in features['commands']}
                    self.assertEqual(manifest['publisher'] + '.' + manifest['name'], 'Yang-Jiashu.opencoconut')
                    self.assertIn('opencoconut.preview', commands)
                    self.assertTrue((cwd / manifest['icon']).is_file())
                    self.assertTrue((cwd / 'runtime/backend/compiler.py').is_file())
                    self.assertEqual('opencoconut.update' in commands, not marketplace)
                    self.assertEqual('opencoconut.checkUpdates' in features['configuration']['properties'], not marketplace)
                    self.assertEqual((cwd / 'update.js').exists(), not marketplace)
                    Path(args[args.index('--out') + 1]).write_bytes(b'vsix')

                with patch.object(package_release.subprocess, 'check_output', return_value=b'VERSION\0'), \
                        patch.object(package_release.subprocess, 'run', side_effect=inspect_package) as vsce:
                    package_release.package(dest, 'vsce', marketplace=marketplace)
                    vsce.assert_called_once()
                self.assertEqual(len(list(dest.glob('*.vsix'))), 1)
                self.assertEqual((dest / 'SHA256SUMS').is_file(), not marketplace)
                self.assertEqual(bool(list(dest.glob('*.zip'))), not marketplace)

    @unittest.skipUnless((package_release.ROOT / '.git').exists(), 'requires a Git checkout')
    def test_desktop_update_and_example_imports(self):
        version = (package_release.ROOT / 'VERSION').read_text('ascii').strip()
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp).resolve()
            with patch.object(package_release, 'build_vsix', lambda path, *_: path.write_bytes(b'vsix')):
                package_release.package(dest, 'vsce', tag='v' + version)
            desktop = dest / f'OpenCoconut-{version}.zip'
            reviewer = dest / 'Reviewer.zip'
            plan = dest / 'VoicePlan.zip'
            sums = (dest / 'SHA256SUMS').read_bytes()
            files = [desktop, dest / f'opencoconut-{version}.vsix', reviewer, plan]
            hashes = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files}
            self.assertCountEqual(sums.decode('ascii').splitlines(),
                                  [digest + '  ' + name for name, digest in hashes.items()])
            url = f'https://github.com/{updates.REPO}/releases/download/v{version}/{desktop.name}'
            quota = HTTPError(updates.API, 403, 'quota', {}, None)
            with patch.object(updates, 'fetch', side_effect=[quota, sums]):
                self.assertEqual(updates.latest(), (version, url, hashes[desktop.name]))
            app = dest / 'app'
            self.assertLessEqual(desktop.stat().st_size, updates.LIMIT)
            updates.unpack(desktop.read_bytes(), app, version)
            for rel in ('.agents/plugins/marketplace.json', 'plugins/opencoconut/.codex-plugin/plugin.json',
                        'plugins/opencoconut/.mcp.json', 'plugins/opencoconut/server.py',
                        'frontend/js/voice-plan.js', 'frontend/js/paper-search.js',
                        'backend/voice_check.py', 'backend/snapshots.py'):
                self.assertTrue((app / rel).is_file(), rel)

            for example, folder, names in (
                    (reviewer, 'reviewer', ('main.tex', 'latency.sty', 'samples.tex')),
                    (plan, 'plan', ('main.tex', 'equations.tex'))):
                with self.subTest(example=example.name):
                    with ZipFile(example) as archive:
                        self.assertCountEqual(archive.namelist(), names)
                    with patch.object(package, 'projects_dir', return_value=dest / 'projects'), \
                            patch.dict(package._import_roots), example.open('rb') as stream:
                        main = package.import_zip(example.name, stream, example.stat().st_size)
                    self.assertEqual(main.name, 'main.tex')
                    for name in names:
                        actual = (main.parent / name).read_bytes()
                        self.assertEqual(actual, (app / 'tools/demo' / folder / name).read_bytes())
