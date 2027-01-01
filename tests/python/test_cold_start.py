"""A cold publishing worker must not use incomplete or premature references."""
from contextlib import ExitStack
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from backend import cold_start, compiler, jobs, tex_compat

SOURCE = br"""\documentclass{article}
\usepackage{hyperref}
\begin{document}
\section{A}\label{sec:one}
See Section~\ref{sec:one} and \cite{ref}.
\bibliography{refs}
\end{document}
"""


class ColdStartTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.main = self.root / 'paper.tex'
        self.main.write_bytes(SOURCE)
        self.main.with_suffix('.bbl').write_bytes(
            br'\begin{thebibliography}{1}\bibitem{ref} A. Author.\end{thebibliography}')
        self.stamp = compiler._stamp(self.root)
        self.rendered, _ = tex_compat.prepare(self.main, self.stamp)
        self.job = self.stack.enter_context(jobs.register(self.main, 'cold-start-test'))
        self.stack.enter_context(patch.dict(os.environ, OPENCOCONUT_PREAMBLE='1'))
        self.capacity = self.stack.enter_context(
            patch.object(cold_start.hardware, 'reserve_capacity', return_value=1))

    def start(self):
        return cold_start.begin(self.main, self.stamp, self.rendered, self.job, self.stack)

    def test_png_preparation_does_not_mutate_pending_draft(self):
        (self.root / 'figure.png').write_bytes(b'private')
        stamp = compiler._stamp(self.root)
        entered = threading.Event()
        release = threading.Event()
        source = self.rendered.copy()

        def seed(overlay):
            entered.set()
            self.assertTrue(release.wait(5))
            return overlay

        with ExitStack() as stack:
            work = cold_start.start_references(self.main, stamp, source, stack, seed)
            try:
                self.assertTrue(entered.wait(5))
                source[Path('image.pdf')] = b'wrapper'
                source[Path('paper.tex')] = b'different final source'
            finally:
                release.set()
        self.assertTrue(work.done())
        self.assertEqual(work.result(), self.rendered)

    def test_serial_draft_without_images_or_spare_capacity(self):
        def start():
            return cold_start.start_references(self.main, compiler._stamp(self.root),
                                              self.rendered, self.stack, self.fail)

        self.assertIsNone(start())
        (self.root / 'figure.png').write_bytes(b'private')
        with patch.dict(os.environ, OPENCOCONUT_PREAMBLE='0'):
            self.assertIsNone(start())
        with patch.object(cold_start, 'ThreadPoolExecutor', side_effect=RuntimeError):
            self.assertIsNone(start())
        self.capacity.return_value = 0
        self.assertIsNone(start())

    def test_declines_under_pressure_or_on_existing_sidecars(self):
        self.capacity.return_value = 0
        self.assertIsNone(self.start())
        self.capacity.return_value = 1
        self.main.with_suffix('.aux').write_bytes(b'private')
        self.stamp = compiler._stamp(self.root)
        self.assertIsNone(self.start())
        self.assertEqual(self.main.with_suffix('.aux').read_bytes(), b'private')

    @unittest.skipUnless(os.name == 'posix' and Path('/dev/fd').is_dir() and compiler._ENGINE.is_file(),
                         'Requires POSIX pipes and Tectonic')
    def test_publishing_worker_consumes_exact_references(self):
        # Warm the offline package bundle before starting the worker.
        base = Path(self.stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        pdf, seed, comparable, _, _ = compiler._compile(
            self.main, {}, False, time.monotonic() + 30, base, self.rendered, self.job, stamp=self.stamp)
        self.assertTrue(comparable and compiler._complete(pdf))
        worker = self.start()
        if not worker:
            self.skipTest('No standby or read detection on this filesystem')
        self.assertEqual(worker.prefix, SOURCE.split(br'\begin{document}')[0])
        self.assertIsNone(cold_start.finish(worker, {}, self.job))
        bad = {Path('../paper.aux'): b'outside', **seed}
        self.assertIsNone(cold_start.finish(worker, bad, self.job))
        self.assertFalse((worker.cwd.parent / 'paper.aux').exists())
        _, out, deps = cold_start.finish(worker, seed, self.job)
        self.assertEqual(compiler._snapshot(out, self.main, deps), seed)
        self.assertTrue(compiler._complete(out / 'paper.pdf'))
        self.assertTrue((out / 'paper.synctex.gz').is_file())
        self.assertEqual(self.main.read_bytes(), SOURCE)
        self.assertFalse(self.main.with_suffix('.aux').exists())

    @unittest.skipUnless(os.name == 'posix' and Path('/dev/fd').is_dir() and compiler._ENGINE.is_file(),
                         'Requires POSIX pipes and Tectonic')
    def test_early_read_discards_worker_and_cancel_propagates(self):
        worker = self.start()
        if not worker:
            self.skipTest('No standby or read detection on this filesystem')
        (worker.cwd / 'paper.aux').read_bytes()
        with patch.object(self.job, 'finish', side_effect=AssertionError):
            self.assertIsNone(cold_start.finish(worker, worker.slots, self.job))
        self.job.cancel()
        with self.assertRaises(jobs.Cancelled):
            cold_start.finish(worker, worker.slots, self.job)

    @unittest.skipUnless(os.name == 'posix' and Path('/dev/fd').is_dir() and compiler._ENGINE.is_file(),
                         'Requires POSIX pipes and Tectonic')
    def test_delayed_read_of_previously_open_file_discards_result(self):
        worker = self.start()
        if not worker:
            self.skipTest('No standby or read detection on this filesystem')
        with (worker.cwd / 'paper.aux').open('rb') as old:
            def finish(*args, **kwargs):
                self.assertEqual((worker.cwd / 'paper.aux').read_bytes(), b'actual')
                self.assertNotEqual(old.read(), b'actual')
                return 0

            seed = {Path('paper.aux'): b'actual', Path('paper.out'): b'bookmarks'}
            with patch.object(self.job, 'finish', side_effect=finish) as completed:
                self.assertIsNone(cold_start.finish(worker, seed, self.job))
                completed.assert_called_once()
