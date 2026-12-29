"""HTTP cancellation tests use disposable Python children and synthetic files."""
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import jobs
from backend import server

SLEEP = [sys.executable, '-c', 'import time; time.sleep(30)']


class JobTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root/'main.tex'
        self.other = self.root/'other.tex'
        self.main.write_text('first')
        self.other.write_text('other')
        (self.root/'chapter.tex').write_text('before')
        state = patch.dict(server.projects, {'a': self.main, 'b': self.other})
        state.start()
        self.addCleanup(state.stop)

    def watch_timers(self):
        timers = []
        timer = threading.Timer

        def track(*args, **kwargs):
            timers.append(timer(*args, **kwargs))
            return timers[-1]

        tracker = patch.object(threading, 'Timer', track)
        tracker.start()
        self.addCleanup(tracker.stop)
        return timers

    def test_replace_only_requests_from_same_client(self):
        with jobs.register(self.main, 'page-a') as first, jobs.register(self.main, 'page-b') as second:
            with jobs.register(self.other, 'page-a') as latest:
                with self.assertRaises(jobs.Cancelled), patch('backend.jobs.subprocess.Popen') as spawn:
                    first.run(SLEEP)
                spawn.assert_not_called()
                latest.check()
                second.check()
            jobs.invalidate(self.other)
            latest.check()  # Already completed.
        with jobs.register(self.main) as legacy, jobs.register(self.main):
            legacy.check()

    def test_save_stops_running_and_queued_jobs_only_for_same_main(self):
        started = threading.Event()
        timers = self.watch_timers()
        children = []
        communicate = subprocess.Popen.communicate

        def observe(child, **kwargs):
            children.append(child)
            started.set()
            return communicate(child, **kwargs)

        def build(main, *, job, **kwargs):
            with tempfile.TemporaryFile() as log:
                return job.run(SLEEP, cwd=main.parent, stdout=log,
                               stderr=subprocess.STDOUT, timeout=8)

        with jobs.register(self.other, 'other') as other, jobs.register(self.main, 'queued') as queued:
            with patch.object(server.compiler, 'build', build), patch.object(
                    subprocess.Popen, 'communicate', observe), ThreadPoolExecutor(1) as pool:
                result = pool.submit(server.action, dict(op='build', id='a', client='running'))
                self.assertTrue(started.wait(4))
                self.assertTrue(server.action(dict(op='save', id='a', file='chapter.tex',
                                                   old='before', text='after')))
                with self.assertRaises(jobs.Cancelled):
                    result.result(timeout=4)
                self.assertIsNotNone(children[0].returncode)
                self.assertFalse(any(t.is_alive() for t in timers))
                with self.assertRaises(jobs.Cancelled):
                    queued.check()
                other.check()

    def test_invalid_request_conflict_no_change_and_failed_save(self):
        save = dict(op='save', id='a', file='main.tex', old='first', text='second')
        with jobs.register(self.main, 'page') as active:
            for bad in [dict(op='build', id='b', client=['page']),
                        dict(op='build', id='b', client='page', force='no'),
                        dict(save, old='stale'), dict(save, file='../main.tex')]:
                with self.assertRaises(ValueError):
                    server.action(bad)
            with patch('backend.server.os.replace', side_effect=OSError('disk full')), self.assertRaises(OSError):
                server.action(save)
            server.action(dict(save, text='first'))
            active.check()

    def test_cancel_during_process_start(self):
        spawn = subprocess.Popen
        timers = self.watch_timers()
        children = []

        def late_start(args, **kwargs):
            jobs.invalidate(self.main)
            children.append(spawn(args, **kwargs))
            return children[0]

        with jobs.register(self.main) as job, patch('backend.jobs.subprocess.Popen', late_start):
            with self.assertRaises(jobs.Cancelled):
                job.run(SLEEP, timeout=8)
        self.assertIsNotNone(children[0].returncode)
        self.assertEqual(timers, [])

    def test_file_log_uses_blocking_posix_wait_only_with_a_deadline(self):
        timers = self.watch_timers()
        communicate = subprocess.Popen.communicate
        deadlines = []

        def observe(child, timeout=None):
            deadlines.append(timeout)
            return communicate(child, timeout=timeout)

        with jobs.register(self.main) as job, tempfile.TemporaryFile() as log, patch.object(
                subprocess.Popen, 'communicate', observe):
            for timeout in (None, 8):
                result = job.run([sys.executable, '-c', 'print("ok")'], stdout=log,
                                 stderr=subprocess.STDOUT, timeout=timeout)
                self.assertEqual(result.returncode, 0)
                self.assertIsNone(result.stdout)
                self.assertFalse(any(t.is_alive() for t in timers))
            log.seek(0)
            self.assertEqual(log.read().splitlines(), [b'ok', b'ok'])
        self.assertEqual(deadlines, [None, None if os.name == 'posix' else 8])
        self.assertEqual(len(timers), int(os.name == 'posix'))

    def test_return_codes_and_timeouts(self):
        timers = self.watch_timers()
        with jobs.register(self.main) as job:
            run = job.run([sys.executable, '-c', 'import sys; print("bad"); sys.exit(2)'],
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=8)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout.strip(), b'bad')
            self.assertEqual(timers, [])
            with self.assertRaises(subprocess.TimeoutExpired) as ctx:
                job.run(SLEEP, timeout=.01)
            self.assertEqual(ctx.exception.cmd, SLEEP)
            if os.name == 'posix':
                self.assertEqual(ctx.exception.timeout, .01)
            self.assertFalse(any(t.is_alive() for t in timers))
            job.check()

    @unittest.skipUnless(os.name == 'posix', 'Parked compiler uses a POSIX pipe')
    def test_parked_job_sends_entire_body_without_timed_wait(self):
        timers = self.watch_timers()
        body = bytes(range(256)) * 8192
        copy = [sys.executable, '-c', 'import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())']
        with jobs.register(self.main) as job, tempfile.TemporaryFile() as output, \
                subprocess.Popen(copy, stdin=subprocess.PIPE, stdout=output) as child:
            fd = child.stdin.fileno()
            os.set_blocking(fd, False)
            self.assertEqual(os.write(fd, b'prefix'), 6)
            with patch.object(child, 'communicate', wraps=child.communicate) as send:
                self.assertEqual(job.finish(child, body, timeout=8), 0)
                send.assert_called_once_with(input=body)
            output.seek(0)
            self.assertEqual(output.read(), b'prefix' + body)
            self.assertTrue(child.stdin.closed)
        self.assertEqual(len(timers), 1)
        self.assertFalse(timers[0].is_alive())

    @unittest.skipUnless(os.name == 'posix', 'Parked compiler uses a POSIX pipe')
    def test_parked_job_deadline_interrupts_full_pipe(self):
        timers = self.watch_timers()
        with jobs.register(self.main) as job, subprocess.Popen(SLEEP, stdin=subprocess.PIPE) as child:
            os.set_blocking(child.stdin.fileno(), False)
            with self.assertRaises(subprocess.TimeoutExpired) as ctx:
                job.finish(child, b'x' * (2 << 20), timeout=.05)
            self.assertEqual(ctx.exception.timeout, .05)
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdin.closed)
            self.assertFalse(any(t.is_alive() for t in timers))
            job.check()

    @unittest.skipUnless(os.name == 'posix', 'Parked compiler uses a POSIX pipe')
    def test_parked_job_cancel_while_sending_body(self):
        timers = self.watch_timers()
        started = threading.Event()
        with jobs.register(self.main) as job, subprocess.Popen(SLEEP, stdin=subprocess.PIPE) as child:
            os.set_blocking(child.stdin.fileno(), False)
            communicate = child.communicate

            def observe(**kwargs):
                started.set()
                return communicate(**kwargs)

            with patch.object(child, 'communicate', observe), ThreadPoolExecutor(1) as pool:
                result = pool.submit(job.finish, child, b'x' * (2 << 20), timeout=8)
                self.assertTrue(started.wait(4))
                jobs.invalidate(self.main)
                with self.assertRaises(jobs.Cancelled):
                    result.result(timeout=4)
            self.assertIsNotNone(child.returncode)
            self.assertTrue(child.stdin.closed)
            self.assertFalse(any(t.is_alive() for t in timers))

    def test_save_racing_pdf_export(self):
        output = self.root/'temporary.pdf'
        captured = []

        def build(main, *, job, **kwargs):
            captured.append(job)
            output.write_bytes(b'old')
            jobs.invalidate(main)
            return server.compiler.Build(output, None)

        with patch.object(server.compiler, 'build', build), self.assertRaises(jobs.Cancelled):
            server.action(dict(op='build', id='a', client='page'))
        self.assertNotIn(captured[0], jobs._active)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
