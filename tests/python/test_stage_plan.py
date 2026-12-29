"""Use disposable projects to check layout equivalence and content isolation."""
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import compiler, stage_plan


def tree(root):
    def describe(path):
        if path.is_symlink():
            return ('link', os.readlink(path))
        return ('dir',) if path.is_dir() else ('file', path.read_bytes())

    return {p.relative_to(root): describe(p) for p in root.rglob('*')}


class StagePlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name).resolve()
        self.root = self.work / 'Paper'
        (self.root / 'chapters' / '方法').mkdir(parents=True)
        (self.root / 'figures').mkdir()
        (self.root / 'figures' / 'plot.pdf').write_bytes(b'old figure')
        (self.root / 'main.tex').write_bytes(b'original')
        (self.root / 'main.bbl').write_bytes(b'supplied bibliography')
        (self.root / 'chapters' / '方法' / 'chapter.tex').write_bytes(b'chapter')
        (self.root / '.opencoconut').mkdir()
        self.seed = {Path('main.bbl'): b'old bibliography', Path('main.aux'): b'aux',
                     Path('chapters/方法/chapter.aux'): b'chapter aux',
                     Path('removed/chapter.aux'): b'removed chapter'}
        self.overlay = {Path('main.tex'): b'temporary TeX', Path('generated.pdf'): b'figure bytes'}
        stage_plan._plan.cache_clear()
        self.addCleanup(stage_plan._plan.cache_clear)

    def check_links(self):
        try:
            (self.work / 'link-check').symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('Host does not support creating directory symlinks')

    def compare(self, name):
        stamp = compiler._stamp(self.root)
        expected = compiler._shadow(self.root, self.work / ('reference-' + name), self.seed, self.overlay)
        actual = self.work / name
        self.assertTrue(stage_plan.materialize(self.root, actual, self.seed, self.overlay, stamp))
        self.assertEqual(tree(actual), tree(expected))
        return actual

    def test_same_shape_replays_paths_but_reads_new_bytes(self):
        self.check_links()
        first = self.compare('first')
        self.assertEqual((first / 'main.bbl').read_bytes(), b'supplied bibliography')
        self.assertTrue((first / 'figures').is_symlink())
        self.assertFalse((first / 'removed').exists())
        self.assertFalse((first / '.opencoconut').exists())
        self.seed[Path('main.aux')] = b'revised labels'
        self.overlay[Path('main.tex')] = b'revised source'
        self.overlay[Path('generated.pdf')] = b'revised PDF'
        (self.root / 'figures' / 'plot.pdf').write_bytes(b'new figure')
        (self.root / 'chapters' / '方法' / 'chapter.tex').write_bytes(b'new chapter')
        second = self.compare('second')
        self.assertEqual(stage_plan._plan.cache_info().hits, 1)
        self.assertEqual((second / 'main.aux').read_bytes(), b'revised labels')
        self.assertEqual((second / 'figures' / 'plot.pdf').read_bytes(), b'new figure')
        self.assertEqual((second / 'chapters/方法/chapter.tex').read_bytes(), b'new chapter')
        self.assertEqual((first / 'main.tex').read_bytes(), b'temporary TeX')
        self.assertEqual((self.root / 'main.tex').read_bytes(), b'original')

    def test_changed_shape_and_distinct_overlay_slots(self):
        self.check_links()
        self.compare('original')
        self.overlay[Path('main.bbl')] = b'adapted author bibliography'
        self.assertEqual((self.compare('adapted') / 'main.bbl').read_bytes(), b'adapted author bibliography')
        self.assertEqual((self.root / 'main.bbl').read_bytes(), b'supplied bibliography')
        self.overlay.clear()
        (self.root / 'main.bbl').unlink()
        self.assertEqual((self.compare('deleted') / 'main.bbl').read_bytes(), b'old bibliography')
        (self.root / 'removed').mkdir()
        self.assertTrue((self.compare('added') / 'removed/chapter.aux').is_file())
        (self.root / 'removed').rmdir()
        (self.root / 'removed').write_bytes(b'now a file')
        self.assertTrue((self.compare('different-kind') / 'removed').is_file())
        self.assertEqual(stage_plan._plan.cache_info().misses, 5)
        self.assertEqual(stage_plan._plan.cache_info().currsize, 4)

    def test_declined_shapes_and_link_failure_leave_no_partial_tree(self):
        stamp = compiler._stamp(self.root)
        dest = self.work / 'inputs'
        for invalid in [None, {}, {str(self.work / 'other'): ('dir',)}]:
            self.assertFalse(stage_plan.materialize(self.root, dest, self.seed, None, invalid))
            self.assertFalse(dest.exists())
        for unsafe in [Path('../leak'), self.work / 'leak', Path('chapters')]:
            self.assertFalse(stage_plan.materialize(self.root, dest, self.seed, {unsafe: b'bad'}, stamp))
            self.assertFalse(dest.exists())
        self.assertFalse((self.work / 'leak').exists())
        with patch.object(Path, 'symlink_to', side_effect=PermissionError('no symlinks')):
            self.assertFalse(stage_plan.materialize(self.root, dest, self.seed, self.overlay, stamp))
            self.assertFalse(dest.exists())
            compiler._shadow(self.root, dest, self.seed, self.overlay)
        self.assertFalse(stage_plan.materialize(self.root, dest, self.seed, self.overlay, stamp))
        self.assertEqual((dest / 'main.tex').read_bytes(), b'temporary TeX')
        self.assertEqual((self.root / 'main.tex').read_bytes(), b'original')

    def test_bound_plan_and_concurrent_independent_overlays(self):
        stamp = compiler._stamp(self.root)
        with patch.object(stage_plan, '_MAX_LINKS', 1):
            self.assertFalse(stage_plan.materialize(self.root, self.work / 'too-many', {}, None, stamp))
        self.assertFalse((self.work / 'too-many').exists())
        self.check_links()

        def run(i):
            dest = self.work / str(i)
            content = str(i).encode('ascii')
            self.assertTrue(stage_plan.materialize(self.root, dest, self.seed,
                                                   {Path('main.tex'): content}, stamp))
            return (dest / 'main.tex').read_bytes()

        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(run, range(8))), [str(i).encode() for i in range(8)])
        self.assertEqual((self.root / 'main.tex').read_bytes(), b'original')
