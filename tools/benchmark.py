"""Benchmark a generated paper or an isolated copy of a real source archive."""
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
import re
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import compiler
from backend import jobs
from backend import package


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


def measure(main, page=None, *, record=None):
    start = time.perf_counter()
    if page is None:
        with jobs.register(main) as job:
            result = compiler.build(main, job=job)
        pdf = result.path
        if record is not None:
            record.append((result.etag, result.replay))
    else:
        with jobs.register(main) as job:
            proof = compiler.proof(main, page, job=job)
        if not proof:
            return None
        pdf = proof.path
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


def archive_paper(root, archive):
    """Exercise the normal importer with its destination redirected to a scratch folder."""
    from unittest.mock import patch
    with patch.object(package, 'projects_dir', return_value=root), archive.open('rb') as data:
        source = package.import_zip(archive.name, data, archive.stat().st_size)
    original = source.read_bytes()
    match = re.search(rb'(?m)^[ \t]*\\title\{', original)
    if not match:
        raise ValueError(r'Archive benchmark needs a literal \title{...} in the main file.')
    point = match.end()

    def edit(index):
        # Keep each revision the same length and always start from the original.
        source.write_bytes(original[:point] + f'{index:03d} '.encode() + original[point:])
    return source, edit


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog='Only compiler calls are timed. Browser rendering, HTTP, edits and PDF checks '
               'are excluded. For real reports, run twice to warm TeX packages. '
               'First-time package downloads may require internet access.')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--archive', type=Path, help='trusted ZIP, .tar.gz or .tgz with a literal title')
    mode.add_argument('--pages', type=int, default=20, help='generated pages (default: 20)')
    parser.add_argument('--runs', type=int, default=3, help='trials per repeated case (default: 3)')
    parser.add_argument('--replay', action='store_true',
                        help='also restore the prior and current inputs and check for exact PDF reuse')
    parser.add_argument('--proof-page', type=int, choices=range(1, 13),
                        help='also time the prefix preview alongside each edited build')
    args = parser.parse_args()
    if min(args.pages, args.runs) < 1:
        parser.error('--pages and --runs must be positive integers')
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        if args.archive:
            source, edit = archive_paper(root, args.archive)
            print(f'Archive copy: {source.name}, {args.runs} title edits', flush=True)
        else:
            print('Warming up TeX packages (untimed)...', flush=True)
            measure(paper(root / 'warmup', 1))
            source = paper(root / 'paper', args.pages)
            def edit(index):
                revise(source, index)
            print(f'Synthetic paper: {args.pages} pages, {args.runs} trials per repeated case')
        if args.replay:
            edit(0)
        trace, replays = [], []
        print(f'First build:      {measure(source, record=trace):.4f} s', flush=True)
        edits, unchanged, proofs = [], [], []
        with ThreadPoolExecutor(max_workers=1) as pool:
            for index in range(1, args.runs + 1):
                edit(index)
                if args.proof_page:
                    pending = pool.submit(measure, source, args.proof_page)
                previous = trace[-1][0]
                edits.append(measure(source, record=trace))
                if args.proof_page:
                    elapsed = pending.result()
                    if elapsed is not None:
                        proofs.append(elapsed)
                unchanged.append(measure(source))
                if args.replay:
                    for number, expected in ((index - 1, previous), (index, trace[-1][0])):
                        edit(number)
                        elapsed = measure(source, record=trace)
                        actual, reason = trace[-1]
                        if reason == 'revision':
                            if not actual or actual != expected:
                                raise ValueError('Replay selected a different PDF.')
                            replays.append(elapsed * 1000)
        if args.replay:
            timing = f'{statistics.median(replays):.2f} ms' if replays else 'no hits'
            print(f'Revision median:  {timing} ({len(replays)}/{args.runs * 2} hits, undo + redo)')
        if args.proof_page:
            timing = f'{statistics.median(proofs):.4f} s' if proofs else 'skipped'
            print(f'Prefix median:    {timing} ({len(proofs)}/{args.runs} returned)')
        print(f'Edited median:    {statistics.median(edits):.4f} s')
        print(f'Unchanged median: {statistics.median(unchanged):.4f} s')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f'Benchmark failed: {error}') from error
