"""Per-file revisions and anchored review notes shared by local launchers."""
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
import zlib
from contextlib import contextmanager, nullcontext, suppress
from pathlib import Path

from . import jobs, workspace

QUERY = frozenset(('watch', 'history', 'version', 'reviews'))
MUTATE = frozenset(('save', 'checkpoint', 'restore', 'comment', 'suggest',
                    'resolve', 'accept', 'reject'))
OPS = QUERY | MUTATE
FOLDER = '.opencoconut'
_MAX_INDEX = 4 * 1024 * 1024
_MAX_PACKED = workspace.MAX_TEXT + 65536
_MAX_STORAGE = 96 * 1024 * 1024
_MAX_VERSIONS = 320
_MAX_REVIEWS = 400
_MUTEX = threading.Lock()
_PEERS = {}
_CONFLICT = '磁盘文件已变化，已暂停保存。请对比并合并两份内容。'
_INVALID = '历史记录损坏或不安全，请检查项目中的 .opencoconut 目录。'


def _check_path(path):
    if workspace.is_link(path) or path.resolve() != path:
        raise ValueError(_INVALID)


def _regular(st):
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or getattr(st, 'st_reparse_tag', 0):
        raise ValueError(_INVALID)


def _read(path, limit):
    _check_path(path)
    st = path.lstat()
    _regular(st)
    if st.st_size > limit:
        raise ValueError('文件过大，无法读取')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags | getattr(os, 'O_NONBLOCK', 0)), 'rb') as f:
        opened = os.fstat(f.fileno())
        _regular(opened)
        if not os.path.samestat(st, opened):
            raise ValueError(_CONFLICT)
        content = f.read(limit + 1)
        if len(content) != st.st_size:
            raise ValueError(_CONFLICT)
        return content


@contextmanager
def _locked(folder):
    """Lock a stable inode across both separate launches and HTTP threads."""
    _check_path(folder)
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / 'write.lock'
    _check_path(path)
    if path.exists():
        _regular(path.lstat())
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags, 0o600)
    try:
        _regular(os.fstat(fd))
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            # A stalled shared volume must not block every other local save.
            deadline = time.monotonic() + 4
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise ValueError('另一位作者正在保存，请稍后重试。')
                    time.sleep(.025)
        _check_path(path)
        if not os.path.samestat(path.lstat(), os.fstat(fd)):
            raise ValueError(_INVALID)
        yield
    finally:
        os.close(fd)


def _write(path, raw, mode=None, expected=None):
    _check_path(path)
    if path.exists():
        _regular(path.lstat())
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.oc-', delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(raw)
            tmp.close()
            if mode is not None:
                staged.chmod(stat.S_IMODE(mode) & 0o777)
            _check_path(path)
            if expected and _stamp(path) != expected:
                raise ValueError(_CONFLICT)
            os.replace(staged, path)
        finally:
            tmp.close()
            staged.unlink(missing_ok=True)


def _publish(index, metadata, pending, path, current, new):
    # Publish history before committing the source. A failed metadata update
    # must leave the author's working file untouched.
    before = _read(index, _MAX_INDEX) if index.is_file() else None
    created = []
    try:
        for digest, packed in pending.items():
            dest = index.parent / (digest + '.z')
            exists = dest.is_file()
            if not exists or _read(dest, _MAX_PACKED) != packed:
                _write(dest, packed)
                if not exists:
                    created.append(dest)
        _write(index, metadata)
        if new != current:
            try:
                stamp, mode = _stamp(path), path.lstat().st_mode
                if _read(path, workspace.MAX_TEXT) != current.encode():
                    raise ValueError(_CONFLICT)
                _write(path, new.encode(), mode, stamp)
            except Exception:
                if before is None:
                    index.unlink(missing_ok=True)
                else:
                    _write(index, before)
                raise
    except Exception:
        for dest in created:
            with suppress(OSError):
                dest.unlink(missing_ok=True)
        raise


def _stamp(path):
    try:
        st = path.lstat()
    except FileNotFoundError:
        return ''
    _regular(st)
    tag = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return hashlib.sha256(str(tag).encode()).hexdigest()[:32]


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _text(value, maximum, blank=False):
    if not isinstance(value, str) or len(value) > maximum or (not blank and not value.strip()):
        raise ValueError('请检查输入内容和长度')
    return value


def _author(data):
    author = _text(data.get('author') or '本机作者', 40).strip()
    if any(ord(c) < 32 for c in author):
        raise ValueError('署名不能包含控制字符')
    return author


def _manifest(path):
    if not _stamp(path):
        return {'versions': [], 'reviews': []}
    try:
        doc = json.loads(_read(path, _MAX_INDEX).decode('utf8'))
        for kind, maximum in [('versions', _MAX_VERSIONS), ('reviews', _MAX_REVIEWS)]:
            if not isinstance(doc[kind], list) or len(doc[kind]) > maximum:
                raise ValueError(_INVALID)
            for record in doc[kind]:
                _text(record['file'], 4096)
                _text(record['author'], 40)
                if (not re.fullmatch('[a-f0-9]{32}', record['key'])
                        or not re.fullmatch('[a-f0-9]{64}', record['digest'])
                        or type(record['at']) is not int):
                    raise ValueError(_INVALID)
                if kind == 'versions':
                    if (type(record['size']) is not int or not 1 <= record['size'] <= _MAX_PACKED
                            or type(record['named']) is not bool):
                        raise ValueError(_INVALID)
                    _text(record['title'], 120)
                else:
                    _text(record['quote'], 8000, True)
                    _text(record['body'], 8000, True)
                    if (record['kind'] not in ('comment', 'suggest') or type(record['start']) is not int
                            or type(record['line']) is not int or record['status'] not in
                            ('open', 'resolved', 'accepted', 'rejected')):
                        raise ValueError(_INVALID)
                    if record['status'] != 'open':
                        _text(record['by'], 40)
                        if type(record['closed']) is not int:
                            raise ValueError(_INVALID)
        return doc
    except (ValueError, KeyError, TypeError, RecursionError, OverflowError) as exc:
        raise ValueError(_INVALID) from exc


def _encoded(doc):
    raw = json.dumps(doc, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    if len(raw) > _MAX_INDEX:
        raise ValueError('批注空间已满，请先处理部分批注。')
    return raw


def _snapshot(folder, item):
    raw = _read(folder / (item['digest'] + '.z'), _MAX_PACKED)
    try:
        decoder = zlib.decompressobj()
        text = decoder.decompress(raw, workspace.MAX_TEXT + 1)
        if (len(text) > workspace.MAX_TEXT or not decoder.eof or decoder.unused_data
                or _digest(text) != item['digest']):
            raise ValueError(_INVALID)
        return text.decode('utf8')
    except (zlib.error, UnicodeError) as exc:
        raise ValueError(_INVALID) from exc


def _add(versions, pending, name, text, author, title, *, named=False):
    raw = text.encode('utf8')
    if len(raw) > workspace.MAX_TEXT:
        raise ValueError('单个文本文件不能超过 8 MiB')
    digest = _digest(raw)
    packed = zlib.compress(raw, 1)
    pending[digest] = packed
    versions.insert(0, dict(file=name, key=secrets.token_hex(16), at=time.time_ns() // 1_000_000,
                            digest=digest, size=len(packed), author=author, title=title, named=named))


def _trim(versions):
    """Preserve named checkpoints. Keep the two newest entries for undo."""
    removed = set()
    sizes = {item['digest']: item['size'] for item in versions}
    used = sum(sizes.values())
    if sum(bool(item.get('named')) for item in versions) > 80:
        raise ValueError('此项目的命名版本已达 80 个。')
    for index in range(len(versions)-1, 1, -1):
        if len(versions) <= _MAX_VERSIONS and used <= _MAX_STORAGE:
            break
        if versions[index].get('named'):
            continue
        token = versions.pop(index)['digest']
        if not any(item['digest'] == token for item in versions):
            removed.add(token)
            used -= sizes[token]
    if len(versions) > _MAX_VERSIONS or used > _MAX_STORAGE:
        raise ValueError('项目历史空间已满，请先备份项目和 .opencoconut 目录。')
    if used > _MAX_STORAGE - 2 * _MAX_PACKED and versions[0].get('named'):
        raise ValueError('命名版本占用空间过多，请导出 ZIP 另行保存。')
    return removed


def _find(items, data):
    for item in items:
        if item['key'] == data.get('key'):
            return item
    raise ValueError('找不到对应记录，请刷新后再试。')


def _review(data, name, author, current):
    kind = data['op']
    body = _text(data.get('body'), 8000, blank=kind == 'suggest')
    quote = _text(data.get('quote'), 8000, blank=kind == 'comment')
    start = data.get('start')
    # CodeMirror counts UTF-16 code units, including both halves of an emoji.
    if type(start) is not int or not 0 <= start <= len(current) * 2:
        raise ValueError('无效选区')
    start = len(current.encode('utf-16-le')[:2 * start].decode('utf-16-le'))
    if not current.startswith(quote, start) or (kind == 'suggest' and body == quote):
        raise ValueError('请重新选择要修改的正文，并输入不同的建议。')
    end = start + len(quote)
    return dict(file=name, key=secrets.token_hex(16), kind=kind, author=author, status='open',
                at=time.time_ns() // 1_000_000, start=start, line=current.count('\n', 0, start) + 1,
                digest=_digest(current.encode()), body=body, quote=quote,
                unique=bool(quote) and current.find(quote) == current.rfind(quote),
                before=current[max(0, start-48):start], after=current[end:end+48])


def _accept(item, current):
    quote = item['quote']
    start = item['start']
    if item['digest'] != _digest(current.encode()):
        # Rebase only when the original context still identifies one place.
        before, after = _text(item['before'], 48, True), _text(item['after'], 48, True)
        context = before + quote + after
        pos = current.find(context)
        start = pos + len(before) if pos >= 0 and current.rfind(context) == pos else -1
        if start < 0 and item.get('unique') and quote:
            pos = current.find(quote)
            if (pos >= 0 and current.rfind(quote) == pos
                    and (pos == item['start'] or (before and current.endswith(before[-5:], 0, pos))
                         or (after and current.startswith(after[:5], pos + len(quote))))):
                start = pos
    if not quote or start < 0 or not current.startswith(quote, start):
        raise ValueError('原选段已修改或位置不唯一，请重新提出修订。')
    return current[:start] + item['body'] + current[start + len(quote):]


def _presence(path, data):
    now = time.monotonic()
    key = data.get('peer')
    if not isinstance(key, str) or not re.fullmatch(r'[a-zA-Z0-9._-]{1,80}', key):
        return []
    for peer, (_, seen) in list(_PEERS.items()):
        if seen < now - 12 or len(_PEERS) >= 256:
            del _PEERS[peer]
    _PEERS[path, key] = (_author(data), now)
    return [author for (target, client), (author, _) in _PEERS.items()
            if path == target and client != key][:16]


def _watch(path, index, name, data):
    stamp, signal = _stamp(path), _stamp(index)
    result = dict(stamp=stamp, signal=signal, peers=_presence(path, data))
    changed = data.get('stamp') != stamp
    if changed:
        result['text'] = _read(path, workspace.MAX_TEXT).decode('utf8')
    if changed or signal != data.get('signal'):
        doc = _manifest(index)
        latest = next((v for v in doc['versions'] if v['file'] == name and not v.get('named')), None)
        if changed and latest and latest['digest'] == _digest(result['text'].encode()):
            result['author'] = latest['author']
        result['open'] = sum(r['file'] == name and r['status'] == 'open' for r in doc['reviews'])
    return result


def action(main, data):
    """Dispatch an operation for the server-authorized file, never a path from metadata."""
    op, name = data['op'], data['file']
    if op not in OPS:
        raise ValueError('未知历史记录操作')
    path = workspace.location(main, name)
    folder = main.parent / FOLDER
    index = folder / 'index.json'
    _check_path(folder)
    if not workspace.editable(path):
        raise ValueError('请选择 8 MiB 以内的 UTF-8 文本文件')
    with _MUTEX, (_locked(folder) if op in MUTATE else nullcontext()):
        if op == 'watch':
            return _watch(path, index, name, data)
        doc = _manifest(index)
        versions = [v for v in doc['versions'] if v['file'] == name]
        reviews = [r for r in doc['reviews'] if r['file'] == name]
        if op == 'reviews':
            return [{k: r[k] for k in ('key', 'kind', 'at', 'author', 'line', 'quote', 'body',
                                       'status', 'by', 'closed') if k in r} for r in reviews]
        if op == 'history':
            return [{k: v[k] for k in ('key', 'at', 'author', 'title', 'named')} for v in versions]
        if op == 'version':
            return _snapshot(folder, _find(versions, data))

        author = _author(data)
        current = _read(path, workspace.MAX_TEXT).decode('utf8')
        if op not in ('resolve', 'reject') and current != data.get('old'):
            raise ValueError(_CONFLICT)
        pending = {}
        new, title = current, '自动保存'
        if op == 'save':
            new = _text(data.get('text'), workspace.MAX_TEXT, blank=True)
            if new == current:
                return True
        elif op == 'checkpoint':
            title = _text(data.get('title'), 80).strip()
            _add(doc['versions'], pending, name, current, author, title, named=True)
        elif op == 'restore':
            item = _find(versions, data)
            new = _snapshot(folder, item)
            title = '回滚 · ' + item['title'][:94]
        elif op in ('comment', 'suggest'):
            notes = doc['reviews']
            if len(notes) >= _MAX_REVIEWS:
                closed = next((r for r in reversed(notes) if r['file'] == name and r['status'] != 'open'), None)
                if not closed:
                    raise ValueError('请先处理部分未完成的批注和修订。')
                notes.remove(closed)
            notes.insert(0, _review(data, name, author, current))
        else:
            item = _find(reviews, data)
            if item['status'] != 'open' or (op == 'resolve') != (item['kind'] == 'comment'):
                raise ValueError('该批注或修订已处理，请刷新。')
            if op == 'accept':
                new = _accept(item, current)
                title = '接受 ' + item['author'] + ' 的修订'
            item.update(status={'resolve':'resolved', 'reject':'rejected', 'accept':'accepted'}[op],
                        by=author, closed=time.time_ns() // 1_000_000)

        if new != current:
            if not versions or versions[0]['digest'] != _digest(current.encode()):
                _add(doc['versions'], pending, name, current, '原文件', '修改前')
            _add(doc['versions'], pending, name, new, author, title)
        removed = _trim(doc['versions']) if pending else set()
        metadata = _encoded(doc)
        _publish(index, metadata, pending, path, current, new)
        if new != current:
            jobs.invalidate(main)
        for digest in removed:
            with suppress(OSError):
                (folder / (digest + '.z')).unlink(missing_ok=True)
        return new if op in ('accept', 'restore') else True
