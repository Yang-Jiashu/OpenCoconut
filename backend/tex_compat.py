"""Small, reversible XeTeX adaptations for source archives with a supplied BBL.

Only return bytes for a disposable input tree. Never rewrite the project,
execute a converter, or infer a bibliography from a different document.
"""
import re
import unicodedata
from pathlib import Path

_LIMIT = 8 * 1024 * 1024
_BIB = re.compile(rb'(?m)^[ \t]*\\bibliography\{([a-zA-Z0-9_., /-]+)\}')
_GRAPHICS = re.compile(rb'(?m)^[ \t]*\\includegraphics(?:\[[^\]\r\n]*\])?\{([\w./-]+)\}')
# A legacy, local TrueType sans-serif map with its T1 family and scale.
_FONT = re.compile(
    rb'(?m)^\\DeclareFontFamily\{T1\}\{(\w+)\}\{\}\s*'
    rb'\\DeclareFontShape\{T1\}\{\1\}\{m\}\{n\}\{<->\s*s\s*\*\s*\[([\d.]+)\] [\w./-]+\}\{\}\s*'
    rb'\\pdfmapline\{\+\1\s*<\s*([\w/-]*/)?([\w-]+\.ttf)\s*<[^}\n]+\}\s*'
    rb'\\renewcommand\{\\sfdefault\}\{\1\}', re.I)


def _accents(text):
    # Unicode codepoints beyond 255 cannot be addressed directly in T1.
    accents = {'\u0328': 'k', '\u030c': 'v', '\u0306': 'u', '\u0301': "'",
               '\u0304': '=', '\u0307': '.', '\u030b': 'H', '\u0327': 'c'}
    for ch in set(re.findall('[\u0100-\u017f]', text)):
        pair = unicodedata.normalize('NFD', ch)
        if len(pair) == 2 and pair[1] in accents:
            text = text.replace(ch, '{' + chr(92) + accents[pair[1]] + '{' + pair[0] + '}}')
    return text


def prepare(main, stamp):
    """Return shadow overrides and user-visible notes for known archive idioms."""
    root, bbl = main.parent, main.with_suffix('.bbl')
    if not stamp or str(bbl) not in stamp or bbl.stat().st_size > _LIMIT:
        return {}, ()
    bibliography = bbl.read_bytes()
    if br'\begin{thebibliography}' not in bibliography:
        return {}, ()
    source = main.read_bytes()
    overlay, notes = {}, {}

    def local(name):
        parts = name.decode('ascii').split('/')
        return '..' not in parts and not name.startswith(b'/') and str(root.joinpath(*parts)) in stamp

    def graphics(match):
        image = match[1]
        line = match[0]
        if image.startswith(b'/') or b'..' in image.split(b'/'):
            return line
        if image.endswith(b'.eps'):
            converted = image[:-4] + b'-eps-converted-to.pdf'
            if local(converted):
                notes['eps'] = 'EPS 插图使用包内配套的矢量 PDF'
                line = line.replace(image, converted)
        if b'trim=' in line and b'px' in line:
            def trim(m):
                return re.sub(rb'(?<=\d)px\b', b'bp', m[0])
            fixed = re.sub(rb'trim=\{[^}]+\}', trim, line)
            if fixed != line:
                notes['trim'] = '插图裁剪单位 px 按默认 72 dpi 换算为 bp'
                line = fixed
        return line

    def font(match):
        folder, name = match[3] or b'', match[4]
        if not local(folder + name):
            return match[0]
        notes['font'] = '使用 fontspec 加载包内 TrueType 字体，等宽文字改用 DejaVu Sans Mono'
        return (br'\RequirePackage{fontspec}' + b'\n' +
                br'\setsansfont[Path=' + folder + b',Scale=' + match[2] + b']{' + name + b'}\n' +
                br'\setmonofont{DejaVuSansMono.ttf}')

    # TeX will otherwise run BibTeX with no databases and silently create
    # an empty bibliography, replacing the one distributed by the authors.
    declarations = list(_BIB.finditer(source))
    if len(declarations) == 1:
        match = declarations[0]
        names = [part.strip() for part in match[1].split(b',')]
        if all(name and b'..' not in name and not name.startswith(b'/') and
               not local(name if name.endswith(b'.bib') else name + b'.bib') for name in names):
            notes['bbl'] = '找不到声明的 .bib，直接读取随稿提供的 .bbl。新增引用需补充文献库'
            source = source[:match.start()] + br'\input{\jobname.bbl}' + source[match.end():]
            if b'T1' in source and b'fontenc' in source:
                try:
                    fixed = _accents(bibliography.decode('utf8')).encode('utf8')
                    if fixed != bibliography:
                        overlay[Path(bbl.name)] = fixed
                        notes['accent'] = '文献表中的扩展拉丁重音使用 TeX 重音指令'
                except UnicodeDecodeError:
                    pass

    package = br'\usepackage{CJKutf8}'
    start, end = br'\begin{CJK*}{UTF8}{gbsn}', br'\end{CJK*}'
    if package in source and source.count(start) == source.count(end) == 1:
        source = source.replace(package, br'\usepackage{xeCJK}\setCJKmainfont{FandolSong-Regular.otf}')
        source = source.replace(start, b'').replace(end, b'')
        notes['cjk'] = 'CJKutf8 宋体环境改用 xeCJK 和 Fandol 宋体'

    budget = 16 * 1024 * 1024
    for name in stamp:
        if not name.endswith(('.tex', '.cls')):
            continue
        path = Path(name)
        if not path.is_file():
            continue
        budget -= path.stat().st_size
        if budget < 0:
            return {}, ()
        original = path.read_bytes()
        data = source if path == main else original
        if path.suffix == '.cls':
            if b'microtype' in data:
                data = re.sub(rb'(?m)^[ \t]*\\DisableLigatures(?:\[[^\]\r\n]*\])?\{[^}\r\n]*\}[ \t]*$', b'', data)
                data = data.replace(br'\RequirePackage[tracking=smallcaps]{microtype}',
                                    br'\RequirePackage[tracking=false]{microtype}')
                if data != original:
                    notes['microtype'] = '跳过仅 pdfTeX 支持的字距或连字设置'
            data = _FONT.sub(font, data)
        if b'.eps' in data or b'px' in data:
            data = _GRAPHICS.sub(graphics, data)
        if data != original:
            overlay[path.relative_to(root)] = data
    return overlay, tuple(notes.values())
