"""Incremental builds must validate both the parked input and the resulting PDF."""
import os
import subprocess
import tempfile
import threading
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

    def test_long_chapter_prefix_stops_on_a_line_before_the_edit(self):
        long = PAPER.replace(b'Formula', b'% A long chapter\n' * 18000 + b'Formula')
        prefix = preamble._prefix(long, long.count(b'\n') - 4)
        self.assertGreater(len(prefix), 65536)
        self.assertLessEqual(len(prefix), preamble._MAX_PREFIX)
        self.assertTrue(long.startswith(prefix))
        self.assertTrue(prefix.endswith(b'\n'))

    def test_abstract_in_preamble_stays_editable(self):
        source = PAPER.replace(br'\begin{document}',
                               b'\\title{A}\n\\abstract{\nOriginal abstract.\n}\n\\begin{document}')
        prefix = preamble._prefix(source, 3)
        self.assertTrue(prefix.endswith(b'\\title{A}\n'))
        self.assertIn(br'\documentclass', prefix)
        self.assertTrue(source.replace(b'Original', b'Revised').startswith(prefix))
        self.assertFalse(source.replace(b'article', b'book').startswith(prefix))

    def test_non_seekable_and_dynamic_sources_are_excluded(self):
        for command in (br'\openin5=\x', br'\filesize{main.tex}', br'\mdfivesum file {\jobname}',
                        br'\verbatiminput{Main.TeX}', br'\inputminted{tex}{\x}'):
            self.assertTrue(preamble._sensitive(Path('main.tex'), command))

    def test_no_process_on_unsupported_platform_or_disabled(self):
        for env, count in [('0', 8), ('1', 1)]:
            with patch.dict(os.environ, OPENCOCONUT_PREAMBLE=env), \
                    patch.object(preamble.hardware, 'profile', return_value=dict(standby=count >= 4)):
                preamble.start(None, None, {}, self.fail)

    def test_compatibility_bibliography_read_is_narrowly_scoped(self):
        with tempfile.TemporaryDirectory() as temp:
            main = Path(temp).resolve() / 'main.tex'
            bbl = main.with_suffix('.bbl')
            bbl.write_bytes(br'\begin{thebibliography}{1}\end{thebibliography}')
            main.write_bytes(PAPER)
            stamp = compiler._stamp(main.parent)
            overlay, _ = compiler.tex_compat.prepare(main, stamp)
            source = overlay[Path(main.name)]
            seed = {Path('main.aux'): br'\relax'}
            self.assertTrue(compiler._can_probe(main, seed, overlay, stamp, stamp))
            self.assertFalse(preamble._main_sensitive(main, source, overlay))
            self.assertTrue(preamble._sensitive(main, source))  # No exemption in other files.
            for other in (source + br'\jobname', source + br'\input{\jobname.bbl}',
                          b'\n' + source, source.replace(br'\input{', br'\def\x{\input{')):
                self.assertTrue(preamble._main_sensitive(main, other, {Path(main.name): other}))
            pending = {**seed, Path('chapter.aux'): br'\bibdata{another}'}
            self.assertFalse(compiler._can_probe(main, pending, overlay, stamp, stamp))
            self.assertFalse(compiler._can_probe(main, seed, {}, stamp, stamp))
            bbl.write_bytes(bbl.read_bytes() + b'\n')
            self.assertFalse(compiler._can_probe(main, seed, overlay, stamp, compiler._stamp(main.parent)))
            main.write_bytes(source)
            self.assertFalse(preamble.supplied_bbl(main, overlay))
            self.assertTrue(preamble._main_sensitive(main, source, overlay))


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
        stack.enter_context(patch.object(preamble.hardware, 'profile', return_value=dict(
            standby=True, parallel=True, proof=True, prefixBytes=256 * 1024)))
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

    def test_park_paper_without_bibtex_and_recheck_after_adding_citation(self):
        body = PAPER.split(br'\bibliographystyle')[0].replace(br' and~\cite{test}', b'')
        plain = body + br'\end{document}'
        self.main.write_bytes(plain)
        self.build(force=True)
        self.main.write_bytes(plain.replace(b'x^2', b'x^3'))
        self.build()
        self.assertIsNotNone(preamble._idle)
        self.main.write_bytes(plain.replace(b'x^2', b'x^4'))
        self.build(True)
        self.main.write_bytes(plain.replace(b'Formula', br'\section{More}\label{new} Formula'))
        self.build(True)
        seed = compiler._cache.lookup(self.main).seed
        self.assertNotIn(Path('main.bbl'), seed)
        self.assertIn(b'newlabel{new}', seed[Path('main.aux')])
        self.build(force=True)
        self.assertEqual(seed, compiler._cache.lookup(self.main).seed)
        self.main.write_bytes(plain.replace(b'x^2', b'x^5'))
        self.build()
        self.main.write_bytes(PAPER)
        self.build()
        updated = compiler._cache.lookup(self.main).seed
        self.assertIn(b'Reference', updated[Path('main.bbl')])
        self.build(force=True)
        self.assertEqual(updated, compiler._cache.lookup(self.main).seed)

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

    def test_supplied_bibliography_reuses_parked_pass_and_rechecks_references(self):
        bbl = self.main.with_suffix('.bbl')
        original = compiler._cache.lookup(self.main).seed[Path(bbl.name)]
        bbl.write_bytes(original)
        (self.root / 'refs.bib').unlink()
        self.chapter.write_bytes(b'Some text.\n' + b'% Additional chapter bytes\n' * 11000)
        self.build()
        self.assertIsNotNone(preamble._idle)
        self.assertEqual(preamble._idle.timeout, 10)
        info = compiler._cache.lookup(self.main).metadata
        overlay, _ = compiler.tex_compat.prepare(self.main, info.stamp)
        self.assertFalse(preamble.covers(self.main, info, info.stamp, overlay, overlay[Path('main.tex')]))
        self.assertNotIn(Path(bbl.name), compiler._cache.lookup(self.main).seed)
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(jobs.Job, 'run', side_effect=AssertionError('unneeded full rebuild')):
            self.build(True)
        self.main.write_bytes(PAPER.replace(b'Formula', br'\section{New}\label{late} Formula'))
        self.build(True)
        seed = compiler._cache.lookup(self.main).seed
        self.assertIn(b'newlabel{late}', seed[Path('main.aux')])
        self.build(force=True)
        self.assertEqual(seed, compiler._cache.lookup(self.main).seed)
        self.assertEqual(bbl.read_bytes(), original)

    def test_changed_supplied_bibliography_cannot_use_parked_pass(self):
        bbl = self.main.with_suffix('.bbl')
        original = compiler._cache.lookup(self.main).seed[Path(bbl.name)]
        bbl.write_bytes(original)
        (self.root / 'refs.bib').unlink()
        self.build()
        self.assertIsNotNone(preamble._idle)
        bbl.write_bytes(original + b'\n')
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        self.build(False)
        (self.root / 'refs.bib').write_bytes(b'@article{test,author={T},title={New},year={2026}}')
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^4'))
        self.build(False)
        self.assertIn(b'New', compiler._cache.lookup(self.main).seed[Path(bbl.name)])
        self.assertEqual(bbl.read_bytes(), original + b'\n')

    def test_only_publish_overlapping_pass_after_exact_convergence(self):
        original = preamble.prepare
        prepared = []

        def capture(*args):
            worker = original(*args)
            prepared.append(worker)
            self.assertIsNone(preamble._idle)
            return worker

        with patch.object(preamble, 'prepare', capture), patch.object(preamble, '_RAPID_SECONDS', 120):
            self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
            self.build(True)
            self.assertEqual(prepared, [preamble._idle])
            self.assertIs(preamble._idle.info, compiler._cache.lookup(self.main).metadata)
            self.main.write_bytes(PAPER.replace(b'Formula', br'\section{More}\label{more} Formula'))
            self.build(True)
            # The speculative worker used the old label table and must be replaced.
            self.assertEqual(len(prepared), 3)
            self.assertIsNotNone(prepared[1].child.poll())
            self.assertFalse(prepared[1].cwd.exists())
            self.assertIs(prepared[2], preamble._idle)
            self.assertIn(b'newlabel{more}', (preamble._idle.cwd / 'main.aux').read_bytes())

    def test_preparation_does_not_compete_after_a_pause(self):
        preamble._idle.ready_at -= 5
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, 'start', wraps=preamble.start) as after:
            self.build(True)
            after.assert_called_once()

    def test_rapid_prepare_overlaps_body_submission_and_keeps_timeout(self):
        preparing = threading.Event()
        sending = threading.Event()
        original_prepare, original_finish = preamble.prepare, jobs.Job.finish

        def prepare(*args):
            preparing.set()
            self.assertTrue(sending.wait(5))
            return original_prepare(*args)

        def finish(job, child, body, *, timeout):
            self.assertEqual(timeout, 5)
            self.assertTrue(preparing.wait(5))
            sending.set()
            return original_finish(job, child, body, timeout=timeout)

        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, '_RAPID_SECONDS', 120), patch.object(preamble, 'prepare', prepare), \
                patch.object(jobs.Job, 'finish', finish):
            self.build(True)
        self.assertIsNotNone(preamble._idle)

    def test_parallel_disabled_keeps_preparation_after_the_build(self):
        profile = dict(preamble.hardware.profile(), parallel=False)
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, '_RAPID_SECONDS', 120), \
                patch.object(preamble.hardware, 'profile', return_value=profile), \
                patch.object(preamble, 'ThreadPoolExecutor', side_effect=AssertionError), \
                patch.object(preamble, 'start', wraps=preamble.start) as after:
            self.build(True)
            after.assert_called_once()

    def test_worker_thread_unavailable_still_finishes_the_current_pass(self):
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, '_RAPID_SECONDS', 120), \
                patch.object(preamble.ThreadPoolExecutor, 'submit', side_effect=RuntimeError) as submit, \
                patch.object(preamble, 'start', wraps=preamble.start) as after:
            self.build(True)
            submit.assert_called_once()
            after.assert_called_once()

    def test_background_cancellation_is_propagated_before_cache_update(self):
        current, previous = preamble._idle, compiler._cache.lookup(self.main)
        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, '_RAPID_SECONDS', 120), \
                patch.object(preamble, 'prepare', side_effect=jobs.Cancelled('superseded')), \
                jobs.register(self.main, 'editor') as job, self.assertRaises(jobs.Cancelled):
            compiler.build(self.main, job=job)
        self.assertIsNone(preamble._idle)
        self.assertIsNone(preamble._consuming)
        self.assertIs(compiler._cache.lookup(self.main), previous)
        self.assertIsNotNone(current.child.poll())
        self.assertFalse(current.cwd.exists())

    def test_save_while_waiting_for_candidate_reaps_it_and_keeps_previous_cache(self):
        original_prepare, original_finish = preamble.prepare, jobs.Job.finish
        current, previous = preamble._idle, compiler._cache.lookup(self.main)
        finished = threading.Event()
        created = []

        def finish(*args, **kwargs):
            result = original_finish(*args, **kwargs)
            finished.set()
            return result

        def prepare(*args):
            self.assertTrue(finished.wait(8))
            created.append(original_prepare(*args))
            jobs.invalidate(self.main)
            return created[-1]

        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, '_RAPID_SECONDS', 120), patch.object(preamble, 'prepare', prepare), \
                patch.object(jobs.Job, 'finish', finish), jobs.register(self.main, 'editor') as job, \
                self.assertRaises(jobs.Cancelled):
            compiler.build(self.main, job=job)
        self.assertEqual(len(created), 1)
        self.assertIsNone(preamble._idle)
        self.assertIsNone(preamble._consuming)
        self.assertIs(compiler._cache.lookup(self.main), previous)
        for worker in [current, *created]:
            self.assertIsNotNone(worker.child.poll())
            self.assertFalse(worker.cwd.exists())

    def test_cancel_reaps_both_workers_before_publication(self):
        current = preamble._idle
        created = []
        original = preamble.prepare

        def capture(*args):
            created.append(original(*args))
            return created[-1]

        self.main.write_bytes(PAPER.replace(b'x^2', b'x^3'))
        with patch.object(preamble, 'prepare', capture), patch.object(preamble, '_RAPID_SECONDS', 120), \
                patch.object(jobs.Job, 'finish', side_effect=jobs.Cancelled('later edit')), \
                jobs.register(self.main, 'editor') as job, self.assertRaises(jobs.Cancelled):
            compiler.build(self.main, job=job)
        self.assertEqual(len(created), 1)
        self.assertIsNone(preamble._idle)
        for worker in [current, *created]:
            self.assertIsNotNone(worker.child.poll())
            self.assertFalse(worker.cwd.exists())

    def test_short_pipe_writes_preserve_the_long_prefix_and_body(self):
        paper = PAPER.replace(b'Formula', b'% A long chapter\n' * 9000 +
                              br'\label{beforeedit}' + b'\n\nFormula')
        self.main.write_bytes(paper)
        with jobs.register(self.main, 'editor') as job:
            result = compiler.build(self.main, job=job, edit_line=paper[:paper.index(b'Formula')].count(b'\n'))
            result.path.unlink()
        worker = preamble._idle
        self.assertGreater(len(worker.prefix), 65536)
        self.main.write_bytes(paper.replace(b'Formula', br'\label{afteredit} Formula'))
        self.build(True)
        self.assertIsNone(worker.writer)
        seed = compiler._cache.lookup(self.main).seed
        for label in (b'beforeedit', b'afteredit'):
            self.assertEqual(seed[Path('main.aux')].count(b'newlabel{' + label + b'}'), 1)
        self.build(force=True)
        self.assertEqual(seed, compiler._cache.lookup(self.main).seed)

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
