"""Restart records belong only to the last exact, verified project generation."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from backend import checkpoint_store as disk, compiler, paths, preamble, synctex


@unittest.skipUnless(os.name == 'posix', 'native checkpoints require POSIX')
class RestartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.main = self.root/'papers/article/main.tex'
        self.main.parent.mkdir(parents=True)
        self.main.write_bytes(b'Paper')
        (self.main.parent/'fig.pdf').write_bytes(b'Figure')
        self.stamp = compiler._stamp(self.main.parent)
        self.pdf = self.root/'edition.pdf'
        self.pdf.write_bytes(b'%PDF-1.5\nexample\n%%EOF\n')
        self.seed = {Path('main.aux'): b'section', Path('chapters/a.aux'): b'child'}
        self.index = synctex.Index('old', self.root, b'\x1f\x8b\x08example', b'12345678')
        self.info = SimpleNamespace(comparable=True, strict=False, graph=True, sync=self.index,
                                    stamp=self.stamp, rules=frozenset(['main.tex']))
        for ctx in (patch.object(paths, 'state_dir', return_value=self.root/'state'),
                    patch.object(paths, 'projects_dir', return_value=self.root/'papers'),
                    patch.object(disk.tex_snapshot, 'supported', return_value=True),
                    patch.object(disk.tex_kernel, 'ENGINE', self.pdf),
                    patch.object(paths, 'engine_path', return_value=self.pdf),
                    patch.dict(os.environ, OPENCOCONUT_DISK_CHECKPOINT='1')):
            ctx.start()
            self.addCleanup(ctx.stop)

    def store(self):
        disk.save(self.main, self.info, self.seed, self.pdf)
        return disk._path(disk._folder(self.main), self.main)

    def test_restart_has_new_token_and_independent_pdf(self):
        file = self.store()
        self.assertFalse(file.is_relative_to(self.main.parent))
        self.assertEqual(file.stat().st_mode & 0o077, 0)
        pdf, seed, index, rules = disk.load(self.main, self.stamp)
        self.addCleanup(pdf.unlink)
        self.assertNotEqual(index.token, 'old')
        self.assertEqual(index[1:], self.index[1:])
        self.assertEqual(pdf.read_bytes(), self.pdf.read_bytes())
        self.assertEqual(seed, self.seed)
        self.assertEqual(rules, self.info.rules)
        self.assertEqual(self.stamp, compiler._stamp(self.main.parent))

    def test_change_asset_or_engine_invalidates_saved_state(self):
        self.store()
        (self.main.parent/'fig.pdf').write_bytes(b'Edited')
        self.assertIsNone(disk.load(self.main, compiler._stamp(self.main.parent)))
        self.pdf.write_bytes(b'changed')
        self.assertIsNone(disk.load(self.main, self.stamp))

    def test_corruption_symlinks_and_opt_out(self):
        file = self.store()
        original = file.read_bytes()
        for data in [b'', original[:-1], original+b'!', original[:-38]+b'!'+original[-37:]]:
            file.write_bytes(data)
            self.assertIsNone(disk.load(self.main, self.stamp))
        file.write_bytes(original)
        file.chmod(0o644)
        self.assertIsNone(disk.load(self.main, self.stamp))
        file.rename(self.root/'other')
        file.symlink_to(self.root/'other')
        self.assertIsNone(disk.load(self.main, self.stamp))
        with patch.dict(os.environ, OPENCOCONUT_DISK_CHECKPOINT='0'):
            self.assertIsNone(disk._folder(self.main))

    def test_never_accept_external_project_strict_or_source_as_seed(self):
        self.assertIsNone(disk._folder(self.root/'private.tex'))
        self.info.strict = True
        self.assertFalse(self.store().exists())
        self.info.strict = False
        for name in ['main.tex', '../other.aux', '/absolute.aux', 'dir/something.out']:
            with self.assertRaises(ValueError):
                disk._aux(self.main, name)
        self.seed[Path('../other.aux')] = b'bad'
        self.assertFalse(self.store().exists())

    def test_bound_local_history(self):
        folder = disk._folder(self.main)
        for i in range(7):
            (folder/(str(i)*64+'.ocp')).write_bytes(b'data')
        disk._trim(folder)
        self.assertLessEqual(len(list(folder.glob('*.ocp'))), 4)


class LeaseTests(unittest.TestCase):
    def test_only_same_day_clock_free_checkpoint_can_survive_long_pause(self):
        # UTC 12:00, keep well clear of local and UTC date changes.
        start = int(time.time() // 60)
        while time.localtime(start*60).tm_hour in (0, 23) or start % 1440 >= 1350:
            start += 60
        worker = SimpleNamespace(minute=start, clock_free=True, original=b'text', checkpoint=object())
        with patch.object(preamble.time, 'time', return_value=60*(start+8)):
            self.assertTrue(preamble._Pass.current_time(worker))
            worker.clock_free = False
            self.assertFalse(preamble._Pass.current_time(worker))
            worker.clock_free, worker.checkpoint = True, None
            self.assertFalse(preamble._Pass.current_time(worker))
        worker.checkpoint = object()
        with patch.object(preamble.time, 'time', return_value=60*(start+1440)):
            self.assertFalse(preamble._Pass.current_time(worker))

    def test_first_root_edit_is_not_a_chapter_edit(self):
        opening = SimpleNamespace(chapter_gate=True, shared=True, remainder=None)
        with patch.object(preamble, '_idle', opening):
            self.assertIsNone(preamble.saved_chapter(Path('/a/main.tex'), None, {'input': 1}))

    def test_old_timer_cannot_close_new_lease_and_pressure_retires_it(self):
        worker = Mock(ready_at=time.monotonic(), lease=object())
        worker.child.poll.return_value = None
        with patch.object(preamble, '_idle', worker), patch.object(
                preamble.hardware, 'reserve_capacity', return_value=1) as capacity:
            preamble._expire(worker, object())
            worker.watch.assert_not_called()
            preamble._expire(worker, worker.lease)
            worker.watch.assert_called_once()
            worker.close.assert_not_called()
            capacity.return_value = 0
            preamble._expire(worker, worker.lease)
            worker.close.assert_called_once()
            self.assertIsNone(preamble._idle)
