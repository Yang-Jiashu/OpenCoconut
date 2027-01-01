"""The XeTeX boundary is a necessary check, never permission to serve a prefix."""
import gzip
import os
from pathlib import Path
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend import page_checkpoint as cp, synctex, tex_kernel


def states(*numbers):
    return struct.pack('=' + 'Q'*len(numbers), *numbers)


def index(values):
    header = b'SyncTeX Version:1\nInput:1:/tree/book.tex\n' + synctex._HEADER
    body = b''.join(b'{%d\ng1,%d:%d,12\n!42\n}%d\n' % (i, (i+1)//2, x, i)
                    for i, x in enumerate(values, 1))
    return synctex.Index('test', Path('/tree'), gzip.compress(header + body + b'Postamble:\n'),
                         states(*values))


class KernelGuards(unittest.TestCase):
    def test_later_output_cannot_use_the_current_page_as_proof(self):
        for start in (br'\begin{figure}', br'\begin{table*}', br'\footnote{', br'\savebox{\x}{'):
            with self.subTest(start=start):
                self.assertFalse(cp._flow_context(start + b'\nText', 1))
        self.assertTrue(cp._flow_context(b'\\begin{document}% {\n\\begin{align*}\nx=1', 2))
        self.assertTrue(cp._flow_context(b'\\begin{figure}\n\\end{figure}\nText', 2))

    def test_convergence_requires_matching_carry_and_untouched_prefix(self):
        full = states(51, 52, 53, 54, 55)
        self.assertEqual(tex_kernel.convergence(full, states(51, 52), 2, 2), 2)
        self.assertEqual(tex_kernel.convergence(full, states(51, 82, 53), 2, 2), 3)
        self.assertEqual(tex_kernel.convergence(full, states(51, 82, 53), 2, 3), 3)
        for part in [b'', states(51, 52), states(66, 52, 53), states(51, 52, 0),
                     states(51, 52, 80), full, states(51, 52, 53)+b'x']:
            with self.subTest(part=part):
                self.assertIsNone(tex_kernel.convergence(full, part, 2, 3))
        self.assertIsNone(tex_kernel.convergence(states(10, 0, 30), states(10, 0), 2, 2))
        self.assertIsNone(tex_kernel.convergence(states(*range(10)), states(*range(8)), 2, 2))

    def test_full_job_cannot_inherit_a_cut_or_input_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)/'out'
            with patch.dict(os.environ, OC_XETEX_CUT_V1='unexpected', OC_XETEX_FOCUS_V1='bad'):
                args = ['original']
                env = tex_kernel.configure(args, out)
                self.assertNotIn('OC_XETEX_CUT_V1', env)
                self.assertNotIn('OC_XETEX_FOCUS_V1', env)
                self.assertEqual(env['OC_XETEX_TRACE_V1'], str(Path(temp)/'boundary.bin'))
                self.assertEqual(args[0], str(tex_kernel.ENGINE))

    def test_cross_page_sync_keeps_unchanged_suffix_in_one_gzip_member(self):
        base = index(range(1, 16))
        raw = cp._unpack(base)
        worker = SimpleNamespace(layout=(raw, cp._pages(raw)))
        cp.prepare_blocks(worker)
        plan = cp.Plan(3, 15, raw, b'', 4, None, worker.chunks)
        partial = index([1, 2, 71, 74])
        actual = cp._merge_map(base, partial, plan, 4)
        expected = index([1, 2, 71, 74, *range(5, 16)])
        self.assertEqual(cp._unpack(actual), cp._unpack(expected))
        self.assertEqual(actual.boundaries, expected.boundaries)
        self.assertIsNone(cp._merge_map(base, index([99, 2, 71, 74]), plan, 4))
        self.assertIsNone(cp._merge_map(base, partial, plan, 3))

    def test_split_anchor_after_page_24_waits_for_both_pages(self):
        with tempfile.TemporaryDirectory() as temp:
            base = index(range(1, 39))
            raw = cp._unpack(base)
            worker = SimpleNamespace(original=b'A\n'*14 + b'Original', focus=Path('book.tex'),
                                     remainder=None, prefix=b'A\n', info=SimpleNamespace(sync=base),
                                     kernel=True, out=Path(temp)/'out', prepared_pdf=None,
                                     layout=(raw, cp._pages(raw)))
            cp.prepare_blocks(worker)
            plan = cp.plan(worker, b'A\n'*14 + b'Revised')
            self.assertEqual((plan.page, plan.through), (29, 30))
            self.assertEqual((Path(temp)/'limit.bin').read_bytes(),
                             struct.pack('=II', 30, 34) + base.boundaries)
            with self.assertRaises(ValueError):
                tex_kernel.request(worker.out, 1, 8, base.boundaries)
            self.assertIsNone(cp.plan(worker, b'A\n'*14 + br'\input{missing}'))


@unittest.skipUnless(tex_kernel.enabled(), 'Optional native engine required')
class KernelInputTests(unittest.TestCase):
    def test_input_buffers_survive_nested_files_unicode_and_rebinding(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            # The same name may be redefined. Distinct names with a matching
            # length, first, middle and last character share the cache slot.
            source = r"""\documentclass{article}
\begin{document}
\def\aaaaz#1{1#1}
\def\abaaz#1{2#1}
\ifnum\aaaaz{3}=13\relax\else\errmessage{First binding}\fi
\ifnum\abaaz{4}=24\relax\else\errmessage{Name collision}\fi
\def\aaaaz#1{3#1}
\ifnum\aaaaz{5}=35\relax\else\errmessage{Redefinition}\fi
\def\expected{é🙂}
\input little.tex
\ifx\actual\expected\else\errmessage{Little endian}\fi
\let\actual\relax\input big.tex
\ifx\actual\expected\else\errmessage{Big endian}\fi
\let\actual\relax\input utf.tex
\ifx\actual\expected\else\errmessage{UTF8}\fi
Complete.
\end{document}
"""
            (root / 'check.tex').write_text(source, encoding='utf8')
            for name, codec in [('little', 'utf-16-le'), ('big', 'utf-16-be'), ('utf', 'utf-8')]:
                width = len('a'.encode(codec))
                # Put the supplementary code point across a block boundary.
                head = '%\r\n' + r'\def\actual{é'
                pad = (8192 - len(head.encode(codec))) // width - 1
                data = '\ufeff%' + 'a' * pad + head[1:] + '🙂}\r\n'
                (root / (name + '.tex')).write_bytes(data.encode(codec))
            run = subprocess.run([tex_kernel.ENGINE, '--only-cached', '--untrusted', '-r', '0', 'check.tex'],
                                 cwd=root, timeout=30, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(run.returncode, 0, run.stdout[-800:])
            self.assertGreater((root/'check.pdf').stat().st_size, 0)

    def test_parameter_reclamation_handles_delimiters_nesting_and_empty_groups(self):
        # Repeated long groups recycle the exact tail even when nested calls
        # consume or discard earlier arguments in a different order.
        source = br"""\documentclass{article}
\begin{document}
\def\check#1#2{\edef\received{#1}\def\expected{#2}\ifx\received\expected\else\errmessage{bad argument}\fi}
\def\swap#1,#2;{#2#1}
\def\identity#1{#1}
\def\expandpair#1#2{\swap{#1},{#2};}
\check{\expandpair{ab}{{c,d;}}}{{c,d;}ab}
\check{\swap{},{};}{}
\check{\swap x,{y};}{yx}
\check{\expandpair{}{\identity{z}}}{z}
\check{\expandpair{\identity{ab}}{\noexpand\relax}}{\relax ab}
\def\relay#1#2#3#4#5#6#7#8#9{#9#2#8#1#7#3#6#4#5}
\check{\relay{12}{}{3}{4}{}{56}7{8}9}{981273564}
\def\emptycall{}
\def\suffix{z}
\def\relayarg#1{\identity{#1}\emptycall\suffix}
\def\forward#1{\relayarg{#1}}
\check{\forward{}}{z}
\check{\forward{\identity{\suffix}}}{zz}
\protected\def\preserved{4}
\check{\preserved}{\preserved}
\ifnum\preserved=4\relax\else\errmessage{Protected macro}\fi
{\def\suffix{x}\check{\forward{ab}}{abx}}
\check{\forward{ab}}{abz}
\def\discard#1{}
\def\longlist{\discard{DATA}}
\newcount\remaining\remaining=20
\loop\longlist\advance\remaining by -1\ifnum\remaining>0\repeat
\begin{tabular}{cc}\identity{a}&b\\c&\expandpair{d}{}\end{tabular}
\end{document}
"""
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'check.tex').write_bytes(source.replace(b'DATA', b'{abc;,}' * 1500))
            result = subprocess.run([tex_kernel.ENGINE, '--only-cached', '--untrusted', '-r', '0', 'check.tex'],
                                    cwd=root, timeout=30, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertEqual(result.returncode, 0, result.stdout[-800:])

    def test_failed_argument_scans_exit_with_tex_errors(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for bad in (br'\foo{ok}{missing', br'\foo{ok}{bad\par}', br'\foo{ok}}'):
                with self.subTest(bad=bad):
                    source = br'\documentclass{article}\begin{document}\def\foo#1#2{#1#2}'
                    (root / 'check.tex').write_bytes(source + bad + br'\end{document}')
                    result = subprocess.run([tex_kernel.ENGINE, '--only-cached', '--untrusted', '-r', '0', 'check.tex'],
                                            cwd=root, timeout=30, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                    self.assertGreater(result.returncode, 0, result.stdout[-800:])
                    self.assertIn(b'foo', result.stdout)
