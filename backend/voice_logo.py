"""Bounded, literal TeX lookup for a reversible logo edit. Never expand macros."""
import hashlib
import re

_SOURCES = {
    'documentclass': '.cls', 'LoadClass': '.cls', 'LoadClassWithOptions': '.cls',
    'usepackage': '.sty', 'RequirePackage': '.sty', 'RequirePackageWithOptions': '.sty',
    'input': '.tex', 'include': '.tex', 'subfile': '.tex',
}
_MAX_FILES = 96
_MAX_SOURCE = 4 * 1024 * 1024
_MAX_HITS = 8
_IMAGES = ('.pdf', '.png', '.jpg', '.jpeg')
_LOGO = re.compile(r'logo|wordmark|emblem|徽标|校徽|标志|商标|标识', re.I)
_TOKEN = re.compile(r'%[^\n]*|\\([a-zA-Z@]+|.)|[{}]', re.S)
_ARG = re.compile(r'\s*(?:\[[^\[\]%{}]{0,512}\]\s*)?\{([\w ./,+-]{1,384})\}')
_OPEN = re.compile(r'\s*\{')
_LITERAL = re.compile(r'\s*\{(verbatim\*?|Verbatim\*?|minted|lstlisting|comment|filecontents\*?)\}')


def stamp(files):
    """Bind a review to all visible inputs, including binary assets."""
    return hashlib.sha256(repr(sorted(files.items())).encode()).hexdigest()


def _commands(text):
    pos = hidden = skipped = 0
    while match := _TOKEN.search(text, pos):
        cmd, pos = match[1], match.end()
        if hidden:
            hidden += int(match[0] == '{') - int(match[0] == '}')
        elif not cmd:
            continue
        elif skipped:
            skipped += int(cmd.startswith('if')) - int(cmd == 'fi')
        elif cmd == 'iffalse':
            skipped = 1
        elif cmd in ('phantom', 'hphantom', 'vphantom', 'detokenize'):
            arg = _OPEN.match(text, pos)
            if arg:
                hidden, pos = 1, arg.end()
        elif cmd == 'begin':
            literal = _LITERAL.match(text, pos)
            if literal:
                end = r'\end{' + literal[1] + '}'
                at = text.find(end, literal.end())
                if at < 0:
                    return
                pos = at + len(end)
        elif cmd == 'verb':
            pos += int(text.startswith('*', pos))
            if pos >= len(text):
                return
            at = text.find(text[pos], pos + 1)
            if at < 0:
                return
            pos = at + 1
        elif cmd in ('string', 'noexpand'):
            following = _TOKEN.match(text, pos)
            if following:
                pos = following.end()
        elif cmd == 'endinput' or (cmd == 'end' and text.startswith('{document}', pos)):
            return
        elif cmd == 'includegraphics' or cmd in _SOURCES:
            if cmd == 'includegraphics' and text.startswith('*', pos):
                pos += 1
            arg = _ARG.match(text, pos)
            if arg:
                pos = arg.end()
                yield cmd, arg[1], match.start(), pos


def _local(value, suffixes, files):
    """Resolve from the project inventory only. Never guess between extensions."""
    name = value.strip().removeprefix('./')
    if not name or any(part.startswith('.') or not part for part in name.split('/')):
        return []
    names = [name] if name.lower().endswith(suffixes) else [name + ext for ext in suffixes]
    return [candidate for candidate in names if candidate in files]


def find(main, files, read):
    # Only open literal dependencies reachable from the actual main file.
    # An unused template or sample document must not be eligible for edits.
    queue, seen, hits = [main.name], {main.name}, []
    remaining, partial = _MAX_SOURCE, False
    for path in queue:
        remaining -= files[path][0]
        if remaining < 0:
            partial = True
            break
        try:
            text = read(main.parent / path, files[path][0]).decode('utf8')
        except UnicodeDecodeError:
            partial = True
            continue
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        for cmd, value, start, end in _commands(text):
            if cmd != 'includegraphics':
                names = value.split(',') if _SOURCES[cmd] == '.sty' else (value,)
                for name in names:
                    for child in _local(name, (_SOURCES[cmd],), files):
                        if child in seen:
                            continue
                        if len(queue) >= _MAX_FILES:
                            partial = True
                            continue
                        seen.add(child)
                        queue.append(child)
                continue
            if not _LOGO.search(value.rsplit('/', 1)[-1]):
                continue
            assets = _local(value, _IMAGES, files)
            if len(assets) != 1 or assets[0] == main.with_suffix('.pdf').name or end - start > 768:
                partial = True
                continue
            if len(hits) == _MAX_HITS:
                return dict(candidates=hits, partial=True, stamp=stamp(files))
            original = text[start:end]
            offset = len(text[:start].encode('utf-16-le')) // 2
            hits.append(dict(path=path, asset=assets[0], original=original,
                             replacement=r'\phantom{' + original + '}',
                             line=text.count('\n', 0, start) + 1, start=offset,
                             end=offset + len(original.encode('utf-16-le')) // 2))
    return dict(candidates=hits, partial=partial, stamp=stamp(files))


def validate(main, files, read, data):
    """A visual trial can only wrap one of the exact commands just located."""
    if data.get('stamp') != stamp(files):
        raise ValueError('项目已变化，请重新定位标志。')
    result = find(main, files, read)
    if not result['partial']:
        old = data['old'].encode('utf-16-le')
        new = data['text'].encode('utf-16-le')
        for hit in result['candidates']:
            if hit['path'] == data['file']:
                start, end = hit['start'] * 2, hit['end'] * 2
                if (old[start:end] == hit['original'].encode('utf-16-le') and
                        old[:start] + hit['replacement'].encode('utf-16-le') + old[end:] == new):
                    return
    raise ValueError('无法核对标志的源文件与替换范围，请重新定位。')
