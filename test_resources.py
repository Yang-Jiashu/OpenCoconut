"""Validate resources locally. No online AI or conference requests."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import compiler
import resources


class ResourceTests(unittest.TestCase):
    def test_catalog(self):
        items = resources.catalog(strict=True)
        self.assertIn('blank', {t['id'] for t in items['templates']})
        skills = {s['id']: s['mode'] for s in items['skills']}
        self.assertEqual(skills['venue-check'], 'review')
        self.assertEqual(skills['polish'], 'edit')
        self.assertTrue(items['venues'])
        json.dumps(items, allow_nan=False)

    def test_skip_invalid_records_without_losing_valid_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            with patch.object(resources, 'BASE', root):
                (root/'templates').mkdir()
                (root/'templates/catalog.json').write_text('[]')
                directory = root/'skills'
                (directory/'venues').mkdir(parents=True)
                skill = directory/'demo.md'
                skill.write_text('# Demo\nDescription\n## edit\nUse plain text.')
                (directory/'external.md').symlink_to(skill)
                (directory/'bad.md').write_text('# Unsupported\nDescription\n## execute\nNo.')
                (directory/'venues/bad.json').write_text(json.dumps(dict(
                    title='Test', description='Example', checked='2026-01-01',
                    url='https://example.org/', templateUrl='javascript:void(0)',
                    requirements=['Example rule']
                )))
                with self.assertRaises(ValueError):
                    resources.catalog(strict=True)
                with self.assertWarns(RuntimeWarning):
                    catalog = resources.catalog()
                self.assertEqual([s['id'] for s in catalog['skills']], ['demo'])
                self.assertEqual(catalog['venues'], [])

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Run setup.sh to compile templates')
    def test_compile_templates(self):
        for item in resources.catalog(strict=True)['templates']:
            with self.subTest(template=item['id']), tempfile.TemporaryDirectory() as tmp:
                source = resources.BASE/'templates'/item['id']
                copied = shutil.copytree(source, Path(tmp)/'project')
                pdf = compiler.compile_pdf(copied/'main.tex')
                self.addCleanup(pdf.unlink, missing_ok=True)
                with pdf.open('rb') as data:
                    self.assertEqual(data.read(5), b'%PDF-')


if __name__ == '__main__':
    unittest.main()
