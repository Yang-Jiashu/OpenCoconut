"""Private auxiliary-only pass for large, plain NiceTabular grids.

For the supported package pair each nonempty cell emits a PGF rectangle.
A grid with no cell anchors can still emit its box, baseline and position
mark without registering the named rectangle and building an unused path.
Never use this overlay for the published PDF or for a convergence check.
"""
from pathlib import Path
import re


_LIMIT = 8 * 1024 * 1024
_TYPES = ('.tex', '.ltx', '.cls', '.sty', '.bbl', '.cfg', '.def', '.inc', '.tikz')
_DOCUMENT = re.compile(br'(?m)^[ \t]*\\begin\{document\}(?=[ \t]*\r?$)')
_LOAD = re.compile(br'(?m)^[ \t]*\\(?:RequirePackage|usepackage)\{nicematrix\}')
_OPEN = br'\begin{NiceTabular}'
_CLOSE = br'\end{NiceTabular}'
_COLUMNS = re.compile(br'\{(?:[lcr|]|>\{\\columncolor\{[a-zA-Z]+\}\})+\}')
_OTHER = re.compile(
    br'\\(?:pgf|tikz|Nice|CodeAfter|Block\b|SubMatrix|diagbox|Ddots\b|Cdots\b|Ldots\b|'
    br'Vdots\b|catcode|usetikzlibrary|usepgfmodule)|__nicematrix|nm-[0-9]+-'
    br'|\\(?:begin|end)\{(?:[a-zA-Z]?Nice(?!Tabular\})|tikz|pgf)')
_BEFORE = re.compile(br'\\CodeBefore\s*(?:\\rectanglecolor\{[a-zA-Z]+\}\{[\d-]+\}\{[\d-]+\}\s*)*\\Body')
_UNSAFE_CELL = re.compile(br'\\(?:node|draw|path|coordinate|begin|end|special|CodeBefore|Body|label|def|let)\b')

# Check the loaded versions inside the worker, including offline/user bundles.
# Do the half-dimension operations separately: a single scaled point of
# rounding affects later rows, especially inside a resized or rotated table.
# Use the driver's center mark and picture serial directly. Retain the actual
# cell box so deferred writes inside its contents still reach the auxiliary.
_PASS = b''.join(line.strip() for line in br"""
\makeatletter\ExplSyntaxOn
\str_if_eq:eeT{\csname ver@nicematrix.sty\endcsname}{2022/03/11~v6.8~Enhanced~arrays~with~the~help~of~PGF/TikZ}{
\str_if_eq:eeT{\csname ver@pgfcore.sty\endcsname}{2021/05/15~v3.1.9a~(3.1.9a)}{
\str_if_eq:eeT{\csname ver@pgfsys-xetex.def\endcsname}{2021/05/15~v3.1.9a~(3.1.9a)}{
\cs_if_exist:NT\__nicematrix_node_for_cell:{
\cs_set_protected:Npn\__nicematrix_node_for_cell:{
\global\pgf@picmaxx=.5\wd\l__nicematrix_cell_box
\global\pgf@picminx=-\pgf@picmaxx
\pgf@x=\ht\l__nicematrix_cell_box
\advance\pgf@x by \dp\l__nicematrix_cell_box
\ifdim\pgf@x<1pt\pgf@x=1pt\fi
\pgf@y=.5\ht\l__nicematrix_cell_box
\advance\pgf@y by -.5\dp\l__nicematrix_cell_box
\global\pgf@picmaxy=.5\pgf@x
\global\pgf@picminy=-\pgf@picmaxy
\global\advance\pgf@picmaxy by \pgf@y
\global\advance\pgf@picminy by \pgf@y
\global\advance\pgf@picture@serial@count by 1\relax
\setbox\l__nicematrix_cell_box=\hbox{
\hbox to 0pt{\kern\pgf@picmaxx
\pgfsys@markposition{pgfid\the\pgf@picture@serial@count}\hss}
\box_use_drop:N\l__nicematrix_cell_box}
\wd\l__nicematrix_cell_box=2\pgf@picmaxx
\ht\l__nicematrix_cell_box=\pgf@picmaxy
\dp\l__nicematrix_cell_box=-\pgf@picminy
\box_use_drop:N\l__nicematrix_cell_box
}}}}}
\ExplSyntaxOff\makeatother
""".splitlines())


def _grid_size(data):
    if _OTHER.search(data):
        return None
    if data.count(_OPEN) != data.count(_CLOSE):
        return None
    size = 0
    grids = data.split(_OPEN)
    if _CLOSE in grids[0]:
        return None
    for grid in grids[1:]:
        header = _COLUMNS.match(grid)
        body, end, _ = grid.partition(_CLOSE)
        if not end or not header:
            return None
        body = body[header.end():].lstrip()
        if body.startswith(b'[') or _UNSAFE_CELL.search(_BEFORE.sub(b'', body)):
            return None
        size += body.count(b'&')
    return size


def prepare(main, stamp, overlay):
    """Update only an isolated prepass overlay, never the document on disk."""
    if not stamp or str(main) not in stamp:
        return False
    budget, size, loaded, source = _LIMIT, 0, False, None
    try:
        for name, key in stamp.items():
            if key[0] == 'dir' or not name.lower().endswith(_TYPES):
                continue
            path = Path(name)
            if path.name.lower().startswith(('nicematrix.', 'pgf', 'tikz')):
                return False
            rel = path.relative_to(main.parent)
            data = overlay.get(rel)
            if data is None:
                if key[2] > budget:
                    return False
                with path.open('rb') as stream:
                    data = stream.read(budget + 1)
            budget -= len(data)
            if budget < 0:
                return False
            if path == main:
                source = data
            loaded = loaded or bool(_LOAD.search(data))
            count = _grid_size(data)
            if count is None:
                return False
            size += count
    except (OSError, ValueError):
        return False
    if not loaded or size < 256 or not source or source.count(br'\begin{document}') != 1:
        return False
    begin = _DOCUMENT.search(source)
    if not begin:
        return False
    pos = begin.end()
    overlay[Path(main.name)] = source[:pos] + _PASS + source[pos:]
    return True
