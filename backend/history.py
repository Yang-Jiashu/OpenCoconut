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
MUTATE = frozenset(('save', 'checkpoint', 'restore', 'undoVersion', 'nameVersion',
                    'unpinVersion', 'comment', 'suggest', 'resolve', 'accept', 'reject'))
OPS = QUERY | MUTATE
FOLDER = '.opencoconut'
_MAX_INDEX = 4 * 1024 * 1024
_MAX_PACKED = workspace.MAX_TEXT + 65536
_MAX_STORAGE = 96 * 1024 * 1024
_MAX_VERSIONS = 320
_MAX_NAMED = 80
_MAX_REVIEWS = 400
_SOURCE_BATCH_BYTES = 1024 * 1024
_SAVE_TITLES = {
    'manual': '自动保存', 'ai': 'AI 改稿', 'merge': '合并修改',
    'voice': '语音改稿', 'voiceUndo': '语音撤销', 'voiceRedo': '语音重做',
    'voiceRestore': '语音恢复版本',
}
_RESTORES = {'restore', 'voiceRestore'}
_CHECKPOINTS = {'checkpoint', 'voiceCheckpoint'}
_ORIGINS = set(_SAVE_TITLES) | _RESTORES | _CHECKPOINTS | {'before', 'accept', 'beforeRestore', 'undoVersion'}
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
    return _metadata_stamp(st)


def _metadata_stamp(st):
    _regular(st)
    tag = (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
    return hashlib.sha256(str(tag).encode()).hexdigest()[:32]


def _source_names(files, limit):
    if not isinstance(files, list) or len(files) > limit or any(
            not isinstance(name, str) or len(name) > 4096 for name in files):
        raise ValueError(f'一次最多核对 {limit} 个项目内的 TeX 文件')
    return dict.fromkeys(files)


def _source_files(main, names):
    """Only named, readable, project-local TeX files. Never enumerate a directory."""
    for name in names:
        try:
            path = workspace.location(main, name)
            if path.suffix.lower() not in ('.tex', '.ltx'):
                continue
            st = path.lstat()
            if st.st_size <= workspace.MAX_TEXT and os.access(path, os.R_OK):
                yield name, path, st.st_size, _metadata_stamp(st)
        except (OSError, RuntimeError, ValueError):
            # A vanished or unsafe path invalidates its own entry only.
            continue


def source_stamps(main, files):
    """Validate just the named TeX dependencies without reading their contents."""
    stamps = _source_names(files, 96)
    for name, _, _, stamp in _source_files(main, stamps):
        stamps[name] = stamp
    return stamps


def source_batch(main, files):
    """Read a bounded batch of explicit includes. Omitted entries can be retried singly."""
    remaining = _SOURCE_BATCH_BYTES
    entries = {}
    for name, path, size, stamp in _source_files(main, _source_names(files, 32)):
        if size > remaining:
            continue
        # Charge failed reads and decoding errors too. Preserve all line endings
        # just like the single-file read so source offsets stay consistent.
        remaining -= size
        try:
            text = _read(path, size).decode('utf8')
            if _stamp(path) == stamp:
                entries[name] = dict(text=text, stamp=stamp)
        except (OSError, RuntimeError, ValueError):
            continue
    return dict(entries=entries)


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


def _title(data):
    title = _text(data.get('title'), 80).strip()
    if any(ord(c) < 32 for c in title):
        raise ValueError('版本名称不能包含控制字符')
    return title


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
                    # Older manifests had no source labels or undo pointers.
                    record.setdefault('origin', 'checkpoint' if record['named'] else 'manual')
                    if record['origin'] not in _ORIGINS:
                        raise ValueError(_INVALID)
                    if record['origin'] in _RESTORES and not re.fullmatch('[a-f0-9]{32}', record['backup']):
                        raise ValueError(_INVALID)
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
    try:
        raw = _read(folder / (item['digest'] + '.z'), _MAX_PACKED)
        decoder = zlib.decompressobj()
        text = decoder.decompress(raw, workspace.MAX_TEXT + 1)
        if (len(text) > workspace.MAX_TEXT or not decoder.eof or decoder.unused_data
                or _digest(text) != item['digest']):
            raise ValueError(_INVALID)
        return text.decode('utf8')
    except (FileNotFoundError, zlib.error, UnicodeError) as exc:
        raise ValueError(_INVALID) from exc


def _add(versions, pending, name, text, author, title, origin, *, named=False):
    raw = text.encode('utf8')
    if len(raw) > workspace.MAX_TEXT:
        raise ValueError('单个文本文件不能超过 8 MiB')
    digest = _digest(raw)
    packed = zlib.compress(raw, 1)
    pending[digest] = packed
    row = dict(file=name, key=secrets.token_hex(16), at=time.time_ns() // 1_000_000,
               digest=digest, size=len(packed), author=author, title=title, named=named, origin=origin)
    versions.insert(0, row)
    return row


def _check_pins(versions):
    # Even with a full set of pinned drafts, reserve space for both sides
    # of a restore. Multiple names for identical source share one blob.
    pins = [v for v in versions if v['named']]
    if len(pins) > _MAX_NAMED:
        raise ValueError('此项目的命名版本已达 80 个，请先取消固定部分版本。')
    if sum({v['digest']: v['size'] for v in pins}.values()) > _MAX_STORAGE - 2 * _MAX_PACKED:
        raise ValueError('命名版本占用空间过多，请先取消固定部分版本。')


def _trim(versions):
    """Preserve named checkpoints. Keep the two newest entries for undo."""
    removed = set()
    sizes = {item['digest']: item['size'] for item in versions}
    used = sum(sizes.values())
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
    return removed


def _undo_pair(versions, digest):
    """Only a live rollback and its own preceding backup may be undone."""
    edits = (v for v in versions if v['origin'] not in _CHECKPOINTS)
    latest = next(edits, None)
    if not latest or latest['origin'] not in _RESTORES or latest['digest'] != digest:
        return None, None
    backup = next(edits, None)
    if not backup or backup['origin'] != 'beforeRestore' or backup['key'] != latest['backup']:
        return None, None
    return latest, backup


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
        latest = next((v for v in doc['versions'] if v['file'] == name and v['origin'] not in _CHECKPOINTS), None)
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
            digest = _digest(_read(path, workspace.MAX_TEXT))
            undo, _ = _undo_pair(versions, digest)
            return [dict(key=v['key'], at=v['at'], author=v['author'], title=v['title'],
                         named=v['named'], origin=v['origin'], current=v['digest'] == digest,
                         compiled=v.get('compiled') is True, canUndo=v is undo) for v in versions]
        if op == 'version':
            return _snapshot(folder, _find(versions, data))

        author = _author(data)
        current = _read(path, workspace.MAX_TEXT).decode('utf8')
        naming = op in ('nameVersion', 'unpinVersion')
        if op not in ('resolve', 'reject') and (not naming or 'old' in data) and current != data.get('old'):
            raise ValueError(_CONFLICT)
        if naming:
            item = _find(versions, data)
            item['named'] = op == 'nameVersion'
            if item['named']:
                item['title'] = _title(data)
                _check_pins(doc['versions'])
                _snapshot(folder, item)
            _write(index, _encoded(doc))
            return True
        pending = {}
        new, origin = current, op
        if op == 'save':
            origin = data.get('origin', 'manual')
            if not isinstance(origin, str) or origin not in _SAVE_TITLES:
                raise ValueError('未知保存来源')
            title = _SAVE_TITLES[origin]
            new = _text(data.get('text'), workspace.MAX_TEXT, blank=True)
            if new == current:
                return True
        elif op == 'checkpoint':
            if data.get('origin') == 'voice':
                origin = 'voiceCheckpoint'
            _add(doc['versions'], pending, name, current, author, _title(data), origin, named=True)
            _check_pins(doc['versions'])
        elif op == 'restore':
            item = _find(versions, data)
            new = _snapshot(folder, item)
            if data.get('origin') == 'voiceRestore':
                origin = 'voiceRestore'
            prefix = '语音恢复版本' if origin == 'voiceRestore' else '回滚'
            title = prefix + ' · ' + re.sub(r'^(?:(?:回滚|语音恢复版本) · )+', '', item['title'])[:94]
        elif op == 'undoVersion':
            latest, backup = _undo_pair(versions, _digest(current.encode()))
            if not latest or latest['key'] != data.get('key'):
                raise ValueError('只能撤销当前文件最近一次回滚。请重新核对历史版本。')
            new = _snapshot(folder, backup)
            title = '撤销回滚'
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
            entries = doc['versions']
            if origin in _RESTORES:
                backup = _add(entries, pending, name, current, author, '回滚前', 'beforeRestore')
                row = _add(entries, pending, name, new, author, title, origin)
                row['backup'] = backup['key']
            else:
                previous = versions[0] if versions else None
                if not previous or previous['digest'] != _digest(current.encode()):
                    previous = _add(entries, pending, name, current, '原文件', '修改前', 'before')
                if op == 'save' and data.get('compiledBase') is True:
                    previous['compiled'] = True
                _add(entries, pending, name, new, author, title, origin)
        removed = _trim(doc['versions']) if pending else set()
        metadata = _encoded(doc)
        _publish(index, metadata, pending, path, current, new)
        if new != current:
            jobs.invalidate(main)
        for digest in removed:
            with suppress(OSError):
                (folder / (digest + '.z')).unlink(missing_ok=True)
        if data.get('details') is True and op in ('restore', 'undoVersion'):
            return dict(text=new, key=doc['versions'][0]['key'] if new != current else None)
        return new if op in ('accept', 'restore', 'undoVersion') else True


def rename(main, source, destination):
    """Move the live entries only. Trash and project snapshots retain their own paths."""
    root = main.parent
    old, new = (path.relative_to(root).as_posix() for path in (source, destination))
    folder = root / FOLDER
    index = folder / 'index.json'
    with _MUTEX, _locked(folder):
        _check_path(source)
        _check_path(destination)
        if source.samefile(main) or source in destination.parents:
            raise ValueError('不能移动主文件或将目录移入自身')
        if destination.exists():
            raise ValueError(f'{new} 已存在，请换一个名称')
        stamp = _stamp(index)
        doc = _manifest(index)
        records = doc['versions'] + doc['reviews']
        moves = {old: new}
        if records and source.is_dir():
            # A deleted child may still have a timeline under this prefix.
            # Its trash entry will restore it under the original name.
            moves = {name: new + name[len(old):] for name in workspace.tree(main)['files']
                     if name.startswith(old + '/')}
        occupied = {row['file'] for row in records}.intersection(moves.values())
        if occupied:
            raise ValueError(f'{min(occupied)} 已有历史版本或批注，请换一个名称。')
        changed = False
        for row in records:
            if row['file'] in moves:
                row['file'] = _text(moves[row['file']], 4096)
                changed = True
        metadata = _encoded(doc) if changed else None
        original = source.lstat()
        source.rename(workspace.new_path(main, new))
        if changed:
            try:
                _write(index, metadata, expected=stamp)
            except Exception:
                # _write atomically publishes the new index. If it failed,
                # reverse the move without overwriting another author's file.
                _check_path(source)
                _check_path(destination)
                if source.exists() or not os.path.samestat(original, destination.lstat()):
                    raise ValueError('路径在重命名期间发生变化，历史仍保留在原路径，请检查两个文件。')
                destination.rename(source)
                raise
        jobs.invalidate(main)
