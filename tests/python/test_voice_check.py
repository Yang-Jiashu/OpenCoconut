"""Local trial builds must never replace project files or compiler state."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from backend import compiler, jobs, voice_check, workspace


PAPER = r"""\documentclass{article}
\begin{document}
\input{parts/result}
\end{document}
"""


class VoiceCheckTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(PAPER.encode())
        self.target = self.root / 'parts/result.tex'
        self.target.parent.mkdir()
        self.target.write_bytes(b'Original.\r\n')
        self.data = dict(file='parts/result.tex', old='Original.\n', text='Changed.\n', client='editor')
        (self.root/'.opencoconut').mkdir()
        (self.root/'.opencoconut'/'private').write_bytes(b'not part of a trial')
        (self.root/'main.pdf').write_bytes(b'last good preview')

    def check(self, **changes):
        return voice_check.check(self.main, dict(self.data, **changes))

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Local Tectonic required')
    def test_real_tex_including_nested_input_and_no_publication(self):
        def snapshot():
            return {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}

        original = snapshot()
        with patch.object(compiler, '_cache', None), patch.object(compiler, '_export') as export:
            self.assertEqual(self.check(), {'ok':True})
            bad = self.check(text='Example.\n\\NotExistingCommand{confidential}\n')
            self.assertEqual(bad, dict(ok=False, sameFile=True,
                                       issue=dict(line=2, message='Undefined control sequence')))
            self.assertEqual(self.check(text='some_value\n')['issue']['message'], 'Missing $ inserted')
            mismatch = self.check(text=r'\begin{itemize}\item Example\end{enumerate}')
            self.assertEqual(mismatch, dict(ok=False, sameFile=True,
                                            issue=dict(line=1, message='环境闭合不匹配')))
            export.assert_not_called()
        self.assertEqual(snapshot(), original)

    def test_copies_are_private_and_check_does_not_cancel_the_main_build(self):
        def run(args, *, cwd, timeout, **kwargs):
            self.assertIn('--only-cached', args)
            self.assertIn('--untrusted', args)
            self.assertEqual(args[-2:], ['--', 'main.tex'])
            self.assertLessEqual(timeout, voice_check._SECONDS)
            self.assertFalse((cwd/'.opencoconut').exists())
            self.assertEqual((cwd/self.data['file']).read_bytes(), b'Changed.\n')
            self.assertFalse(os.path.samefile(cwd/'main.pdf', self.root/'main.pdf'))
            (cwd/'main.pdf').write_bytes(b'changed copy')
            (Path(args[args.index('-o')+1])/'main.pdf').write_bytes(b'%PDF-1.4\n%%EOF\n')
            return subprocess.CompletedProcess(args,0)

        with jobs.register(self.main,self.data['client']) as normal, patch.object(jobs.Job, 'run', side_effect=run) as trial:
            self.assertEqual(self.check(), dict(ok=True))
            normal.check()
        self.assertFalse(trial.call_args.kwargs['cwd'].exists())
        self.assertEqual((self.root/'main.pdf').read_bytes(),b'last good preview')

    def test_no_untrusted_echo_and_no_wrong_file_repair(self):
        for raw, line, same in [
                (b'error: .\\parts\\result:7: /private/notes',7,True),
                (b'error: main.tex:3: \\message{private}',3,False),
                (b'error: ../parts/result.tex:1: private',0,False),
                (b'error: /parts/result.tex:1: private',0,False),
                (b'error: /private/notes',0,False)]:
            with self.subTest(raw=raw):
                def run(args, *, stdout, **kwargs):
                    stdout.write(raw+b'\nl.10 unrelated text')
                    return subprocess.CompletedProcess(args,1)
                with patch.object(jobs.Job, 'run', side_effect=run):
                    self.assertEqual(self.check(), dict(ok=False, sameFile=same,
                                      issue=dict(line=line,message='TeX compilation failed')))

    def test_reject_unsafe_or_stale_requests_before_launch(self):
        requests = [dict(file=name) for name in ['../main.tex', '.opencoconut/private.tex',
                    str(self.target),'parts\\result.tex', 'main.pdf', 'missing.tex', 4]]
        requests.extend([dict(client='bad id'),dict(old='obsolete'),dict(old=[]),dict(text=None),
                         dict(text='a\0b'),dict(text='z'*(workspace.MAX_TEXT+1))])
        with patch.object(jobs.Job, 'run') as run:
            for data in requests:
                with self.assertRaises(ValueError):
                    self.check(**data)
            with patch.object(voice_check, '_MAX_BYTES',1), self.assertRaises(ValueError):
                self.check()
            with patch.object(voice_check, '_MAX_ITEMS',1), self.assertRaises(ValueError):
                self.check()
            run.assert_not_called()

    def test_hardlinked_sibling_blocks_trial(self):
        os.link(self.main, self.root/'alias.tex')
        with patch.object(jobs.Job, 'run') as run:
            with self.assertRaisesRegex(ValueError, '链接'):
                self.check()
            run.assert_not_called()

    def test_reject_symlinks(self):
        link = self.root/'alias.tex'
        try:
            link.symlink_to(self.target)
        except OSError:
            self.skipTest('Cannot create a symlink')
        with patch.object(jobs.Job,'run') as run:
            for name in ('alias.tex','parts/result.tex'):
                with self.assertRaises(ValueError):
                    self.check(file=name)
            run.assert_not_called()

    def test_edit_during_build_discards_results(self):
        for path in (self.main, self.target):
            def run(args, **kwargs):
                path.write_bytes(b'changed on disk')
                return subprocess.CompletedProcess(args,1)
            with patch.object(jobs.Job,'run',side_effect=run), self.assertRaises(ValueError):
                self.check()

    def test_saturation_and_timeout_do_not_claim_a_tex_error(self):
        with patch.object(jobs.Job,'run',side_effect=subprocess.TimeoutExpired('tectonic',1)) as run:
            with voice_check._SLOT, self.assertRaises(ValueError):
                self.check()
            run.assert_not_called()
            for _ in range(2):
                with self.assertRaisesRegex(ValueError,'超时'):
                    self.check()
                self.assertFalse(run.call_args.kwargs['cwd'].exists())
            self.assertEqual(run.call_count,2)

    def test_cancel_kills_only_the_matching_trial_child(self):
        token = dict(client='editor', trial='current-trial')
        running = threading.Event()
        wait, run = jobs._communicate, jobs.Job.run
        children = []

        def started(child, *args):
            children.append(child)
            running.set()
            return wait(child, *args)

        def slow(job, args, **kwargs):
            return run(job, [sys.executable, '-c', 'import time; time.sleep(5)'], **kwargs)

        with jobs.register(self.main, token['client']) as normal, ThreadPoolExecutor(1) as workers, \
                patch.object(jobs.Job, 'run', slow), patch.object(jobs, '_communicate', started):
            work = workers.submit(self.check, **token)
            self.assertTrue(running.wait(3))
            for wrong in (dict(token,client='other'),dict(token,trial='older')):
                self.assertEqual(voice_check.cancel(self.main,wrong),dict(cancelled=False))
            self.assertFalse(voice_check.cancel(self.target,token)['cancelled'])
            self.assertIsNone(children[0].poll())
            self.assertEqual(voice_check.cancel(self.main,token),dict(cancelled=True))
            self.assertFalse(voice_check.cancel(self.main,token)['cancelled'])
            with self.assertRaises(jobs.Cancelled):
                work.result(timeout=2)
            self.assertIsNotNone(children[0].poll())
            normal.check()
        self.assertFalse(voice_check.cancel(self.main,token)['cancelled'])
        self.assertFalse(voice_check._SLOT.locked())

    def test_missing_ids_and_failure_cleanup(self):
        valid = dict(client='editor', trial='next')
        for bad in ({}, dict(client='editor'), dict(trial='missing-user'),
                    dict(valid,trial='../bad'), dict(valid,trial=12), dict(valid,client='')):
            with self.assertRaises(ValueError):
                voice_check.cancel(self.main, bad)
        with patch.object(jobs.Job, 'run') as run:
            for bad in (dict(valid,trial=''), dict(valid,trial='a'*129), dict(valid,client=None)):
                with self.assertRaises(ValueError):
                    self.check(**bad)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    self.check(**valid, old='stale')
                self.assertFalse(voice_check.cancel(self.main, valid)['cancelled'])
            run.assert_not_called()
