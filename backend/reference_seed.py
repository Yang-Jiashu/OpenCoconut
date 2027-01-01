"""Private *input* hints for the first NiceTabular / natbib draft pass.

Only the draft XeTeX run consumes this file. Its actual output must still
converge byte-for-byte with an ordinary unmodified typesetting pass. We never
publish these approximations, copy TeX fragments, or read an old auxiliary.
"""
from collections import Counter
from pathlib import Path
import re
import unicodedata

from . import build_graph, table_pass

_LIMIT = 8 * 1024 * 1024
_BBL = br'\input{\jobname.bbl}'
_NATBIB = re.compile(br'\\(?:usepackage|RequirePackage)(?:\[[^\]\n]*\])?\{natbib\}')
_ITEM = re.compile(br'(?m)^[ \t]*\\bibitem\[([^\]]{1,4096})\]\{([\w./:-]{1,192})\}')
_AUTHOR_YEAR = re.compile(br'([^()]+)\(([0-9]{4})(?:\{\\natexlab\{([a-z])\}\})?\)([^()]*)')
_SECTIONS = (b'section', b'subsection', b'subsubsection', b'paragraph', b'subparagraph')
_UNSUPPORTED = re.compile(
    br'\^\^|\\(?:if[a-z]*|else|fi|appendix|includeonly|catcode|verb|newcounter|setcounter|'
    br'addtocounter|stepcounter|refstepcounter|pageref|nameref|vref|endinput|import|subfile)\b'
    br'|\\begin\{(?:verbatim|lstlisting|comment)\}')
_EVENT = re.compile(
    br'\\(?:input|include)\{(?P<file>[A-Za-z0-9_-][\w./-]{0,255})\}'
    br'|\\(?P<heading>section|subsection|subsubsection|paragraph|subparagraph)\s*\{'
    br'|\\begin\{(?P<figure>table|figure)\*?\}'
    br'|\\label\{(?P<label>[\w./:-]{1,192})\}'
    br'|(?P<grid>\\begin\{NiceTabular\})'
    br'|(?P<unknown>\\(?:label|input|include)\b)')


def _author(value):
    # Strip simple grouping and accent syntax. No control sequences, groups,
    # active punctuation or other TeX metacharacters can reach the output.
    value = re.sub(br"""\\(?:['"`~,]|i\b)""", b'', value)
    depth = 0
    for ch in value.decode('utf8'):
        if ch == '{':
            depth += 1
        elif ch == '}' and depth:
            depth -= 1
        elif not (ch.isalnum() or ch in " .,'~-" or
                  (not ch.isascii() and unicodedata.category(ch).startswith('P'))):
            raise ValueError
    if depth:
        raise ValueError
    value = value.replace(b'{', b'').replace(b'}', b'').replace(b'~', b' ')
    return value


def _citations(data):
    seen = set()
    for number, item in enumerate(_ITEM.finditer(data), 1):
        key = item[2]
        match = _AUTHOR_YEAR.fullmatch(b' '.join(item[1].split()))
        if not match or key in seen or number > 4096:
            raise ValueError
        seen.add(key)
        short, year, letter, long = match.groups()
        if letter:
            year += b'{' + letter + b'}'
        yield br'\bibcite{%s}{{%d}{%s}{{%s}}{{%s}}}' % (key, number, year, _author(short), _author(long))
    if not seen or len(seen) != data.count(br'\bibitem'):
        raise ValueError


def _grid(data, start, number):
    columns = table_pass._COLUMNS.match(data, start)
    end = data.find(table_pass._CLOSE, start)
    if not columns or end < columns.end():
        raise ValueError
    # Do not count line breaks inside e.g. makecell as table rows.
    width = len(re.findall(br'[lcr]', re.sub(br'>\{\\columncolor\{[A-Za-z]+\}\}', b'', columns[0])))
    depth = rows = 0
    for match in re.compile(br'\\.|[{}]').finditer(data, columns.end(), end):
        token = match[0]
        if token == b'{':
            depth += 1
        elif token == b'}':
            if not depth:
                raise ValueError
            depth -= 1
        elif token == br'\\' and depth == 0:
            rows += 1
    if depth or not 1 <= rows <= 4096 or not 1 <= width <= 512:
        raise ValueError
    return (br'\ExplSyntaxOn\tl_gset:cn{c__nicematrix_%d_tl}{\seq_gset_from_clist:Nn'
            br'\g__nicematrix_size_seq{1,%d,%d,1,%d,%d}}\ExplSyntaxOff'
            % (number, rows, rows, width, width))


def _labels(events):
    counts, seen, active = Counter(), set(), None
    for kind, value in events:
        if kind == 'grid':
            yield value
        elif kind == 'label':
            if not active or value in seen or len(seen) >= 4096:
                raise ValueError
            seen.add(value)
            parents = _SECTIONS[:_SECTIONS.index(active)] if active in _SECTIONS else ()
            numbers = [str(counts[part]).encode() for part in parents]
            last = counts[active]
            number = b'.'.join(numbers + [str(last).encode()])
            # Leave page fields empty. Only TeX can establish pagination.
            yield br'\newlabel{%s}{{%s}{}{}{%s.%s}{}}' % (value, number, active, number)
            yield br'\newlabel{%s@cref}{{[%s][%d][%s]%s}{}}' % (
                value, active, last, b','.join(numbers), number)
        else:
            active = value
            counts[active] += 1
            if kind == 'heading':
                for part in _SECTIONS[_SECTIONS.index(active)+1:]:
                    counts[part] = 0
    if not seen:
        raise ValueError


def build(main, stamp, overlay):
    """Return an auxiliary hint, or {} to keep the ordinary two draft passes."""
    budget, visited, grids = _LIMIT, set(), 0

    def read(rel):
        nonlocal budget
        path = main.parent / rel
        info = stamp.get(str(path))
        if (not info or info[0] == 'dir' or info[2] > budget or path.is_symlink()
                or rel in visited or len(visited) >= 512):
            raise ValueError
        visited.add(rel)
        data = overlay.get(rel)
        if data is None:
            with open(path, 'rb', opener=build_graph._open_source) as stream:
                data = stream.read(budget + 1)
        budget -= len(data)
        if budget < 0:
            raise ValueError
        return data

    def events(data, depth=0):
        nonlocal grids
        data = re.sub(br'(?<!\\)%[^\n]*', b'', data)
        if depth > 16 or _UNSUPPORTED.search(data):
            raise ValueError
        for match in _EVENT.finditer(data):
            kind = match.lastgroup
            if kind == 'unknown':
                raise ValueError
            if kind == 'file':
                rel = Path(match[kind].decode('ascii'))
                if not rel.suffix:
                    rel = rel.with_suffix('.tex')
                if rel.suffix != '.tex' or rel.is_absolute() or '..' in rel.parts:
                    raise ValueError
                yield from events(read(rel), depth + 1)
            elif kind == 'grid':
                grids += 1
                if grids > 256:
                    raise ValueError
                yield kind, _grid(data, match.end(), grids)
            else:
                yield kind, match[kind]

    aux = Path(main.with_suffix('.aux').name)
    if not stamp or aux in overlay or any(p.lower().endswith(('.aux', '.out')) for p in stamp):
        return {}
    try:
        data = read(Path(main.name))
        if data.count(br'\begin{document}') != 1 or data.count(_BBL) != 1:
            return {}
        preamble, body = data.split(br'\begin{document}')
        if _UNSUPPORTED.search(preamble) or _BBL not in body:
            return {}
        if not _NATBIB.search(preamble):
            cls = re.search(br'\\documentclass(?:\[[^\]\n]*\])?\{([\w-]+)\}', preamble)
            if not cls or not _NATBIB.search(read(Path(cls[1].decode('ascii') + '.cls'))):
                return {}
        bib = read(Path(main.with_suffix('.bbl').name))
        body = body.replace(table_pass._PASS, b'', 1).replace(_BBL, b'')
        lines = [br'\relax', *_labels(events(body)), *_citations(bib)]
        result = b'\n'.join(lines) + b'\n'
        if grids and len(result) <= _LIMIT:
            return {aux: result}
    except (OSError, ValueError):
        pass
    return {}
