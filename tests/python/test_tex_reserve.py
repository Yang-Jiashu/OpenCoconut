"""A reserve is optional and scoped to an exact project revision."""
from concurrent.futures import Future
import hashlib
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from backend import tex_reserve as reserve


class ReserveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.main = Path(folder.name).resolve() / 'main.tex'
        self.part = self.main.with_name('body.tex')
        self.prefix = b'\\documentclass{article}\n\\begin{document}\n'
        self.source = self.prefix + b'\\input{body}\n\\end{document}\n'
        self.main.write_bytes(self.source)
        self.part.write_bytes(b'Text.\n' * 3000)
        self.stamp = {str(p): ('file', 1, p.stat().st_size) for p in (self.main, self.part)}
        self.info = SimpleNamespace(
            stamp=self.stamp, rules={'body.tex', 'main.tex'},
            chapters={Path(p.name): p.read_bytes() for p in (self.main, self.part)},
            graph=SimpleNamespace(sources={str(self.part): hashlib.sha256(self.part.read_bytes()).digest()}))

    def test_snapshot_is_bounded_and_refuses_unstable_reads(self):
        with patch.object(reserve.tex_kernel, 'enabled', return_value=True), \
                patch.object(reserve.hardware, 'profile', return_value={'standby': True}), \
                patch.dict(reserve.os.environ, OPENCOCONUT_PREAMBLE='1'):
            self.assertEqual(reserve.snapshot(self.main, self.stamp), self.info.chapters)
            self.part.write_bytes(b'New')
            self.assertIsNone(reserve.snapshot(self.main, self.stamp))
            self.stamp[str(self.part)] = ('file', 2, reserve._LIMIT)
            with patch('builtins.open', side_effect=AssertionError('read despite size limit')):
                self.assertIsNone(reserve.snapshot(self.main, self.stamp))

    def test_only_one_changed_chapter_with_verified_base_is_eligible(self):
        updated = {**self.stamp, str(self.part): ('file', 2, 4)}
        self.assertEqual(reserve.changed(self.main, self.info, updated), Path('body.tex'))
        self.assertIsNone(reserve.changed(self.main, self.info, {**updated, str(self.main): ('file', 2, 1)}))
        self.assertIsNone(reserve.changed(self.main, self.info, {**updated, 'extra': ('file', 2, 1)}))
        self.info.graph.sources[str(self.part)] = b'wrong'
        self.assertIsNone(reserve.changed(self.main, self.info, updated))
        self.info.chapters = None
        self.assertIsNone(reserve.changed(self.main, self.info, updated))

    def test_select_uses_known_inputs_and_refuses_a_gate_past_the_edit(self):
        worker = SimpleNamespace(shared=True, current_time=lambda: True, main=self.main, info=self.info,
                                 focus=None, child=Mock(), extra={}, overrides={},
                                 prefix=self.prefix, root_source=self.source)
        worker.child.poll.return_value = None
        self.assertFalse(reserve.select(worker, Path('other.tex')))
        self.assertTrue(reserve.select(worker, Path('body.tex')))
        self.assertEqual(worker.original, self.part.read_bytes())
        self.assertTrue(reserve.select(worker, Path('main.tex')))
        worker.prefix += b'\\input{body}\n'
        self.assertFalse(reserve.select(worker, Path('body.tex')))
        self.assertEqual(worker.focus, Path('main.tex'))

    def test_late_refill_is_disposed_without_blocking_current_pdf(self):
        task, spare = Future(), Mock()
        task.set_running_or_notify_cancel()
        worker = SimpleNamespace(pending=task, spares=[])
        reserve.finish_refill(worker, adopt=True)
        self.assertIsNone(worker.pending)
        task.set_result(spare)
        spare.close.assert_called_once_with()
        self.assertFalse(worker.spares)

    def test_launch_never_waits_or_reuses_a_discarded_pass(self):
        task, spare = Future(), Mock()
        task.set_running_or_notify_cancel()
        with patch.object(reserve._refill_pool, 'submit', return_value=task):
            launch = reserve.Launch(self.main, self.stamp, self.info.chapters, {}, {}, None)
            self.assertIsNone(launch.take())
            launch.close()
            task.set_result(spare)
            spare.close.assert_called_once_with()
            self.assertIsNone(launch.take())
        done, valid = Future(), Mock()
        done.set_result(valid)
        with patch.object(reserve._refill_pool, 'submit', return_value=done):
            launch = reserve.Launch(self.main, self.stamp, self.info.chapters, {}, {}, None)
            self.assertIs(launch.take(), valid)
            launch.close()
            valid.close.assert_not_called()

    def test_advance_carries_only_verified_passes_and_adopts_late_refill(self):
        stamp = {**self.stamp, str(self.part): ('file', 2, 4)}
        focus = Path(self.part.name)
        updated = SimpleNamespace(stamp=stamp, graph=self.info.graph,
                                  chapters={**self.info.chapters, focus: b'New.'})
        task = Future()
        task.set_running_or_notify_cancel()
        ready = SimpleNamespace(forward=False, staged_stamp=stamp, shared=True, remainder=None)
        stale = SimpleNamespace(forward=True, staged_stamp=self.stamp)
        old = SimpleNamespace(main=self.main, focus=focus, info=self.info, pending=task,
                              spares=[stale, ready], remainder=b'text', overlay={})
        with patch.object(reserve, 'bind', return_value=True), \
                patch.object(reserve.preamble, 'publish') as publish, \
                patch.object(reserve.preamble, 'retire') as retire:
            self.assertTrue(reserve.advance(old, updated, {}))
            publish.assert_called_once_with(ready, updated)
            retire.assert_called_once_with(stale)
        self.assertIsNone(old.pending)
        self.assertIs(ready.pending, task)
        late = SimpleNamespace(spares=())
        task.set_result(late)
        self.assertIs(reserve.closest(ready), ready)
        self.assertEqual(ready.spares, [late])
        self.assertIsNone(ready.pending)

    def test_partial_advance_updates_private_copy_and_retains_unsent_bytes(self):
        private = self.main.parent / 'private'
        private.mkdir()
        slot = private / self.part.name
        slot.write_bytes(b'old')
        child = Mock()
        child.poll.return_value = None
        spare = SimpleNamespace(main=self.main, cwd=private, forward=False, writer=None, child=child,
                                prefix=b'ab', ahead=b'abcdef', tail=b'')
        worker = SimpleNamespace(spares=[spare, SimpleNamespace(forward=False)], focus=Path(self.part.name))
        original = self.part.read_bytes()
        with patch.object(reserve.os, 'write', return_value=2) as write:
            reserve._push_ahead(worker, self.stamp, {}, b'changed')
            write.assert_called_once_with(child.stdin.fileno(), b'cdef')
        self.assertTrue(spare.forward)
        self.assertEqual(spare.tail, b'ef')
        self.assertEqual(slot.read_bytes(), b'changed')
        self.assertEqual(self.part.read_bytes(), original)

    def test_pressure_sheds_spares_without_submitting_another_pass(self):
        pressure = dict(platform='darwin', memoryMiB=16384, parallel=True, cores=10)
        self.info.chapters[Path('large.tex')] = b'x' * (256 * 1024)
        first = SimpleNamespace(forward=False)
        farther = SimpleNamespace(forward=True)
        worker = SimpleNamespace(shared=True, info=self.info, remainder=b'current',
                                 spares=[first, farther], pending=None)
        with patch.object(reserve.hardware, 'profile', return_value=pressure), \
                patch.object(reserve.hardware, '_sysctl', return_value=4), \
                patch.object(reserve._refill_pool, 'submit') as submit, \
                patch.object(reserve.preamble, 'retire') as retire:
            reserve.refill(worker, self.stamp, {}, {}, None, b'new')
            self.assertEqual([c.args[0] for c in retire.call_args_list], [farther, first])
            submit.assert_not_called()
            self.assertFalse(worker.spares)
            self.assertIsNone(worker.pending)
