"""Private first-draft hints must be derived only from literal project data."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from backend import compiler, reference_seed, table_pass


MAIN = br"""\documentclass{article}
\usepackage{nicematrix}
\usepackage[authoryear]{natbib}
\begin{document}
% \input{ignored}
\section{Methods}\label{sec:m}
\input{chapters/data}
See \ref{tab:a}, \citep{demo2025}.
\input{\jobname.bbl}
\end{document}
"""
CHAPTER = br"""\subsection{Measurements}\label{sec:data}
\begin{table}
\begin{NiceTabular}{lc}
A & 1 \\
B & 2 \\
\end{NiceTabular}
\caption{Results}\label{tab:a}
\end{table}
"""
BIB = br"""\begin{thebibliography}{1}
\providecommand{\natexlab}[1]{#1}
\bibitem[Example et~al.(2025{\natexlab{a}})Example,
 Smith, and Jones]{demo2025}
Example. A short title.
\end{thebibliography}
"""


class ReferenceSeedTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / 'work.tex'
        self.bib = self.root / 'work.bbl'
        self.chapter = self.root / 'chapters/data.tex'
        self.chapter.parent.mkdir()
        self.main.write_bytes(MAIN)
        self.chapter.write_bytes(CHAPTER)
        self.bib.write_bytes(BIB)

    def seed(self, overlay=None):
        return reference_seed.build(self.main, compiler._stamp(self.root), overlay or {})

    def test_literal_labels_citations_and_grid_only(self):
        initial = compiler._stamp(self.root)
        result = self.seed()
        self.assertEqual(set(result), {Path('work.aux')})
        data = result[Path('work.aux')]
        self.assertIn(br'\newlabel{sec:data}{{1.1}{}{}{subsection.1.1}{}}', data)
        self.assertIn(br'\newlabel{tab:a}{{1}{}{}{table.1}{}}', data)
        self.assertIn(br'\bibcite{demo2025}{{1}{2025{a}}{{Example et al.}}{{Example, Smith, and Jones}}}', data)
        self.assertIn(br'\g__nicematrix_size_seq{1,2,2,1,2,2}', data)
        self.assertNotIn(b'A short title', data)
        self.assertEqual(compiler._stamp(self.root), initial)

    def test_overlay_and_nested_cell_wrap(self):
        cls = self.root / 'custom.cls'
        cls.write_bytes(br'\RequirePackage{natbib}')
        src = MAIN.replace(b'article', b'custom').replace(br'\usepackage[authoryear]{natbib}', b'')
        chapter = CHAPTER.replace(b'A &', br'\makecell{A\\B} &').replace(b'tab:a', b'tab:b')
        overlay = {Path('work.tex'): src, Path('chapters/data.tex'): chapter}
        result = self.seed(overlay)[Path('work.aux')]
        self.assertIn(br'\newlabel{tab:b}', result)
        self.assertIn(br'\g__nicematrix_size_seq{1,2,2,1,2,2}', result)
        self.assertEqual(self.chapter.read_bytes(), CHAPTER)

    def test_declines_unsupported_or_untrusted_bibliography(self):
        for value in (b'', BIB + BIB, BIB.replace(b'demo2025', br'\jobname'),
                      BIB.replace(b'Example et', br'\textbf{Example} et'),
                      BIB.replace(b'Smith', br'\input{secret}'), BIB.replace(b'Smith', b'Sm%ith'),
                      BIB.replace(b'Smith', b'Sm^^41'), BIB.replace(b'Smith', b'Sm}ith'),
                      BIB.replace(b'Jones', b'\xff'), BIB.replace(b'2025', b'forthcoming')):
            with self.subTest(value=value):
                self.assertEqual(self.seed({Path('work.bbl'): value}), {})

    def test_rejects_missing_repeated_dynamic_and_escape_paths(self):
        for target in (b'work', b'missing', b'../elsewhere', b'/root/test', br'\jobname', b'work.bbl'):
            with self.subTest(target=target):
                data = CHAPTER + br'\input{' + target + b'}'
                self.assertFalse(self.seed({Path('chapters/data.tex'): data}))
        for fragment in (br'\pageref{sec:data}', br'\input{chapters/data}', br'\catcode',
                         br'\label{sec:m}', br'\label{\jobname}', br'\setcounter{table}{4}',
                         br'\iftrue\fi', br'\input other.tex', br'\begin{NiceTabular}{l}'):
            with self.subTest(fragment=fragment):
                self.assertFalse(self.seed({Path('chapters/data.tex'): CHAPTER + fragment}))

    def test_no_existing_aux_or_unbounded_inputs(self):
        self.assertFalse(reference_seed.build(self.main, None, {}))
        self.assertFalse(self.seed({Path('work.aux'): b'old'}))
        self.assertFalse(self.seed({Path('work.tex'): MAIN.replace(b'natbib', b'other')}))
        self.assertFalse(self.seed({Path('work.tex'): MAIN.replace(br'\input{\jobname.bbl}', b'')}))
        with patch.object(reference_seed, '_LIMIT', 100):
            self.assertFalse(self.seed())
        self.main.with_suffix('.aux').write_bytes(b'old')
        self.assertFalse(self.seed())

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Requires local Tectonic')
    def test_single_private_draft_matches_regular_aux(self):
        # Force a large eligible grid and use the real package implementation.
        rows = (br'A & 1 & 2 & 3 & 4 & 5 & 6 & 7 & 8 \\' + b'\n') * 32
        chapter = CHAPTER[:CHAPTER.index(b'{lc}')] + b'{lcccccccc}\n' + rows + CHAPTER[CHAPTER.index(br'\end{NiceTabular}'):]
        self.chapter.write_bytes(chapter)
        draft = {}
        self.assertTrue(table_pass.prepare(self.main, compiler._stamp(self.root), draft))
        hints = self.seed(draft)
        self.assertTrue(hints)
        self.assertEqual(hints, self.seed())

        def aux(dest, passes):
            dest.mkdir()
            result = subprocess.run([str(compiler._ENGINE), '--only-cached', '--untrusted',
                                     '--outfmt', 'xdv', '-k', '-r', str(passes), '-o', str(dest),
                                     self.main.name], cwd=self.root, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=40)
            if result.returncode and b'not found' in result.stdout:
                self.skipTest('TeX packages unavailable offline')
            self.assertEqual(result.returncode, 0, result.stdout[-600:])
            return (dest / 'work.aux').read_bytes()

        expected = aux(self.root / 'native', 2)
        self.main.write_bytes(draft[Path(self.main.name)])
        self.main.with_suffix('.aux').write_bytes(hints[Path('work.aux')])
        self.assertEqual(aux(self.root / 'draft', 0), expected)
