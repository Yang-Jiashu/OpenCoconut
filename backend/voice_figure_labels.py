"""Read printed figure numbers from one build's in-memory auxiliary snapshot."""
import io
import re
from pathlib import Path


_LOF = re.compile(r'\\@writefile\{lof\}\{\\contentsline\s*\{figure\}\s*')
_NUMBER = re.compile(r'\\numberline\s*')
_CHILD = re.compile(r'\\@input\{([^{}\\:\x00-\x1f]{1,512}\.aux)\}\s*')
_LABEL = re.compile(r'\\newlabel\{([\w:./+,-]{1,160})\}\s*')
_SUBLABEL = re.compile(r'\\newlabel\{sub@([\w:./+,-]{1,160})\}')
_PRINTED = re.compile(r'[\w.-]{1,32}')
_LIMIT = 512


def _rows(seed, primary):
    """Follow only literal \\@input edges, in order, never filesystem paths."""
    seen = set()

    def visit(path, depth):
        if (path not in seed or path in seen or depth > 32 or path.anchor
                or any(part.startswith('.') for part in path.parts)):
            raise ValueError('Incomplete auxiliary graph')
        seen.add(path)
        for raw in io.BytesIO(seed[path]):
            if not raw.startswith((b'\\@input', b'\\@writefile', b'\\newlabel')):
                # A different record breaks adjacency for untyped labels.
                if not raw.startswith(b'\\providecommand'):
                    yield ''
                continue
            if len(raw) > 16384:
                raise ValueError('Oversized auxiliary record')
            line = raw.decode('utf8').strip()
            if line.startswith(r'\@input'):
                child = _CHILD.fullmatch(line)
                if not child:
                    raise ValueError('Unsupported auxiliary include')
                yield ''
                yield from visit(Path(child[1]), depth + 1)
                yield ''
            else:
                yield line

    yield from visit(Path(primary), 0)


def _group(text, pos):
    """Extract a single balanced TeX argument without interpreting commands."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos == len(text) or text[pos] != '{':
        return '', pos
    start = pos + 1
    pos, depth = start, 1
    while pos < len(text):
        if text[pos] == '\\':
            pos += 1
        elif text[pos] == '{':
            depth += 1
        elif text[pos] == '}':
            depth -= 1
            if not depth:
                return text[start:pos].strip(), pos + 1
        pos += 1
    raise ValueError('Incomplete auxiliary argument')


def _caption(text):
    text = re.sub(r'^\\ignorespaces\b|\\relax\s*$', '', text)
    return ' '.join(text.split())[:800]


def read(seed, primary):
    """A .aux page is a printed label and may differ from a PDF page index."""
    figures, anchors, standalone = [], {}, set()
    sublabels = set()
    previous = None
    try:
        for i, line in enumerate(_rows(seed, primary)):
            if i > 100000 or len(figures) > _LIMIT:
                return {}
            pending, previous = previous, None
            record = _LOF.match(line)
            if record:
                body, pos = _group(line, record.end())
                page, pos = _group(line, pos)
                anchor, _ = _group(line, pos)
                prefix = _NUMBER.match(body)
                if not prefix:
                    continue
                number, pos = _group(body, prefix.end())
                if not _PRINTED.fullmatch(number) or not _PRINTED.fullmatch(page):
                    return {}
                title = body[pos:].strip()
                if title.startswith('{'):
                    title, _ = _group(title, 0)
                key = (number, page, anchor)
                if key in standalone:
                    # A delayed list-of-figures entry after a typed label.
                    standalone.remove(key)
                    anchors[key]['caption'] = _caption(title)
                    continue
                item = dict(number=number, page=page, caption=_caption(title), label='')
                figures.append(item)
                previous = (item, anchor)
                if anchor:
                    anchors[key] = item if key not in anchors else None
                continue

            # subcaption writes both the ordinary label and a sub@ companion.
            # Hyperref may use the parent's figure.* anchor on both records.
            sub = _SUBLABEL.match(line)
            if sub:
                if len(sublabels) >= 4096:
                    return {}
                sublabels.add(sub[1])
                continue
            match = _LABEL.match(line)
            if not match:
                continue
            body, _ = _group(line, match.end())
            number, pos = _group(body, 0)
            page, pos = _group(body, pos)
            title, pos = _group(body, pos)
            anchor, _ = _group(body, pos)
            if not _PRINTED.fullmatch(number) or not _PRINTED.fullmatch(page):
                continue
            # Plain LaTeX labels have no type. A section, equation and table
            # may all have the same number and page. Only pair adjacent rows.
            item = None
            if pending:
                candidate, dest = pending
                if (number, page) == (candidate['number'], candidate['page']):
                    if anchor and dest and anchor != dest:
                        continue
                    item = candidate
            if anchor.startswith('figure.'):
                # Hyperref gives a typed anchor even with list=false.
                key = (number, page, anchor)
                if key not in anchors:
                    if item is None:
                        item = dict(number=number, page=page, caption=_caption(title), label='')
                        figures.append(item)
                        standalone.add(key)
                    anchors[key] = item
                item = anchors[key]
            elif anchor:
                continue
            if item and not item['label']:
                item['label'] = match[1]
    except ValueError:
        return {}
    if sublabels:
        skip = {id(anchors[key]) for key in standalone if anchors[key]['label'] in sublabels}
        figures = [f for f in figures if id(f) not in skip]
    return {'figures': figures} if 0 < len(figures) <= _LIMIT else {}
