"""Incremental builds must validate both the parked input and the resulting PDF."""
import os
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from backend import compiler, jobs, preamble

PAPER = br"""\documentclass{article}
\begin{document}
\section{Start}\label{start}
See Section~\ref{start} and~\cite{test}.
""" + (b'% Padding for a multi-page project\n' * 520) + br"""
\input{chapter}
Formula $x^2$.
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""


class PrefixTests(unittest.TestCase):
    def test_line_is_only_a_hint(self):
        head = PAPER.split(br'\begin{document}')[0]
        for hint in (None, -1, 0, 'bad', [], 10**15):
            self.assertEqual(preamble._prefix(PAPER, hint), head)
        prefix = preamble._prefix(PAPER, PAPER[:PAPER.index(b'Formula')].count(b'\n'))
        self.assertTrue(PAPER.startswith(prefix))
        self.assertGreater(len(prefix), len(head))
        self.assertNotIn(br'\input{chapter}', prefix)
        self.assertNotIn(br'\end{document}', preamble._prefix(PAPER, 60000))
        self.assertIsNone(preamble._prefix(b'not a LaTeX source', 1))

    def test_non_seekable_and_dynamic_sources_are_excluded(self):
        for command in (br'\openin5=\x', br'\filesize{main.tex}', br'\mdfivesum file {\jobname}',
                        br'\verbatiminput{Main.TeX}', br'\inputminted{tex}{\x}'):
            self.assertTrue(preamble._sensitive(Path('main.tex'), command))

    def test_no_process_on_unsupported_platform_or_disabled(self):
        for env, count in [('0', 8), ('1', 1)]:
            with patch.dict(os.environ, OPENCOCONUT_PREAMBLE=env), \
                    patch.object(os, 'cpu_count', return_value=count):
                preamble.start(None, None, {}, self.fail)


@unittest.skipUnless(os.name == 'posix' and Path('/dev/fd').is_dir() and compiler._ENGINE.is_file(),
                     'Requires POSIX pipes and Tectonic')
class PreambleIntegrationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(PAPER)
        self.chapter = self.root / 'chapter.tex'
        self.chapter.write_text('Some text.')
        (self.root / 'refs.bib').write_text('@article{test,author={Test},title={Reference},journal={A},year={2025}}')
        stack.enter_context(patch.dict(os.environ, OPENCOCONUT_PREAMBLE='1'))
        stack.enter_context(patch.object(os, 'cpu_count', return_value=4))
        stack.enter_context(patch.object(compiler.time, 'time', return_value=120))
        stack.enter_context(patch.object(compiler, '_cache', compiler.BuildCache()))
        stack.callback(compiler._cache.clear)
        stack.callback(preamble.clear)
        self.build()
        self.assertIsNotNone(preamble._idle)

    def build(self, expected=False, **options):
        with jobs.register(self.main, 'editor') as job, patch.object(job, 'finish', wraps=job.finish) as finish:
            result = compiler.build(self.main, job=job, edit_line=526, **options)
            self.addCleanup(result.path.unlink, missing_ok=True)
            self.assertEqual(finish.called, expected)
            self.assertFalse(result.reused)
            self.assertTrue(compiler._complete(result.path))
            self.assertIn('main.tex', compiler.sync_map(self.main, result.sync))
            return result.path.read_bytes()

    def test_new_expression_and_labels_require_exact_convergence(self):
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        edited = self.build(True)
        self.assertEqual(self.main.read_bytes(), PAPER.replace(b'x^2', b'x^3'))
        self.assertNotIn(b'/dev/fd', edited)
        self.main.write_bytes(PAPER.replace(b'Formula', br'\section{Next}\label{next} Formula'))
        self.build(True)
        seed = compiler._cache.lookup(self.main).seed
        self.assertIn(b'newlabel{next}', seed[Path('main.aux')])
        self.build(force=True)
        self.assertEqual(seed, compiler._cache.lookup(self.main).seed)
        self.assertIsNone(preamble._idle)

    def test_changed_prefix_changed_input_and_expiry(self):
        old = preamble._idle
        self.main.write_bytes(PAPER.replace(b'Start', b'Intro'))
        self.build()
        self.assertIsNotNone(old.child.poll())
        self.assertFalse(old.cwd.exists())
        self.chapter.write_text('A different chapter.')
        self.build()
        expired = preamble._idle
        preamble._expire(expired)
        self.assertFalse(expired.cwd.exists())
        self.assertIsNotNone(expired.child.poll())
        self.assertIsNone(preamble._idle)
        self.main.write_bytes(PAPER)
        self.build()
        preamble._expire(expired)
        self.assertIsNotNone(preamble._idle)

    def test_new_lookup_runs_with_standard_package_resolution(self):
        self.main.write_bytes(PAPER.replace(b'Formula', br'\IfFileExists{example.tex}{}{} Formula'))
        self.build()

    def test_reading_file_size_in_chapter_disables_streaming(self):
        self.chapter.write_text(r'File size is \filesize{main.tex}.')
        self.build()
        self.assertIsNone(preamble._idle)
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        self.build()
        self.assertIsNone(preamble._idle)

    def test_pipe_timeout_falls_back_and_cancel_discards_outputs(self):
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^4'))
        old = preamble._idle
        with patch.object(jobs.Job, 'finish', side_effect=subprocess.TimeoutExpired('engine', 1)):
            self.build(True)
        self.assertIsNotNone(old.child.poll())
        self.assertFalse(old.cwd.exists())
        old = preamble._idle
        entry = compiler._cache.lookup(self.main)
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^5'))
        with jobs.register(self.main, 'editor') as job, \
                patch.object(job, 'finish', side_effect=jobs.Cancelled('cancelled')):
            with self.assertRaises(jobs.Cancelled):
                compiler.build(self.main, job=job)
        self.assertIs(compiler._cache.lookup(self.main), entry)
        self.assertIsNotNone(old.child.poll())
        self.assertFalse(old.cwd.exists())
