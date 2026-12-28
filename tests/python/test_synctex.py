"""Line mapping tests use synthetic files, never require a PDF parser."""
import gzip
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import compiler
from backend import synctex


def pack(lines):
    return gzip.compress(('SyncTeX Version:1\nOutput:pdf\nMagnification:1000\nUnit:1\n'
                          'X Offset:0\nY Offset:0\nContent:\n'+lines+'Postamble:\n').encode())


class SyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / 'my project' / 'main.tex'
        self.part = self.main.parent / 'parts' / 'one.tex'
        self.part.parent.mkdir(parents=True)
        self.main.write_text(r'''\documentclass{article}
\begin{document}
Opening sentences on the first page.\par
\clearpage
\input{parts/one}
\end{document}
''')
        self.part.write_text('Some text from the first line\nmore from the second.\\par\n')
        cache = compiler.BuildCache(max_projects=1)
        self.addCleanup(cache.clear)
        change = patch.object(compiler, '_cache', cache)
        change.start()
        self.addCleanup(change.stop)

    def test_positions_in_a_discarded_shadow_and_late_inputs(self):
        shadow = self.root / 'gone'
        lines = (f'Input:1:{shadow}/main.tex\nInput:2:\n{{1\n'
                 '(1,3:4736287,8865055:22609920,469238,135003\n)\n}1\n'
                 f'Input:7:{shadow}/parts/one.tex\n{{2\n'
                 # The outer box points to the main document's end. The
                 # interior locations refer to two source lines in one paragraph.
                 '(1,6:8799519,8865055:22609920,469238,135003\n'
                 'g7,1:10492314,8865055\ng7,1:13773046,8865055\n'
                 'k7,2:16231302,8865055:12345\n'
                 'k1,6:31409439,8865055:12608470\n)\n}2\n')
        data = synctex.Index('token', shadow, pack(lines))
        result = synctex.mapping(data, self.main)
        self.assertEqual(result['main.tex'], [[3, 1, 72.0, 134.76]])
        self.assertEqual([p[:2] for p in result['parts/one.tex']], [[1, 2], [2, 2]])

    def test_incremental_paths_can_also_point_to_the_original_project(self):
        shadow = self.root/'gone'
        source = str(self.main)
        if self.main.drive:
            source = '\\\\?\\' + source
        lines = f'Input:1:{source}\nInput:2:{self.part}\n{{1\ng1,3:4736287,8865055\ng2,1:1000,2000\n}}1\n'
        data = synctex.Index('token', shadow, pack(lines))
        self.assertEqual(set(synctex.mapping(data, self.main)), {'main.tex','parts/one.tex'})

    def test_outside_hidden_and_unsupported_paths_are_not_published(self):
        outside = self.root / 'external.tex'
        outside.write_text('outside')
        for name in ['.hidden.tex', 'figure.pdf']:
            (self.main.parent / name).write_bytes(b'ignored')
        lines = '{1\n'
        for i, name in enumerate([outside, '../external.tex', '.hidden.tex', 'figure.pdf',
                                  'missing.tex', 'a:stream.tex', 'parts/one.tex'], 1):
            lines += f'Input:{i}:{name}\ng{i},1:4736287,8865055\n'
        data = synctex.Index('token', self.main.parent, pack(lines+'}1\n'))
        self.assertEqual(synctex.mapping(data, self.main), {'parts/one.tex': [[1, 1, 72.0, 134.76]]})

    def test_invalid_or_excessive_sidecars_return_no_map(self):
        path = self.root/'main.synctex.gz'
        self.assertIsNone(synctex.capture(path, self.root))
        path.write_bytes(b'not compressed')
        self.assertIsNone(synctex.capture(path, self.root))
        packed = pack('Input:1:main.tex\n{1\ng1,1:1000,1000\ng1,2:1000,2000\n}1\n')
        path.write_bytes(packed)
        with patch.object(synctex, '_PACKED', len(packed)-1):
            self.assertIsNone(synctex.capture(path, self.root))
        data = synctex.capture(path, self.main.parent)
        self.assertTrue(synctex.mapping(data, self.main))
        for bad in [packed[:-2], gzip.compress(b'other'), packed+packed, pack('Input:oops\n')]:
            self.assertEqual(synctex.mapping(data._replace(packed=bad), self.main), {})
        for key in ('_EXPANDED', '_MAX_POINTS'):
            with patch.object(synctex, key, 1):
                self.assertEqual(synctex.mapping(data, self.main), {})

    def build(self, main=None, **options):
        built = compiler.build(main or self.main, **options)
        if built.path:
            self.addCleanup(built.path.unlink, missing_ok=True)
        return built

    def test_lazy_index_is_scoped_to_build_and_project_not_pdf_hash(self):
        def fake_engine(args, cwd, **kwargs):
            self.assertIn('--synctex', args)
            self.assertIn('--untrusted', args)
            out = Path(args[args.index('-o')+1])
            (out/'main.pdf').write_bytes(b'%PDF-1.5\n%%EOF')
            (out/'main.aux').write_bytes(b'aux')
            Path(args[args.index('--makefile-rules')+1]).write_bytes(b'main.pdf : main.tex')
            (out/'main.synctex.gz').write_bytes(pack(f'Input:1:{cwd.resolve()}/main.tex\n{{1\ng1,3:1000,1000\n}}1\n'))
            return subprocess.CompletedProcess(args, 0)

        other = self.root/'other'/'main.tex'
        other.parent.mkdir()
        other.write_bytes(self.main.read_bytes())
        with patch.object(compiler.subprocess, 'run', side_effect=fake_engine), \
                patch.object(synctex, 'mapping', wraps=synctex.mapping) as parse:
            first = self.build(strict=True)
            self.assertTrue(first.sync)
            self.assertEqual(compiler.sync_map(other, first.sync), {})
            self.assertEqual(compiler.sync_map(self.main, None), {})
            parse.assert_not_called()
            self.assertTrue(compiler.sync_map(self.main, first.sync))
            self.part.write_text('edited')
            self.assertEqual(compiler.sync_map(self.main, first.sync), {})
            second = self.build(strict=True)
            self.assertEqual(first.etag, second.etag)
            self.assertNotEqual(first.sync, second.sync)
            self.assertEqual(compiler.sync_map(self.main, first.sync), {})
            self.assertTrue(compiler.sync_map(self.main, second.sync))
            self.build(other)
            self.assertEqual(compiler.sync_map(self.main, second.sync), {})

    def test_engine_without_synctex_still_produces_the_pdf(self):
        def fake_engine(args, stdout, **kwargs):
            self.assertIn('--untrusted', args)
            if '--synctex' in args:
                stdout.write(b"unexpected argument '--synctex'")
                return subprocess.CompletedProcess(args, 2)
            out = Path(args[args.index('-o')+1])
            (out/'main.pdf').write_bytes(b'%PDF-1.5\n%%EOF')
            return subprocess.CompletedProcess(args, 0)

        with patch.object(compiler.subprocess, 'run', side_effect=fake_engine) as run:
            built = self.build()
        self.assertEqual(run.call_count, 2)
        self.assertIsNone(built.sync)
        self.assertTrue(built.path.is_file())

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic or run the launcher first')
    def test_nested_tex_on_a_later_page_after_incremental_build(self):
        first = self.build()
        self.assertTrue(compiler.sync_map(self.main, first.sync).get('parts/one.tex'))
        self.part.write_text('\n'+self.part.read_text())
        second = self.build()
        positions = compiler.sync_map(self.main, second.sync)
        if 'main.tex' not in positions:
            index = self.cache.lookup(self.main).metadata.sync
            inputs = [r for r in gzip.decompress(index.packed).splitlines()
                      if r.startswith(b'Input:') and r.endswith((b'main.tex', b'one.tex'))] if index else []
            self.fail(f'Missing main anchor for {inputs!r} in {index.cwd if index else None}, keys {list(positions)}')
        self.assertIn([3, 1], [p[:2] for p in positions['main.tex']])
        body = [p[:2] for p in positions['parts/one.tex']]
        self.assertIn([2, 2], body)
        self.assertIn([3, 2], body)
        self.assertFalse(list(self.main.parent.rglob('*.synctex.gz')))


if __name__ == '__main__':
    unittest.main()
