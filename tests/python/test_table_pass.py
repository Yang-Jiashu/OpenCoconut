"""Verify draft and final grid acceleration and conservative opt-outs."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from backend import compiler, table_pass


GRID = (br'\begin{NiceTabular}{lccccc}' + b'\n' +
        br'\CodeBefore\Body' + b'\n' +
        (br'\textbf{Metric} & $2^2$ & 0.1 & 3 & 4 & 5 \\' + b'\n') * 16 +
        br'\end{NiceTabular}' + b'\n')
MAIN = br"""\documentclass{article}
\usepackage{nicematrix}
\begin{document}
\section{Results}\label{sec:r}
\input{tables}
See \ref{sec:r}.
\end{document}
"""


class TablePassTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / 'paper.tex'
        self.main.write_bytes(MAIN)
        self.tables = self.root / 'tables.tex'
        self.tables.write_bytes(GRID * 4)

    def prepare(self, overlay):
        return table_pass.prepare(self.main, compiler._stamp(self.root), overlay)

    def test_updates_only_shadow_and_preserves_lines_and_existing_adaptations(self):
        rel = Path('paper.tex')
        before = MAIN.replace(b'Results', b'Adapted')
        overlay = {rel: before, Path('image.pdf'): b'placeholder'}
        self.assertTrue(self.prepare(overlay))
        self.assertIn(b'Adapted', overlay[rel])
        self.assertEqual(overlay[rel].count(b'\n'), MAIN.count(b'\n'))
        self.assertEqual(overlay[Path('image.pdf')], b'placeholder')
        self.assertEqual(self.main.read_bytes(), MAIN)
        self.assertEqual(self.tables.read_bytes(), GRID * 4)
        self.assertFalse(self.prepare(overlay))

    def test_output_retains_pgf_positioning_and_can_be_disabled(self):
        stamp = compiler._stamp(self.root)
        overlay = {}
        with patch.dict(table_pass.os.environ, OPENCOCONUT_GRID='0'):
            self.assertFalse(table_pass.prepare(self.main, stamp, overlay, render=True))
            self.assertFalse(overlay)
        with patch.dict(table_pass.os.environ, OPENCOCONUT_GRID='1'):
            self.assertTrue(table_pass.prepare(self.main, stamp, overlay, render=True))
        source = overlay[Path('paper.tex')]
        self.assertIn(br'\pgfpicture', source)
        self.assertIn(br'\pgfqboxsynced', source)
        self.assertIn(br'ver@pgfsys-xetex.def', source)
        self.assertNotIn(table_pass._PASS, source)
        self.assertEqual(source.count(b'\n'), MAIN.count(b'\n'))

    def test_small_or_custom_grids_and_referenced_nodes_stay_native(self):
        for fragment in (b'', br'\CodeAfter', br'\Block{2-2}', br'\tikz', br'\pgfset{foo}',
                         br'\begin{NiceMatrix}', br'\begin{NiceTabular}{ll}[name=x]\end{NiceTabular}',
                         br'\begin{NiceTabular}{ll}\node\end{NiceTabular}',
                         br'\begin{NiceTabular}[name=y]{lr}\end{NiceTabular}',
                         br'\begin{NiceTabular}{ll}\CodeBefore\draw;\Body\end{NiceTabular}',
                         br'\begin{NiceTabular}{ll}', br'\end{NiceTabular}'):
            with self.subTest(fragment=fragment):
                overlay = {Path('tables.tex'): GRID * 4 + fragment if fragment else GRID}
                before = overlay.copy()
                self.assertFalse(self.prepare(overlay))
                self.assertFalse(table_pass.prepare(self.main, compiler._stamp(self.root), overlay, render=True))
                self.assertEqual(overlay, before)
        (self.root / 'nicematrix.sty').write_bytes(b'% local package')
        self.assertFalse(self.prepare({}))

    def test_missing_package_ambiguous_main_or_unverifiable_inputs(self):
        self.assertFalse(table_pass.prepare(self.main, None, {}))
        self.assertFalse(self.prepare({Path('paper.tex'): MAIN.replace(b'nicematrix', b'array')}))
        self.assertFalse(self.prepare({Path('paper.tex'): MAIN * 2}))
        stamp = compiler._stamp(self.root)
        self.tables.unlink()
        self.assertFalse(table_pass.prepare(self.main, stamp, {}))

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Requires local Tectonic')
    def test_real_aux_with_positions_matches_native(self):
        def typeset(native=False):
            result = subprocess.run([str(compiler._ENGINE), '--untrusted', '--only-cached', '-r', '0',
                                     '-k', '--outfmt', 'aux', self.main.name], cwd=self.root,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, timeout=40)
            if native and result.returncode and b'not found' in result.stdout:
                self.skipTest('nicematrix unavailable offline')
            self.assertEqual(result.returncode, 0, result.stdout[-500:])
            path = self.main.with_suffix('.aux')
            aux = path.read_bytes()
            path.unlink()
            return aux

        overlay = {}
        self.assertTrue(self.prepare(overlay))
        original = typeset(native=True)
        self.assertIn(br'\pgfsyspdfmark', original)
        self.main.write_bytes(overlay[Path('paper.tex')])
        self.assertEqual(typeset(), original)
        self.main.write_bytes(MAIN)
        overlay = {}
        with patch.dict(table_pass.os.environ, OPENCOCONUT_GRID='1'):
            self.assertTrue(table_pass.prepare(self.main, compiler._stamp(self.root), overlay, render=True))
        self.main.write_bytes(overlay[Path('paper.tex')])
        self.assertEqual(typeset(), original)

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Requires local Tectonic')
    def test_rendered_color_math_and_hyperlinks_match_native(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest('Requires PyMuPDF')
        main = MAIN.replace(br'\usepackage{nicematrix}', br"""\usepackage{xcolor}
\usepackage{nicematrix}
\usepackage{hyperref}""")
        grid = GRID.replace(br'\CodeBefore\Body', br'\CodeBefore\rectanglecolor{yellow}{1-1}{2-3}\Body')
        grid = grid.replace(br'\textbf{Metric}', br'\textcolor{blue}{\href{https://example.org}{Metric}}')
        self.main.write_bytes(main)
        self.tables.write_bytes((grid + br'\par' + b'\n') * 4)
        overlay = {}
        with patch.dict(table_pass.os.environ, OPENCOCONUT_GRID='1'):
            self.assertTrue(table_pass.prepare(self.main, compiler._stamp(self.root), overlay, render=True))

        def compile_grid(source, native=False):
            self.main.write_bytes(source)
            run = subprocess.run([str(compiler._ENGINE), '--untrusted', '--only-cached', self.main.name],
                                 cwd=self.root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=40)
            if native and run.returncode and b'not found' in run.stdout:
                self.skipTest('Table packages unavailable offline')
            self.assertEqual(run.returncode, 0, run.stdout[-500:])
            with pymupdf.open(self.main.with_suffix('.pdf')) as doc:
                return [(page.get_pixmap(dpi=144).digest, page.get_text('words'),
                         [(link.get('uri'), link['from']) for link in page.get_links()]) for page in doc]

        ordinary = compile_grid(main, native=True)
        self.assertTrue(ordinary[0][2])
        self.assertEqual(compile_grid(overlay[Path(self.main.name)]), ordinary)
