"""Synthetic archive tests. No network, external fonts or TeX installation needed."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import compiler
from backend import tex_compat
from backend.build_cache import BuildCache


SOURCE = r"""\documentclass{article}
\usepackage[T1]{fontenc}
\begin{document}
See \cite{one,another}.
\bibliography{refs}
\end{document}
"""
BBL = r"""\begin{thebibliography}{2}
\bibitem{one} Žák, A. First.
\bibitem{another} Žák, B. Second.
\end{thebibliography}
"""
CJK = r"""\usepackage{CJKutf8}
\begin{CJK*}{UTF8}{gbsn}合成测试\end{CJK*}
"""
FONT = r"""\DeclareFontFamily{T1}{local}{}
\DeclareFontShape{T1}{local}{m}{n}{<-> s * [0.95] fonts/Demo}{}
\pdfmapline{+local < fonts/Demo-Regular.ttf <demo.enc}
\renewcommand{\sfdefault}{local}
"""


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.write('paper.tex', SOURCE)
        self.bbl = self.write('paper.bbl', BBL)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode('utf8') if isinstance(text, str) else text)
        return path

    def snapshot(self):
        return {p.relative_to(self.root): p.read_bytes()
                for p in self.root.rglob('*') if p.is_file()}

    def prepare(self):
        before = self.snapshot()
        result = tex_compat.prepare(self.main, compiler._stamp(self.root))
        self.assertEqual(before, self.snapshot())
        return result

    def test_missing_database_uses_supplied_bbl_and_keeps_both_citations(self):
        self.write('other.bbl', BBL.replace('First.', 'Unrelated.'))
        overlay, notes = self.prepare()
        self.assertIn(br'\input{\jobname.bbl}', overlay[Path('paper.tex')])
        self.assertNotIn(br'\bibliography{refs}', overlay[Path('paper.tex')])
        adapted = overlay[Path('paper.bbl')].decode('utf8')
        self.assertEqual(adapted, BBL.replace('Ž', r'{\v{Z}}'))
        self.assertTrue(any('.bbl' in note for note in notes))
        self.assertNotIn(Path('other.bbl'), overlay)

    def test_non_t1_input_does_not_rewrite_bbl_accents(self):
        self.write('paper.tex', SOURCE.replace(r'\usepackage[T1]{fontenc}', ''))
        overlay, _ = self.prepare()
        self.assertIn(br'\input{\jobname.bbl}', overlay[Path('paper.tex')])
        self.assertNotIn(Path('paper.bbl'), overlay)

    def test_existing_or_partial_database_keeps_bibtex(self):
        self.write('sources/refs.bib', '@article{one,title={Test}}')
        for declaration in ['sources/refs', 'sources/refs.bib', 'missing, sources/refs']:
            with self.subTest(database=declaration):
                self.write('paper.tex', SOURCE.replace('{refs}', '{' + declaration + '}'))
                self.assertEqual(self.prepare(), ({}, ()))

    def test_no_usable_matching_bibliography_means_no_adaptations(self):
        self.write('paper.tex', SOURCE + CJK)
        self.write('fonts/Demo-Regular.ttf', b'font')
        self.write('example.cls', FONT)
        self.bbl.rename(self.root/'other.bbl')
        self.assertEqual(self.prepare(), ({}, ()))
        self.write('paper.bbl', 'unrelated notes')
        self.assertEqual(self.prepare(), ({}, ()))
        self.write('paper.bbl', BBL)
        self.assertEqual(tex_compat.prepare(self.main, None), ({}, ()))
        with patch.object(tex_compat, '_LIMIT', 8):
            self.assertEqual(self.prepare(), ({}, ()))

    def test_ambiguous_external_and_nonliteral_references_are_not_guessed(self):
        for declaration in [r'\bibliography{../refs}', r'\bibliography{/external/refs}',
                            r'\bibliography{\database}', r'% \bibliography{refs}',
                            '\\bibliography{a}\n\\bibliography{b}']:
            with self.subTest(command=declaration):
                self.write('paper.tex', declaration + '\n')
                self.assertEqual(self.prepare(), ({}, ()))
        self.write('plot-eps-converted-to.pdf', b'%PDF')
        self.write('paper.tex', r"""\includegraphics{../plot.eps}
\includegraphics{/plot.eps}
\includegraphics{\folder/plot.eps}
% \includegraphics{plot.eps}
""")
        self.assertEqual(self.prepare(), ({}, ()))

    def test_external_images_do_not_receive_trim_overrides(self):
        for name in ('../plot.eps', 'fig/../plot.eps', '/absolute/plot.eps', r'\folder/plot.eps'):
            with self.subTest(graphic=name):
                self.write('paper.tex', r'\includegraphics[trim={1px 2px 3px 4px}]{' + name + '}')
                self.assertEqual(self.prepare(), ({}, ()))

    def test_class_font_requires_matching_local_file(self):
        self.write('paper.tex', r'\documentclass{demo}')
        self.write('demo.cls', FONT)
        self.assertEqual(self.prepare(), ({}, ()))
        self.write('fonts/Demo-Regular.ttf', b'font')
        self.write('demo.cls', FONT + r"""\RequirePackage[tracking=smallcaps]{microtype}
\DisableLigatures[family=local]{encoding=*}
""")
        overlay, notes = self.prepare()
        rendered = overlay[Path('demo.cls')]
        self.assertIn(br'\setsansfont[Path=fonts/,Scale=0.95]{Demo-Regular.ttf}', rendered)
        self.assertIn(br'\setmonofont{DejaVuSansMono.ttf}', rendered)
        self.assertIn(br'\RequirePackage[tracking=false]{microtype}', rendered)
        self.assertNotIn(br'\pdfmapline', rendered)
        self.assertNotIn(br'\DisableLigatures', rendered)
        self.assertTrue(notes)

    def test_single_known_cjk_environment_preserves_text(self):
        self.write('paper.tex', CJK)
        overlay, notes = self.prepare()
        text = overlay[Path('paper.tex')].decode('utf8')
        self.assertIn(r'\usepackage{xeCJK}', text)
        self.assertIn('FandolSong-Regular.otf', text)
        self.assertIn('合成测试', text)
        self.assertNotIn('CJK*', text)
        self.assertTrue(notes)
        for other in (CJK * 2, CJK.replace('gbsn', 'other'), CJK.replace(r'\end{CJK*}', '')):
            self.write('paper.tex', other)
            self.assertEqual(self.prepare(), ({}, ()))

    def test_only_paired_eps_is_replaced_and_only_trim_units_are_changed(self):
        self.write('paper.tex', r'\input{sections/result}')
        self.write('sections/result.tex', r'\includegraphics{fig/plot.eps}')
        self.write('fig/plot.eps', b'%!PS')
        self.write('fig/plot.pdf', b'%PDF')
        self.assertEqual(self.prepare(), ({}, ()))
        self.write('fig/plot-eps-converted-to.pdf', b'%PDF')
        self.write('sections/result.tex', r'\includegraphics[width=15px,trim={1px 2px 3bp 4px}]{fig/plot.eps}')
        overlay, notes = self.prepare()
        self.assertEqual(overlay, {Path('sections/result.tex'):
            br'\includegraphics[width=15px,trim={1bp 2bp 3bp 4bp}]{fig/plot-eps-converted-to.pdf}'})
        self.assertTrue(any('EPS' in note for note in notes))

    def test_compiler_uses_disposable_inputs_and_strict_bypasses_compatibility(self):
        original = self.snapshot()
        inputs = []

        def fake_engine(args, cwd, **kwargs):
            inputs.append((cwd, (cwd/'paper.tex').read_bytes(), (cwd/'paper.bbl').read_bytes()))
            output = Path(args[args.index('-o') + 1])/'paper.pdf'
            output.write_bytes(b'%PDF-1.5\n%%EOF')
            return subprocess.CompletedProcess(args, 0)

        with patch.object(compiler, '_cache', BuildCache()), \
                patch.object(compiler.subprocess, 'run', side_effect=fake_engine):
            for strict in (False, True):
                result = compiler.build(self.main, strict=strict)
                self.addCleanup(result.path.unlink, missing_ok=True)
                self.assertEqual(bool(result.notes), not strict)
                self.assertEqual(original, self.snapshot())
        self.assertNotEqual(inputs[0][0], self.root)
        self.assertFalse(inputs[0][0].exists())
        self.assertIn(br'\input{\jobname.bbl}', inputs[0][1])
        self.assertIn(br'{\v{Z}}', inputs[0][2])
        self.assertEqual(inputs[1][1:], (SOURCE.encode(), BBL.encode()))


if __name__ == '__main__':
    unittest.main()
