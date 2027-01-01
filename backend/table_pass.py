"""Bounded XeTeX fast paths for large, plain NiceTabular grids.

For the supported package pair each nonempty cell emits a PGF rectangle.
A grid with no cell anchors can still emit its box, baseline and position
mark without registering the named rectangle and building an unused path.
Only the private draft may omit PGF transforms. Final output still uses
PGF to position each cell, including its normal rounding and graphics state.
"""
import os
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
def _compact(data):
    return b''.join(line.strip() for line in data.splitlines())


_START = _compact(br"""
\makeatletter\ExplSyntaxOn
\str_if_eq:eeT{\csname ver@nicematrix.sty\endcsname}{2022/03/11~v6.8~Enhanced~arrays~with~the~help~of~PGF/TikZ}{
\str_if_eq:eeT{\csname ver@pgfcore.sty\endcsname}{2021/05/15~v3.1.9a~(3.1.9a)}{
\str_if_eq:eeT{\csname ver@pgfsys-xetex.def\endcsname}{2021/05/15~v3.1.9a~(3.1.9a)}{
\cs_if_exist:NT\__nicematrix_node_for_cell:{
\cs_set_protected:Npn\__nicematrix_node_for_cell:{
""")
_DIMENSIONS = _compact(br"""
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
""")
# These plain grids do not reference the additional diagonal nodes.
# Keep both pictures so their identifiers and remembered positions agree
# with a normal run. A populated CodeBefore may still use row and column
# coordinates for background colors. Only the empty case can skip those.
_END = b'}' + _compact(br'''
\cs_set_protected:Npn\__nicematrix_create_diag_nodes:{
\pgfpicture\pgfrememberpicturepositiononpagetrue\endpgfpicture}
\cs_set_eq:NN\oc@old@coordinates\__nicematrix_CodeBefore:w
\cs_set_protected:Npn\__nicematrix_CodeBefore:w#1\q_stop{
\tl_if_blank:nT{#1}{\cs_set_eq:NN\pgfcoordinate\use_none:nn}
\oc@old@coordinates#1\q_stop}
''') + br'}}}}\ExplSyntaxOff\makeatother'
# Only a private draft can replace PGF scopes with a center mark.
_PASS = _START + _DIMENSIONS + _compact(br"""
\global\advance\pgf@picture@serial@count by 1\relax
\setbox\l__nicematrix_cell_box=\hbox{
\hbox to 0pt{\kern\pgf@picmaxx
\pgfsys@markposition{pgfid\the\pgf@picture@serial@count}\hss}
\box_use_drop:N\l__nicematrix_cell_box}
\wd\l__nicematrix_cell_box=2\pgf@picmaxx
\ht\l__nicematrix_cell_box=\pgf@picmaxy
\dp\l__nicematrix_cell_box=-\pgf@picminy
\box_use_drop:N\l__nicematrix_cell_box
""") + _END

# The guarded versions above use one rectangle with an identity transform
# and a horizontal translation per cell. Build that PGF scope directly.
# Skip per-cell layers, general transform parsing, trim and baseline evaluation.
# Keep the actual color, line width, driver transforms and position marks.
# nullfont matters even with no glyphs: PGF driver glue shifts the marks.
_RENDER = _START + br'\begingroup\pgfpicturetrue' + _DIMENSIONS + _compact(br"""
\global\advance\pgf@picture@serial@count by 1\relax
\edef\pgfpictureid{pgfid\the\pgf@picture@serial@count}
\setbox\pgfpic=\hbox to 0pt{
\pgfsys@beginpicture\pgfsys@beginscope
\pgfsetcolor{.}\pgfsetlinewidth{0.4pt}\pgftransformreset
\nullfont\spaceskip0pt\xspaceskip0pt
\pgf@pt@x=\pgf@picminx
\pgfqboxsynced{\l__nicematrix_cell_box}
\hbox to 0pt{\pgfsys@markposition{\pgfpictureid}}
\pgfsys@discardpath\pgfsys@endscope\pgfsys@endpicture\hss}
\def\pgf@shift@baseline{0pt}
\def\pgf@trimleft@final{0pt}
\def\pgf@trimright@final{0pt}
\pgfsys@typesetpicturebox\pgfpic
\endgroup
""") + _END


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


def prepare(main, stamp, overlay, *, render=False):
    """Update a disposable source tree, leaving the original files intact."""
    if render and os.environ.get('OPENCOCONUT_GRID') == '0':
        return False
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
    overlay[Path(main.name)] = source[:pos] + (_RENDER if render else _PASS) + source[pos:]
    return True
