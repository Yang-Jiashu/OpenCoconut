"""Run with python3 -m unittest test_compiler after installing Tectonic."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import compiler


@unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic or run the project launcher first')
class CompilerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.main = self.root / 'paper.tex'

    def compile(self):
        pdf = compiler.compile_pdf(self.main)
        self.addCleanup(pdf.unlink, missing_ok=True)
        self.assertNotEqual(pdf.parent, self.root)
        with pdf.open('rb') as data:
            self.assertEqual(data.read(5), b'%PDF-')
        return pdf

    def test_reference_changes_and_failed_run(self):
        section = self.root / 'sections'
        section.mkdir()
        chapter = section / 'intro.tex'
        self.main.write_text(r'''\documentclass{article}
\begin{document}
See Section~\ref{intro}.
\include{sections/intro}
\end{document}''')
        chapter.write_text(r'\section{Intro}\label{intro}')
        first = self.compile()
        seed = compiler._seed
        self.assertIn(b'newlabel{intro}{{1}', seed[Path('sections/intro.aux')])
        chapter.write_text(r'\invalidcommand')
        with self.assertRaisesRegex(ValueError, 'Undefined control sequence'):
            self.compile()
        self.assertIs(compiler._seed, seed)
        chapter.write_text(r'\section{First}\section{Intro}\label{intro}')
        with patch.object(compiler, '_shadow', wraps=compiler._shadow) as shadow:
            second = self.compile()
            shadow.assert_called_once()
        self.assertIn(b'newlabel{intro}{{2}', compiler._seed[Path('sections/intro.aux')])
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists())
        self.assertEqual(list(self.root.rglob('*.aux')), [])
        self.assertEqual(list(self.root.rglob('*.pdf')), [])

    def test_no_symlink_privileges_preserves_sources(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        existing = {self.main: self.main.read_bytes(), self.main.with_suffix('.pdf'): b'original PDF',
                    self.main.with_suffix('.aux'): b'original aux file'}
        for path, data in existing.items():
            path.write_bytes(data)
        self.compile()
        with patch.object(Path, 'symlink_to', side_effect=PermissionError('no symlinks')) as link:
            self.compile()
            self.assertTrue(link.called)
        self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, existing)

    def test_bad_aux_retries_without_cache(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        self.compile()
        compiler._seed[Path('paper.aux')] = b'\\badcommand\n'
        self.compile()
        self.assertNotIn(b'badcommand', compiler._seed[Path('paper.aux')])

    def test_parallel_requests_have_independent_results(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.compile(), range(2)))
        self.assertNotEqual(*results)
        results[0].unlink()
        self.assertTrue(results[1].is_file())


class CacheTests(unittest.TestCase):
    def test_parent_paths_exclude_cache(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            main, deps = out/'paper.tex', out/'deps'
            (out/'paper.aux').write_bytes(b'aux')
            for name in [b'../sibling.tex', b'..\\sibling.tex']:
                deps.write_bytes(name)
                self.assertEqual(compiler._snapshot(out, main, deps), {})


if __name__ == '__main__':
    unittest.main()
