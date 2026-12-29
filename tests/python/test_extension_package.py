"""Check the two VSIX distributions without contacting a registry."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import package_release


class ExtensionPackageTests(unittest.TestCase):
    def test_update_command_and_implementation_ship_together(self):
        for marketplace in (True, False):
            with self.subTest(marketplace=marketplace), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp)

                def inspect_package(args, *, cwd, check):
                    manifest = json.loads((cwd / 'package.json').read_text(encoding='utf8'))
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
