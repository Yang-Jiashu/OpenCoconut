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
