"""The stopped prefix itself must never be returned as a full build or trial."""
import gzip
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from backend import compiler, jobs, page_checkpoint as cp, page_pdf, preamble, synctex, tex_kernel, voice_check


def fixture(n=14, change=0, extra=False):
    inputs = b'Input:1:/root/book.tex\n'
    header = b'SyncTeX Version:1\n' + inputs + synctex._HEADER
    pages = []
    for i in range(1, n + 1):
        record = b'g1,%d:%d,100\n' % (i, 140 if i == change else 100)
        if i == 4 and extra:
            record += b'g1,3:99,100\n'
        pages.append(b'{%d\n'%i + record + b'!50\n}%d\n'%i)
    raw = header + b''.join(pages) + b'Postamble:\n'
    return synctex.Index('base', Path('/root'), gzip.compress(raw))


class CheckpointTests(unittest.TestCase):
    def test_narrow_edits_keep_line_numbers(self):
        self.assertEqual(cp._changes(b'Scale $3.8 \\times 10^{25}$', b'Scale $3.6 \\times 10^{25}$'), [0])
        self.assertEqual(cp._changes(b'Text here.\nNext.', b'Different words.\nMore.'), [0, 1])
        for old, new in [(b'one', b'one\ntwo'), (b'x', br'\input{secret}'),
                         (br'\section{Title}', br'\section{Draft}'),
                         (br'\label{a}', br'\label{b}'), (b'A', b'% A'),
                         (b'x', b'$x$'), (br'\def\x{1}', br'\def\x{2}'),
                         (b'A\nB\nC', b'X\nB\nY'), (b'X', b'X')]:
            with self.subTest(old=old, new=new):
                self.assertIsNone(cp._changes(old, new))
        self.assertIsNone(cp.trial_source(b'Effective', b'Original', b'Updated'))
        self.assertEqual(cp.trial_source(b'Adjusted\nText', b'Raw\nText', b'Raw\nNew'), b'Adjusted\nNew')

    def test_sync_witness_must_match_and_later_sources_survive(self):
        base = fixture()
        raw = cp._unpack(base)
        plan = cp.Plan(3, 14, raw, b'')
        result = cp._merge_map(base, fixture(4, 3), plan)
        self.assertEqual(cp._unpack(result), cp._unpack(fixture(14, 3)))
        self.assertNotEqual(result.token, base.token)
        for bad in (fixture(3, 3), fixture(4, 4), fixture(4, 1), fixture(5, 3)):
            self.assertIsNone(cp._merge_map(base, bad, plan))
        wrong = fixture(4, 3)._replace(cwd=Path('/other'))
        self.assertIsNone(cp._merge_map(base, wrong, plan))

    def test_ambiguous_and_missing_anchors_never_stop_engine(self):
        worker = SimpleNamespace(original=b'A\nB\nC', focus=Path('book.tex'), remainder=None,
                                 prefix=b'A\n', info=SimpleNamespace(sync=fixture()))
        self.assertEqual(cp.plan(worker, b'A\nB\nX').page, 3)
        worker.info.sync = fixture(extra=True)
        self.assertIsNone(cp.plan(worker, b'A\nB\nX'))
        worker.focus = Path('unrelated.tex')
        self.assertIsNone(cp.plan(worker, b'A\nB\nX'))
        worker.info.sync = fixture(5)
        self.assertIsNone(cp.plan(worker, b'A\nB\nX'))

    def test_aux_drift_rejects_before_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            main = root/'book.tex'
            (root/'book.aux').write_bytes(b'unexpected write')
            job = SimpleNamespace(check=self.fail)
            with patch('backend.build_graph.inputs', return_value={'book.tex'}), \
                    patch.object(page_pdf, 'merge', side_effect=AssertionError):
                result = cp.complete(main, SimpleNamespace(rules={'book.tex'}), None,
                                     {Path('book.aux'): b'expected write'}, (root, root, root), None, job)
                self.assertIsNone(result)


@unittest.skipUnless(compiler._ENGINE.is_file() and os.name == 'posix' and Path('/dev/fd').is_dir()
                     and page_pdf.available(), 'Local Tectonic, POSIX and optional PDF engine required')
class EngineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.main = Path(directory.name).resolve()/'book.tex'
        self.part = self.main.with_name('first.tex')
        self.part.write_bytes(b'First paragraph here.\n\n')
        self.main.write_bytes(b'\\documentclass{article}\n\\begin{document}\n\\input{first}\n' +
                              b''.join(b'\\newpage\nPage %d here.\n\n'%n for n in range(2, 16)) +
                              b'\\end{document}\n' + b'% padding\n'*1800)
        for key in ('_cache', '_checked'):
            cache = compiler.BuildCache()
            p = patch.object(compiler, key, cache)
            p.start()
            self.addCleanup(p.stop)
            self.addCleanup(cache.clear)
        for p in (patch.object(compiler.time, 'time', return_value=600),
                  patch.object(compiler.hardware, 'profile', return_value=dict(
                      standby=True, parallel=False, proof=True, prefixBytes=262144)),
                  patch.dict(os.environ, OPENCOCONUT_PAGE_ENGINE='1', OPENCOCONUT_PREAMBLE='1')):
            p.start()
            self.addCleanup(p.stop)
        preamble.clear()
        self.addCleanup(preamble.clear)

    def build(self, **kwargs):
        with jobs.register(self.main, 'local') as job:
            result = compiler.build(self.main, job=job, **kwargs)
        self.addCleanup(result.path.unlink, missing_ok=True)
        return result

    def focus(self, result):
        with jobs.register(self.main) as job:
            self.assertTrue(compiler.prepare_edit(self.main, 'first.tex', result.sync, job))

    @unittest.skipUnless(tex_kernel.enabled(), 'Optional native engine required')
    def test_save_can_arrive_before_file_focus(self):
        base = self.build()
        preamble.clear()
        self.part.write_text('Immediate change here.\n\n')
        with patch.object(jobs.Job, 'run', side_effect=AssertionError('unexpected full run')):
            updated = self.build()
        self.assertEqual(updated.incremental, 1)
        self.assertNotEqual(base.etag, updated.etag)
        with page_pdf._pdf.open(updated.path) as pdf:
            self.assertEqual(len(pdf.pages), 15)

    def test_real_trial_promotion_manual_and_fallback(self):
        base = self.build()
        self.focus(base)
        old = self.part.read_text()
        text = 'Changed paragraph here.\n\n'
        with patch.object(jobs.Job, 'run', side_effect=AssertionError('unexpected full run')):
            checked = voice_check.check(self.main, dict(client='local', trial='test', file='first.tex',
                                                        old=old, text=text))
            self.assertEqual(checked, dict(ok=True, incremental=1))
            self.assertEqual(self.part.read_text(), old)
            self.assertEqual(compiler._cache.lookup(self.main).etag, base.etag)
            self.part.write_text(text)
            accepted = self.build()
            self.assertEqual(accepted.replay, 'trial')
            self.focus(accepted)
            self.part.write_text('Another paragraph here.\n\n')
            result = self.build()
            self.assertEqual(result.incremental, 1)
            self.assertFalse(result.reused)
            self.assertIn('first.tex', compiler.sync_map(self.main, result.sync))
        self.focus(result)
        self.part.write_text('Last paragraph here.\n\n')
        with patch.object(page_pdf, 'merge', return_value=False) as merge:
            normal = self.build()
            merge.assert_called_once()
        self.assertFalse(normal.incremental)
        for doc in [base, accepted, result, normal]:
            with page_pdf._pdf.open(doc.path) as pdf:
                self.assertEqual(len(pdf.pages), 15)
        self.assertEqual(len({r.etag for r in [base, accepted, result, normal]}), 4)

    def test_minute_tick_during_active_edit_and_structural_changes(self):
        with patch.object(compiler.time, 'time', return_value=659):
            self.focus(self.build())
        # Crossing a minute must not expire a live, clock-independent
        # worker or authorize reuse of a completed PDF.
        with patch.object(compiler.time, 'time', return_value=661):
            self.part.write_text('Rewritten paragraph here.\n\n')
            result = self.build()
            self.assertEqual(result.incremental, 1)
            self.focus(result)
            self.part.write_text('\\section{Heading}\n\\label{sec:added}\nAnother paragraph.\n\n')
            changed = self.build()
            self.assertEqual(changed.incremental, 0)
            self.assertIn(b'newlabel{sec:added}', compiler._cache.lookup(self.main).seed[Path('book.aux')])
