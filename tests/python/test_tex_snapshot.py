"""Resumable XeTeX must restore the same input state, never a stale suffix."""
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from backend import jobs, page_checkpoint, tex_kernel, tex_snapshot


class SnapshotTests(unittest.TestCase):
    def test_opt_out_and_normal_job_environment(self):
        with patch.dict(os.environ, OPENCOCONUT_SNAPSHOT='0'):
            self.assertFalse(tex_snapshot.supported())
        env = tex_kernel.configure(['engine'], Path('out'), {
            'OC_XETEX_NEXT_V1': 'stale.tex', 'OC_XETEX_SNAPSHOT_V1': '6',
            'OC_XETEX_FOCUS_V1': 'foo.tex'})
        self.assertEqual(set(env), {'OC_XETEX_TRACE_V1'})

    @patch.object(tex_snapshot, 'supported', return_value=True)
    def test_only_unique_literals(self, _):
        main = Path('/book/main.tex')
        def select(text):
            files = {Path('main.tex'): text, Path('chap.tex'): b'hello'}
            stamp = {str(main.parent / name): ('file', 0, len(data)) for name, data in files.items()}
            offsets = [m.start() for m in page_checkpoint._INPUT.finditer(text)]
            return tex_snapshot.candidate(main, text, stamp, files, offsets, None)
        line = b'\\input{chap}\n'
        self.assertEqual(select(line).first, 'chap.tex')
        self.assertIsNone(select(line * 2))
        self.assertIsNone(select(br'\input{\name}'))
        self.assertIsNone(select(br'\input{../chap}'))

    def test_failed_or_cancelled_restore_cannot_be_published(self):
        session = Mock()
        session.resume.side_effect = OSError('child exited')
        with jobs.register('file', 'test-checkpoint') as job:
            with self.assertRaises(OSError):
                job.restore(session, timeout=1)
            session.kill.assert_called_once()
            self.assertIsNone(job._process)
            job.cancel()
            with self.assertRaises(jobs.Cancelled):
                job.restore(session, timeout=1)
            session.resume.assert_called_once()

    def test_deadline_and_unexpected_response(self):
        if os.name != 'posix':
            self.skipTest('POSIX pipe handshake')
        session = tex_snapshot.Session('opening.tex', None)
        session.reader, write = os.pipe()
        self.addCleanup(session.close)
        self.addCleanup(os.close, write)
        session.expected = b'S'
        with self.assertRaises(jobs.Cancelled):
            session._wait(time.monotonic()+1, Mock(side_effect=jobs.Cancelled()))
        with self.assertRaises(subprocess.TimeoutExpired):
            session._wait(time.monotonic())
        os.write(write, b'N')
        with self.assertRaises(OSError):
            session._wait(time.monotonic()+1)

    @unittest.skipUnless(tex_snapshot.supported(), 'requires the optional native engine and cached packages')
    def test_native_rewind_replays_edited_chapters_from_same_process(self):
        with tempfile.TemporaryDirectory() as root:
            cwd = Path(root).resolve()
            out = cwd / 'out'
            out.mkdir()
            worker = SimpleNamespace(timeout=10, out=out, deps=cwd/'deps', use_later=False)
            args = ['engine', '--untrusted', '--synctex', '-k', '-r', '0',
                    '--makefile-rules', str(worker.deps), '-o', str(out), '--', 'main.tex']
            (cwd/'main.tex').write_bytes(br"""\documentclass{article}
\begin{document}
\input{opening.tex}
\input{later.tex}
\end{document}
""")
            def edit(filename, label):
                data = br'Content \label{' + label + br'}\newpage'
                (cwd/filename).write_bytes(data)
            edit('opening.tex', b'original')
            edit('later.tex', b'original')
            session = tex_snapshot.Session('opening.tex', 'later.tex')
            try:
                parent = session.launch(args, cwd, tex_kernel.configure(args, out, parked=True))
                # Rewind with no lead time, then alternate between checkpoints.
                expected = [b'original', b'original']
                for i, later in enumerate([False, True, True, False, True], 1):
                    worker.use_later = later
                    session.prepare(worker)
                    expected[later] = b'changed%d' % i
                    edit(session.later if later else session.first, expected[later])
                    session.resume(10)
                    self.assertEqual(session.runs, i)
                    self.assertIsNone(parent.poll())
                    self.assertIs(parent, session.proc)
                    aux = (out/'main.aux').read_bytes()
                    for label in expected:
                        self.assertIn(br'\newlabel{' + label + b'}', aux)
                    self.assertEqual(len(tex_kernel.trace(out)), 16)
                    self.assertTrue((out/'main.pdf').is_file())
                    session.prefetch()
                session.prepare(worker)
                (cwd/'later.tex').write_bytes(br'\undefinedcontrolsequence')
                with self.assertRaises(OSError):
                    session.resume(10)
                self.assertEqual(session.runs, 5)
            finally:
                session.close()


if __name__ == '__main__':
    unittest.main()
