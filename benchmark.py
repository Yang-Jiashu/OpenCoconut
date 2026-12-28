"""Time local compilation of a generated, multi-file LaTeX paper."""
import argparse
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

import compiler


def paper(root, pages):
    sections = root / 'sections'
    sections.mkdir(parents=True)
    (root / 'refs.bib').write_text(
        '@article{sample,author={Test, A.},title={Synthetic data},'
        'journal={Benchmark},year={2025}}\n', encoding='utf8')
    main = root / 'main.tex'
    inputs = []
    for i in range(1, pages + 1):
        name = f'sections/part{i}.tex'
        inputs.append(r'\input{' + name + '}')
        content = rf"""\section{{Experiment {i}}}\label{{sec:{i}}}
We compare the estimates with Section~\ref{{sec:{i % pages + 1}}}
using the sampling procedure of Test~\cite{{sample}}.
\begin{{equation}}\label{{eq:{i}}}
  \widehat{{\mu}}_{i} = \frac{{1}}{{n}}\sum_{{j=1}}^n x_j
\end{{equation}}
Equation~\eqref{{eq:{i}}} is evaluated at the following sample sizes.
\begin{{center}}\begin{{tabular}}{{lrr}}
Method & Samples & Mean \\ \hline
Baseline & 100 & 0.31 \\
Variant & 200 & 0.34
\end{{tabular}}\end{{center}}
"""
        if i == 1 + pages // 2:
            content += '\\input{revision.tex}\n'
        (root / name).write_text(content, encoding='utf8')
    main.write_text(r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
""" + '\n\\newpage\n'.join(inputs) + r"""
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
""", encoding='utf8')
    revise(main, 0)
    return main


def revise(main, index):
    (main.parent / 'revision.tex').write_text(
        f'We repeat the experiment on sample {index}.\n', encoding='utf8')


def measure(main):
    start = time.perf_counter()
    pdf = compiler.compile_pdf(main)
    elapsed = time.perf_counter() - start
    try:
        size = pdf.stat().st_size
        with pdf.open('rb') as stream:
            header = stream.read(5)
            stream.seek(max(0, size - 1024))
            trailer = re.search(rb'startxref\s+(\d+)\s+%%EOF\s*$', stream.read())
        if header != b'%PDF-' or not trailer or not 0 < int(trailer[1]) < size:
            raise ValueError('Compiler returned an invalid PDF header or trailer.')
        return elapsed
    finally:
        pdf.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='Only compile_pdf is timed. Browser rendering, HTTP, edits and PDF checks '
               'are excluded. A separate untimed build warms the TeX package cache. '
               'First-time package downloads may require internet access.')
    parser.add_argument('--pages', type=int, default=20, help='generated pages (default: 20)')
    parser.add_argument('--runs', type=int, default=3, help='trials per repeated case (default: 3)')
    args = parser.parse_args()
    if min(args.pages, args.runs) < 1:
        parser.error('--pages and --runs must be positive integers')
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        print('Warming up TeX packages (untimed)...', flush=True)
        measure(paper(root / 'warmup', 1))
        source = paper(root / 'paper', args.pages)
        print(f'Synthetic paper: {args.pages} pages, {args.runs} trials per repeated case')
        print(f'First build:      {measure(source):.4f} s', flush=True)
        edits, unchanged = [], []
        for index in range(1, args.runs + 1):
            revise(source, index)
            edits.append(measure(source))
            unchanged.append(measure(source))
        print(f'Edited median:    {statistics.median(edits):.4f} s')
        print(f'Unchanged median: {statistics.median(unchanged):.4f} s')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f'Benchmark failed: {error}') from error
