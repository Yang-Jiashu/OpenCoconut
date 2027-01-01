"""Only a complete, verified local-input match can replay a previous PDF."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import build_graph, compiler, jobs


class GraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'paper with space'
        self.root.mkdir()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(b'Hello')

    def test_only_local_unambiguous_dependencies(self):
        out = self.root / 'out'
        rules = self.root / 'rules'
        first = f'{out}/main.aux {out}/main.pdf : main.tex'
        rules.write_bytes((first + ' \\\n  ' + str(out / 'a b' / 'test.tex') + '\n').encode())
        self.assertEqual(build_graph.inputs(self.main, out, rules), {'main.tex', 'a b/test.tex'})
        for value in ('missing', first + ' \\\n  /outside.tex', first + ' \\\n  ' + str(out / '..' / 'out.tex'),
                      first.replace('.aux', '.tex'), first + '\nother : bad', first + ' \\\n  '):
            rules.write_bytes(value.encode())
            self.assertIsNone(build_graph.inputs(self.main, out, rules), value)
        rules.write_bytes(b'x' * (build_graph._MAX_RULES + 1))
        self.assertIsNone(build_graph.inputs(self.main, out, rules))

    def test_ambiguous_path_and_sensitive_inputs(self):
        other = self.root / 'unused.tex'
        other.write_bytes(b'Foo')
        old = compiler._stamp(self.root)
        def matches(rules):
            graph = build_graph.capture(self.main, rules, old)
            return graph.matches(old, compiler._stamp(self.root), {})
        other.write_bytes(b'Bar')
        self.assertTrue(matches({'main.tex'}))
        # An unresolved name (including case aliases) requires all source digests.
        graph = build_graph.capture(self.main, {'main.tex', 'unknown.tex'}, compiler._stamp(self.root))
        other.write_bytes(b'Longer')
        self.assertFalse(graph.matches(old, compiler._stamp(self.root), {}))
        other.unlink()
        other.mkdir()
        self.assertFalse(matches({'main.tex'}))
        style = self.root / 'stamp.sty'
        style.write_bytes(br'\newcommand{\stamp}{\filemoddate{data.tex}}')
        self.assertIsNone(build_graph.capture(self.main, {'main.tex', 'stamp.sty'}, compiler._stamp(self.root)))
        style = self.root / 'metadata.txt'
        style.write_bytes(br'\pdf@filemoddate{test.tex}')
        self.assertIsNone(build_graph.capture(self.main, {'main.tex', 'metadata.txt'}, compiler._stamp(self.root)))
        with patch.object(build_graph, '_MAX_TEXT', 2):
            self.assertIsNone(build_graph.capture(self.main, {'main.tex'}, compiler._stamp(self.root)))

    def test_hide_only_missing_backreference_sidecars(self):
        for seed in ({}, {Path('main.aux'): b'data'}):
            self.assertIn('main.brf', list(compiler._hidden(self.main, seed)))
        self.assertNotIn('main.brf', list(compiler._hidden(self.main, {Path('main.brf'): b'refs'})))
        out = self.root / 'out'
        deps = self.root / 'deps'
        deps.write_bytes((f'{out}/main.aux : main.tex' + ' \\\n  ' + str(out / '.opencoconut/rev.tex')).encode())
        self.assertFalse(compiler._local_dependencies(out, deps))

    def test_template_undo_matches_only_original_bytes_including_hidden_inputs(self):
        for suffix in ('.cls', '.sty', '.ltx'):
            source = self.root / ('local' + suffix)
            for overlay in (None, 'main.bbl', 'plot.png'):
                with self.subTest(suffix=suffix, overlay=overlay):
                    rules = {'main.tex'}
                    if overlay:
                        (self.root / overlay).write_bytes(b'overlay input')
                    else:
                        rules.add(source.name)
                    source.write_bytes(b'Alpha')
                    before = compiler._stamp(self.root)
                    graph = build_graph.capture(self.main, rules, before)
                    self.assertIn(str(source), graph.sources)
                    self.assertNotIn(str(source), graph.unused)
                    replacement = self.root / 'save.tmp'
                    replacement.write_bytes(b'Bravo')
                    replacement.replace(source)
                    self.assertFalse(graph.matches(before, compiler._stamp(self.root), {}))
                    replacement.write_bytes(b'Alpha')
                    replacement.replace(source)
                    self.assertTrue(graph.matches(before, compiler._stamp(self.root), {}))
                    source.write_bytes(br'\filemoddate{file.tex}')
                    self.assertIsNone(build_graph.capture(self.main, rules, compiler._stamp(self.root)))
                    source.unlink()
                    if overlay:
                        (self.root / overlay).unlink()

    def test_flat_folder_limit_before_mirroring(self):
        files = [self.main] * 2200
        with patch.object(Path, 'iterdir', return_value=iter(files)), patch.object(Path, 'symlink_to') as link:
            with self.assertRaisesRegex(OSError, 'Too many links'):
                compiler._shadow(self.root, self.root.parent / 'shadow', {})
            link.assert_not_called()


@unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic first')
class ReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / 'main.tex'
        self.main.write_bytes(br'\documentclass{article}\begin{document}\input{part/body}\end{document}')
        self.body = self.root / 'part' / 'body.tex'
        self.body.parent.mkdir()
        self.body.write_bytes(b'Alpha')
        self.other = self.root / 'unused.tex'
        self.other.write_bytes(b'Not read')
        for change in (patch.object(compiler, '_cache', compiler.BuildCache()),
                       patch.object(compiler.time, 'time', return_value=500)):
            self.clock = change.start()
            self.addCleanup(change.stop)

    def build(self, **kw):
        result = compiler.build(self.main, **kw)
        if result.path:
            self.addCleanup(result.path.unlink, missing_ok=True)
        return result

    def test_real_undo_redo_rebinds_pdf_and_synctex_without_engine(self):
        first = self.build()
        self.body.write_bytes(b'Bravo')
        second = self.build()
        self.assertNotEqual(first.etag, second.etag)
        self.assertFalse(second.reused)
        with patch.object(compiler, '_compile', side_effect=AssertionError('unexpected typesetting')):
            self.body.write_bytes(b'Alpha')
            with jobs.register(self.main) as job:
                self.assertIsNone(compiler.proof(self.main, 1, job=job))
            undo = self.build(displayed=second.etag)
            self.assertEqual(undo.replay, 'revision')
            self.assertEqual(undo.path.read_bytes(), first.path.read_bytes())
            self.assertEqual(undo.sync, first.sync)
            self.assertTrue(compiler.sync_map(self.main, first.sync))
            self.assertFalse(compiler.sync_map(self.main, second.sync))
            self.body.write_bytes(b'Bravo')
            redo = self.build()
            self.assertEqual(redo.path.read_bytes(), second.path.read_bytes())
            self.assertEqual(redo.sync, second.sync)
            self.other.write_bytes(b'Still not read by TeX')
            same = self.build(displayed=second.etag)
            self.assertEqual(same.replay, 'inputs')
            self.assertIsNone(same.path)
            self.assertTrue(compiler.sync_map(self.main, second.sync))

    def test_topology_assets_and_bypass_invalidate(self):
        self.build()
        asset = self.root / 'data.bib'
        asset.write_bytes(b'A')
        self.assertFalse(self.build().reused)
        asset.write_bytes(b'B')
        self.assertFalse(self.build().reused)
        self.body.write_bytes(b'Bravo')
        self.build()
        self.body.write_bytes(b'Alpha')
        self.clock.return_value += 60
        self.assertFalse(self.build().reused)
        self.assertFalse(compiler._cache.variants(self.main))
        self.body.write_bytes(b'Bravo')
        self.build()
        self.body.write_bytes(b'Alpha')
        self.assertFalse(self.build(force=True).reused)
        self.assertFalse(compiler._cache.variants(self.main))
        self.assertFalse(self.build(strict=True).reused)
        self.other.write_bytes(b'Strict mode')
        self.assertFalse(self.build(strict=True).reused)

    def test_local_class_undo_restores_complete_pdf_and_sync_without_engine(self):
        self.main.write_bytes(br'\documentclass{local}\begin{document}\heading\end{document}')
        style = self.root / 'local.cls'
        original = br'\LoadClass{article}\newcommand{\heading}{Alpha}'
        style.write_bytes(original)
        initial = self.build()
        style.write_bytes(original.replace(b'Alpha', b'Bravo'))
        edited = self.build()
        self.assertFalse(edited.reused)
        self.assertNotEqual(edited.etag, initial.etag)
        style.write_bytes(original)
        with patch.object(compiler, '_compile', side_effect=AssertionError('unexpected typesetting')):
            undo = self.build(displayed=edited.etag)
        self.assertEqual(undo.replay, 'revision')
        self.assertEqual(undo.path.read_bytes(), initial.path.read_bytes())
        self.assertEqual(undo.sync, initial.sync)
        self.assertTrue(compiler.sync_map(self.main, undo.sync))
        self.assertFalse(compiler.sync_map(self.main, edited.sync))

    def test_race_or_cancellation_does_not_activate_old_document(self):
        self.build()
        self.body.write_bytes(b'Bravo')
        second = self.build()
        self.body.write_bytes(b'Alpha')
        stamp = compiler._stamp(self.root)
        with patch.object(compiler, '_stamp', side_effect=[stamp, {}]):
            with self.assertRaisesRegex(ValueError, '发生变化'):
                self.build()
        with jobs.register(self.main) as job:
            with patch.object(job, 'check', side_effect=[None, jobs.Cancelled('cancelled')]):
                with self.assertRaises(jobs.Cancelled):
                    self.build(job=job)
        self.assertEqual(compiler._cache.lookup(self.main).etag, second.etag)

    def test_lru_is_shared_across_versions(self):
        with patch.object(compiler, '_cache', compiler.BuildCache(max_projects=2)):
            for data in (b'Alpha', b'Bravo', b'Gamma', b'Alpha'):
                self.body.write_bytes(data)
                self.assertFalse(self.build().reused)
            self.assertEqual(len(compiler._cache.variants(self.main)), 1)
            self.body.write_bytes(b'Gamma')
            self.assertEqual(self.build().replay, 'revision')
