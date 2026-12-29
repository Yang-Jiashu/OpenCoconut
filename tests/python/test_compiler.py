"""Run with python3 -m unittest tests.python.test_compiler after installing Tectonic."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import compiler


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
        seed = compiler._cache.lookup(self.main).seed
        self.assertIn(b'newlabel{intro}{{1}', seed[Path('sections/intro.aux')])
        chapter.write_text(r'\invalidcommand')
        with self.assertRaisesRegex(ValueError, 'Undefined control sequence'):
            self.compile()
        self.assertIs(compiler._cache.lookup(self.main).seed, seed)
        chapter.write_text(r'\section{First}\section{Intro}\label{intro}')
        with patch.object(compiler, '_shadow', wraps=compiler._shadow) as shadow:
            second = self.compile()
            shadow.assert_called_once()
        self.assertIn(b'newlabel{intro}{{2}', compiler._cache.lookup(self.main).seed[Path('sections/intro.aux')])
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
        # Trigger a real incremental run, bypassing unchanged-PDF reuse.
        extra = self.root / 'section'
        extra.mkdir()
        (extra / 'note.tex').write_text('new')
        with patch.object(Path, 'symlink_to', side_effect=PermissionError('no symlinks')) as link:
            self.compile()
            self.assertTrue(link.called)
        self.assertEqual({p: p.read_bytes() for p in self.root.iterdir() if p.is_file()}, existing)
        self.assertEqual((extra / 'note.tex').read_text(), 'new')

    def test_bad_aux_retries_without_cache(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        self.compile()
        compiler._cache.lookup(self.main).seed[Path('paper.aux')] = b'\\badcommand\n'
        self.main.write_text(self.main.read_text().replace('Hello', 'Edited'))
        self.compile()
        self.assertNotIn(b'badcommand', compiler._cache.lookup(self.main).seed[Path('paper.aux')])

    def test_no_op_reuses_pdf_and_force_ignores_both_caches(self):
        self.main.write_text(r'\documentclass{article}\begin{document}A\end{document}')
        with patch.object(compiler.time, 'time', return_value=61) as clock:
            first = compiler.build(self.main)
            self.addCleanup(first.path.unlink, missing_ok=True)
            self.assertTrue(first.etag)
            self.assertTrue(first.sync)
            with patch.object(compiler.subprocess, 'run', wraps=compiler.subprocess.run) as run:
                same = compiler.build(self.main, displayed=first.etag)
                self.assertEqual(same, compiler.Build(None, first.etag, reused=True, sync=first.sync))
                copy = self.compile()
                self.assertNotEqual(first.path, copy)
                self.assertEqual(first.path.read_bytes(), copy.read_bytes())
                run.assert_not_called()
                fresh = compiler.build(self.main, force=True, displayed=first.etag)
                self.addCleanup(fresh.path.unlink, missing_ok=True)
                self.assertIn('--hide', run.call_args.args[0])
                self.assertIn('--synctex', run.call_args.args[0])
                self.assertNotEqual(first.sync, fresh.sync)
                self.assertEqual(compiler.sync_map(self.main, first.sync), {})
                clock.return_value += 60
                resumed = compiler.build(self.main, resume=True)
                self.addCleanup(resumed.path.unlink, missing_ok=True)
                self.assertTrue(resumed.refresh and resumed.reused)
                self.assertEqual(resumed.sync, fresh.sync)
                self.assertEqual(resumed.path.read_bytes(), fresh.path.read_bytes())
                self.assertEqual(run.call_count, 1)
                self.compile()
                self.assertEqual(run.call_count, 2)

    def test_bibliography_and_labels_converge_before_publish(self):
        refs = self.root / 'refs.bib'
        refs.write_text('@article{key,author={Test},title={Original},journal={ABC},year={2024}}')
        section = self.root / 'section.tex'
        section.write_text(r'\section{Intro}\label{sec}Hello')
        self.main.write_text(r'''\documentclass{article}
\begin{document}
\input{section}
See Section~\ref{sec} and \cite{key}.
\bibliographystyle{plain}\bibliography{refs}
\end{document}''')
        self.compile()
        self.assertTrue(compiler._cache.lookup(self.main).metadata.comparable)
        with patch.object(compiler.subprocess, 'run', wraps=compiler.subprocess.run) as run:
            section.write_text(r'\section{Intro}\label{sec}Edited')
            self.compile()
            run.assert_called_once()
            self.assertIn('-r', run.call_args.args[0])
            run.reset_mock()
            refs.write_text(refs.read_text().replace('Original', 'Revised'))
            self.compile()
            self.assertIn(b'Revised', compiler._cache.lookup(self.main).seed[Path('paper.bbl')])
            self.assertNotIn('-r', run.call_args.args[0])
            run.reset_mock()
            section.write_text(r'\section{First}\section{Intro}\label{sec}Edited')
            self.compile()
            self.assertIn(b'newlabel{sec}{{2}', compiler._cache.lookup(self.main).seed[Path('paper.aux')])
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                self.assertIn('-r', call.args[0])  # Probe + verified fixed point.
        incremental = compiler._cache.lookup(self.main).seed.copy()
        fresh = compiler.compile_pdf(self.main, force=True)
        self.addCleanup(fresh.unlink, missing_ok=True)
        self.assertEqual(incremental, compiler._cache.lookup(self.main).seed)

    def test_supplied_bbl_requires_exact_input_and_stable_bibtex_output(self):
        bib = self.root / 'refs.bib'
        bib.write_text('@article{k,author={Test},title={Original},journal={J},year={2025}}')
        self.main.write_text(r"""\documentclass{article}
\begin{document}
A citation \cite{k} and $x^2$.
\bibliographystyle{plain}\bibliography{refs}
\end{document}""")
        self.compile()
        bbl = self.main.with_suffix('.bbl')
        generated = compiler._cache.lookup(self.main).seed[Path('paper.bbl')]
        bbl.write_bytes(generated)
        self.main.write_text(self.main.read_text().replace('x^2', 'x^3'))
        with patch.object(compiler.subprocess, 'run', wraps=compiler.subprocess.run) as run:
            self.compile()
            run.assert_called_once()
            self.assertIn('-r', run.call_args.args[0])
            run.reset_mock()
            bib.write_text(bib.read_text().replace('Original', 'Revised'))
            self.compile()
            run.assert_called_once()  # No wasted trial pass on a changed .bib.
            self.assertNotIn('-r', run.call_args.args[0])
            updated = compiler._cache.lookup(self.main).seed[Path('paper.bbl')]
            self.assertIn(b'Revised', updated)
            self.assertEqual(bbl.read_bytes(), generated)
            run.reset_mock()
            # Same length, different contents. Never shadow the supplied file.
            edited = updated.replace(b'Revised', b'Changed')
            bbl.write_bytes(edited)
            self.compile()
            self.assertNotIn('-r', run.call_args.args[0])
            self.assertEqual(bbl.read_bytes(), edited)

    def test_concurrent_save_cannot_poison_cached_pdf(self):
        self.main.write_text(r'\documentclass{article}\begin{document}A\end{document}')
        self.compile()
        previous = compiler._cache.lookup(self.main)
        self.main.write_text(self.main.read_text().replace('A', 'B'))
        original = compiler._compile

        def save_while_compiling(*args, **kwargs):
            built = original(*args, **kwargs)
            self.main.write_text(self.main.read_text().replace('B', 'Changed'))
            return built

        with patch.object(compiler, '_compile', side_effect=save_while_compiling):
            with self.assertRaisesRegex(ValueError, '编译期间'):
                self.compile()
        self.assertIs(compiler._cache.lookup(self.main), previous)
        self.compile()
        self.assertIsNot(compiler._cache.lookup(self.main), previous)

    def test_large_outputs_skip_pdf_cache(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        with patch.object(compiler, '_cache', compiler.BuildCache(max_pdf_bytes=1024)):
            self.compile()
            self.assertIsNone(compiler._cache.lookup(self.main).export())
            self.assertIsNone(compiler._cache.lookup(self.main).etag)

    def test_parallel_requests_have_independent_results(self):
        self.main.write_text(r'\documentclass{article}\begin{document}Hello\end{document}')
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.compile(), range(2)))
        self.assertNotEqual(*results)
        results[0].unlink()
        self.assertTrue(results[1].is_file())


class CacheTests(unittest.TestCase):
    def test_nested_asset_add_edit_rename_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'fig').mkdir()
            original = compiler._stamp(root)
            path = root / 'fig' / 'data.pdf'
            path.write_bytes(b'first')
            added = compiler._stamp(root)
            path.write_bytes(b'second')
            edited = compiler._stamp(root)
            renamed = path.rename(path.with_name('other.pdf'))
            self.assertNotEqual(original, added)
            self.assertNotEqual(added, edited)
            self.assertNotEqual(edited, compiler._stamp(root))
            renamed.unlink()
            self.assertNotEqual(edited, compiler._stamp(root))

    def test_windows_stamp_uses_open_file_data_not_cached_directory_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            folder = root / 'sections'
            folder.mkdir()
            path = folder / 'part.tex'
            path.write_bytes(b'first')
            st = path.stat()
            with patch.object(compiler.os, 'name', 'nt'):
                original = compiler._stamp(root)
                self.assertIsNotNone(original)
                os.utime(folder, (1580000000, 1580000000))
                self.assertEqual(original, compiler._stamp(root))
                path.write_bytes(b'other')
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
                self.assertNotEqual(original, compiler._stamp(root))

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
