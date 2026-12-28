"""Verify optional math resources using synthetic archives and no network."""
import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bootstrap


def archive(files, link=None):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as package:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            package.addfile(info, io.BytesIO(content))
        if link:
            info = tarfile.TarInfo(link)
            info.type = tarfile.SYMTYPE
            info.linkname = 'regular'
            package.addfile(info)
    return data.getvalue()


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        for change in (patch.object(bootstrap, 'BASE', self.base),
                       patch.object(bootstrap, 'engine_path', return_value=Path(__file__)),
                       patch.object(bootstrap, 'BROWSER', []),
                       patch('bootstrap.subprocess.run'), patch('builtins.print')):
            change.start()
            self.addCleanup(change.stop)

    def test_only_selected_files_installed_and_reused_offline(self):
        files = {name: path.encode() for name, path in bootstrap.KATEX_MEMBERS.items()}
        data = archive({**files, 'package/../../unexpected.js': b'ignored'})
        digest = hashlib.sha256(b''.join(hashlib.sha256(value).digest() for value in sorted(files.values())))
        with patch.object(bootstrap, 'KATEX_SHA256', hashlib.sha256(data).hexdigest()), \
                patch.object(bootstrap, 'KATEX_FILES_SHA256', digest.hexdigest()), \
                patch('bootstrap.urllib.request.urlopen', side_effect=lambda *a, **k: io.BytesIO(data)) as get:
            bootstrap.ensure()
            self.assertTrue(bootstrap.katex_ready())
            actual = {p.relative_to(self.base).as_posix() for p in self.base.rglob('*') if p.is_file()}
            self.assertEqual(actual, bootstrap.KATEX_ASSETS | {'katex/LICENSE'})
            bootstrap.ensure()
            self.assertEqual(get.call_count, 1)
            (self.base / 'katex/katex.min.js').write_bytes(b'changed')
            self.assertFalse(bootstrap.katex_ready())
            bootstrap.ensure()
            self.assertTrue(bootstrap.katex_ready())
            self.assertEqual(get.call_count, 2)

    def test_offline_and_bad_hash_skip_only_optional_assets(self):
        for error in (OSError('offline'), io.BytesIO(b'wrong digest')):
            with patch('bootstrap.urllib.request.urlopen', side_effect=[error]) as get:
                bootstrap.ensure()
                get.assert_called_once_with(bootstrap.KATEX_URL, timeout=5)
                self.assertFalse(bootstrap.katex_ready())
                self.assertFalse(list(self.base.iterdir()))
        required = [('https://example.invalid/required.tgz', '0'*64, {'required': 'required.js'})]
        with patch.object(bootstrap, 'BROWSER', required), \
                patch('bootstrap.urllib.request.urlopen', return_value=io.BytesIO(b'bad')), \
                self.assertRaisesRegex(RuntimeError, 'Checksum'):
            bootstrap.ensure()

    def test_linked_member_rejected_before_publishing_any_file(self):
        data = archive({'regular': b'data'}, link='link')
        with patch('bootstrap.urllib.request.urlopen', return_value=io.BytesIO(data)), \
                self.assertRaisesRegex(ValueError, 'regular file'):
            bootstrap.install(bootstrap.KATEX_URL, hashlib.sha256(data).hexdigest(),
                              {'regular': 'katex/main.js', 'link': 'katex/fonts/data.woff2'})
        self.assertFalse(list(self.base.iterdir()))


if __name__ == '__main__':
    unittest.main()
