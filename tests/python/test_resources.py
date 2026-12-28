"""Validate resources locally. No online AI or conference requests."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import compiler
from backend import resources


class ResourceTests(unittest.TestCase):
    def test_catalog(self):
        items = resources.catalog(strict=True)
        self.assertIn('blank', {t['id'] for t in items['templates']})
        skills = {s['id']: s['mode'] for s in items['skills']}
        self.assertEqual(skills['venue-check'], 'review')
        self.assertEqual(skills['polish'], 'edit')
        self.assertTrue(items['venues'])
        json.dumps(items, allow_nan=False)

    def test_mark_older_editions_without_assuming_release_year(self):
        items = resources._mark_archives([dict(id=slug) for slug in
            ['demo-2027', 'demo-2023', 'demo-2026', 'other-2025', 'demo']])
        self.assertEqual([item['archived'] for item in items], [False, True, True, False, False])

    def test_pending_template_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve()/'upcoming-2027.json'
            record = dict(title='Upcoming', description='Example', checked='2026-12-28',
                          field='vision', url='https://example.org/authors',
                          cfpUrl='https://example.org/call', templateUrl=None,
                          requirements=['Example rule'])
            path.write_text(json.dumps(record))
            self.assertEqual(resources._venue(path), dict(record, id=path.stem))
            for field, value in [('field', 'unknown'), ('cfpUrl', 'javascript:alert(1)'),
                                 ('templateUrl', 'https://example.org\\@other.org/')]:
                path.write_text(json.dumps({**record, field: value}))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    resources._venue(path)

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
                try:
                    (directory/'external.md').symlink_to(skill)
                except (OSError, NotImplementedError):
                    pass  # Windows may require extra privileges to create links.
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
