"""Compare two benchmark_edits or benchmark_edit_display captures with PyMuPDF.

Use a separate complete run with OPENCOCONUT_PAGE_ENGINE=0 as the reference.
Both runs must use the same archive and edits. Rendering and comparison time
are excluded from the benchmark. Each trial is compared to the last saved PDF,
never to the proposed edit that was not saved.
"""
import argparse
import hashlib
import json
from pathlib import Path

import pymupdf


def _destination(item):
    # Copying PDF objects can legitimately change their object numbers.
    return {k: v for k, v in item.items() if k != 'xref'}


def _outline(doc):
    return [(level, title, page, _destination(action))
            for level, title, page, action in doc.get_toc(simple=False)]


def _pixels(page, dpi):
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    return pixmap.width, pixmap.height, hashlib.sha256(pixmap.samples_mv).digest()


def _sequence(directory):
    names = {p.name for p in directory.glob('*.pdf')}
    stages = ('trial', 'manual') if any(n.endswith('-trial.pdf') for n in names) else ('manual',)
    count = (len(names) - 1) // len(stages)
    expected = ['initial.pdf'] + [f'{i:03d}-{stage}.pdf'
                                  for i in range(1, count + 1) for stage in stages]
    if count < 1 or names != set(expected):
        raise ValueError(f'Incomplete benchmark capture in {directory}')
    return expected


def verify(reference, candidate, pages=None, dpi=72):
    names = _sequence(reference)
    if reference.samefile(candidate) or names != _sequence(candidate):
        raise ValueError('Use two independent captures with the same edits.')
    saved = None
    for name in names:
        if (reference / name).samefile(candidate / name):
            raise ValueError(f'Shared reference file: {name}')
        with pymupdf.open(reference / name) as full, pymupdf.open(candidate / name) as actual:
            if len(full) != len(actual) or (pages and len(full) != pages):
                raise ValueError(f'{name}: expected {pages or len(full)} pages, got '
                                 f'{len(full)} reference and {len(actual)} candidate pages.')
            if _outline(full) != _outline(actual) or full.resolve_names() != actual.resolve_names():
                raise ValueError(f'{name}: different outline or named destinations')
            pixels, links = [], 0
            for left, right in zip(full, actual):
                where = f'{name}, page {left.number + 1}'
                if left.rect != right.rect or left.get_text('words') != right.get_text('words'):
                    raise ValueError(f'{where}: different text, positions or page size')
                source = [_destination(item) for item in left.get_links()]
                if source != [_destination(item) for item in right.get_links()]:
                    raise ValueError(f'{where}: different links')
                links += len(source)
                pixels.append(_pixels(left, dpi))
                if pixels[-1] != _pixels(right, dpi):
                    raise ValueError(f'{where}: different pixels at {dpi} DPI')
            changed = []
            if saved is not None:
                changed = [i + 1 for i, pair in enumerate(zip(saved, pixels)) if pair[0] != pair[1]]
                changed.extend(range(min(len(saved), len(pixels)) + 1, max(len(saved), len(pixels)) + 1))
                if not changed:
                    raise ValueError(f'{name}: no visible change relative to the previous saved PDF')
            if not name.endswith('-trial.pdf'):
                saved = pixels
            yield dict(pdf=name, pages=len(full), dpi=dpi, changed_pages=changed, links=links,
                       outline=len(full.get_toc()), destinations=len(full.resolve_names()))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--pages', type=int, help='Require this page count in every PDF.')
    parser.add_argument('--dpi', type=int, default=72)
    args = parser.parse_args()
    for row in verify(args.reference, args.candidate, args.pages, args.dpi):
        print(json.dumps(row), flush=True)
