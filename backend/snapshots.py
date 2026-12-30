"""Local whole-project checkpoints. No file or image contents leave the server."""
import hashlib
import json
import os
import re
import secrets
import stat
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from . import history, jobs, workspace

OPS = frozenset(('projectHistory', 'projectCheckpoint', 'projectPreview',
                 'projectRestore', 'projectDelete'))
_FILES = 4096
_BYTES = 512 * 1024 * 1024
_STORAGE = 2 * _BYTES
_INDEX = 32 * 1024 * 1024
_NAMED, _BACKUPS = 40, 10
_INVALID = '项目版本损坏或包含不安全的路径，未更改论文。'
_CHANGED = '项目内容已变化，请重新对比后再回滚。'
_FULL = '项目版本空间不足，请先删除不需要的版本。'
_LIMIT = '项目快照最多包含 4096 个文件、共 512 MiB，单个文件不超过 256 MiB。'


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      allow_nan=False, separators=(',', ':')).encode()


def _row(record):
    files = record['files']
    return dict(key=record['key'], title=record['title'], author=record['author'],
                at=record['at'], automatic=record['automatic'], count=len(files),
                bytes=sum(size for _, size in files.values()))


def _excluded(main, name):
    return name.casefold() == main.with_suffix('.pdf').name.casefold()


def _load(index, main):
    if not history._stamp(index):
        return []
    try:
        doc = json.loads(history._read(index, _INDEX).decode('utf8'))
        rows = doc['snapshots']
        if (not isinstance(rows, list) or len(rows) > _NAMED + _BACKUPS or
                doc['checksum'] != history._digest(_json(rows))):
            raise ValueError(_INVALID)
        keys = set()
        for row in rows:
            history._text(row['title'], 80)
            history._text(row['author'], 40)
            files = row['files']
            if (not re.fullmatch('[a-f0-9]{32}', row['key']) or row['key'] in keys
                    or type(row['at']) is not int or type(row['automatic']) is not bool
                    or not isinstance(files, dict) or not 1 <= len(files) <= _FILES
                    or main.name not in files):
                raise ValueError(_INVALID)
            keys.add(row['key'])
            for name, value in files.items():
                if (not name or len(name) > 4096 or '\\' in name or _excluded(main, name)
                        or any(workspace._bad_name(p) for p in name.split('/'))
                        or not isinstance(value, list) or len(value) != 2
                        or not re.fullmatch('[a-f0-9]{64}', value[0])
                        or type(value[1]) is not int or not 0 <= value[1] <= workspace.MAX_FILE):
                    raise ValueError(_INVALID)
            if _row(row)['bytes'] > _BYTES:
                raise ValueError(_INVALID)
        return rows
    except (TypeError, KeyError, ValueError, RecursionError, OverflowError) as exc:
        raise ValueError(_INVALID) from exc


def _objects(rows):
    return {digest: size for row in rows for digest, size in row['files'].values()}


def _trim(rows):
    # Leave room for a full pre-restore backup, even with many named versions.
    named = [r for r in rows if not r['automatic']]
    if len(named) > _NAMED or sum(_objects(named).values()) > _STORAGE - _BYTES:
        raise ValueError(_FULL)
    while len(rows) - len(named) > _BACKUPS or sum(_objects(rows).values()) > _STORAGE:
        oldest = next((r for r in reversed(rows) if r['automatic']), None)
        if not oldest or oldest is rows[0]:
            raise ValueError(_FULL)
        rows.remove(oldest)


def _scan(main):
    """Scan visible entries explicitly so unreadable folders never appear empty."""
    root = main.parent
    stamps, stack, total = {}, [root], 0
    while stack:
        folder = stack.pop()
        history._check_path(folder)
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name.startswith('.'):
                    continue
                path = Path(entry.path)
                name = path.relative_to(root).as_posix()
                if _excluded(main, name):
                    continue
                if len(name) > 4096 or '\\' in name or workspace._bad_name(entry.name):
                    raise ValueError(_INVALID)
                # Windows directory enumeration can omit link counts and IDs.
                # Get the full metadata without following reparse points.
                info = path.lstat()
                if getattr(info, 'st_reparse_tag', 0):
                    raise ValueError(_INVALID)
                if stat.S_ISDIR(info.st_mode):
                    stack.append(path)
                    continue
                history._regular(info)
                total += info.st_size
                if len(stamps) >= _FILES or info.st_size > workspace.MAX_FILE or total > _BYTES:
                    raise ValueError(_LIMIT)
                stamps[name] = history._stamp(path)
    if main.name not in stamps:
        raise ValueError(_CHANGED)
    return stamps


def _stream(path, out=None):
    """Hash and optionally copy one regular file with bounded memory."""
    history._check_path(path)
    before = history._stamp(path)
    flags = (os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
             | getattr(os, 'O_NONBLOCK', 0))
    digest, size = hashlib.sha256(), 0
    with os.fdopen(os.open(path, flags), 'rb') as source:
        opened = os.fstat(source.fileno())
        history._regular(opened)
        if not os.path.samestat(opened, path.lstat()):
            raise ValueError(_CHANGED)
        while chunk := source.read(256 * 1024):
            size += len(chunk)
            if size > workspace.MAX_FILE:
                raise ValueError(_LIMIT)
            digest.update(chunk)
            if out is not None:
                out.write(chunk)
    if history._stamp(path) != before:
        raise ValueError(_CHANGED)
    return [digest.hexdigest(), size]


def _capture(main, data):
    stamps = _scan(main)
    files = {name: _stream(workspace.location(main, name)) for name in stamps}
    if 'old' in data and 'file' in data:
        name = data['file']
        workspace.location(main, name)
        old = history._text(data['old'], workspace.MAX_TEXT, blank=True).encode('utf8')
        if files.get(name) != [history._digest(old), len(old)]:
            raise ValueError(_CHANGED)
    if _scan(main) != stamps:
        raise ValueError(_CHANGED)
    return files, stamps


def _copy(source, dest, expected):
    with dest.open('xb') as out:
        if _stream(source, out) != expected:
            raise ValueError(_INVALID)


def _publish(main, index, before, rows, stamps=None):
    """Publish verified content objects before atomically replacing the catalog."""
    _trim(rows)
    raw = _json(dict(snapshots=rows, checksum=history._digest(_json(rows))))
    if len(raw) > _INDEX:
        raise ValueError(_FULL)
    old, new = _objects(before), _objects(rows)
    created = []
    try:
        if stamps is not None:
            verified = set()
            for name, value in rows[0]['files'].items():
                digest = value[0]
                if digest in verified:
                    continue
                verified.add(digest)
                blob = index.parent / digest
                history._check_path(blob)
                if blob.exists():
                    if _stream(blob) != value:
                        raise ValueError(_INVALID)
                else:
                    with tempfile.NamedTemporaryFile(dir=index.parent, delete=False) as f:
                        stage = Path(f.name)
                        try:
                            if _stream(workspace.location(main, name), f) != value:
                                raise ValueError(_CHANGED)
                            f.close()
                            workspace.publish(stage, blob)
                            created.append(blob)
                        finally:
                            f.close()
                            stage.unlink(missing_ok=True)
            if _scan(main) != stamps:
                raise ValueError(_CHANGED)
        history._write(index, raw)
    except Exception:
        for path in created:
            with suppress(OSError):
                path.unlink(missing_ok=True)
        raise
    for digest in old.keys() - new.keys():
        path = index.parent / digest
        with suppress(OSError, ValueError):
            history._check_path(path)
            path.unlink(missing_ok=True)


def _record(files, title, data, automatic=False):
    return dict(key=secrets.token_hex(16), at=time.time_ns() // 1_000_000,
                author=history._author(data), title=title, automatic=automatic, files=files)


def _preview(main, target, current, stamps):
    files = target['files']
    token = history._digest(_json([str(main), target, current, stamps]))
    changes = []
    for name in sorted(files.keys() | current.keys()):
        if files.get(name) != current.get(name):
            kind = 'extra' if name not in files else 'restore' if name not in current else 'modify'
            changes.append(dict(file=name, kind=kind))
    return dict(token=token, changes=changes)


def _apply(main, plan, stamps):
    """All replacement and undo bytes are staged on the project filesystem."""
    if _scan(main) != stamps:
        raise ValueError(_CHANGED)
    done, directories = [], []
    jobs.invalidate(main)
    try:
        for name, kind, staged, undo in plan:
            dest = workspace.location(main, name)
            if history._stamp(dest) != stamps.get(name, ''):
                raise ValueError(_CHANGED)
            if kind == 'restore':
                for parent in reversed(dest.parents):
                    if main.parent in parent.parents and not parent.exists():
                        parent.mkdir()
                        directories.append(parent)
                workspace.location(main, name)
                workspace.publish(staged, dest)
                done.append((dest, None))
                staged.unlink(missing_ok=True)
            elif kind == 'extra':
                os.replace(dest, undo)
                done.append((dest, undo))
            else:
                os.replace(staged, dest)
                done.append((dest, undo))
    except Exception:
        # Try every undo, even if a concurrently moved directory has become
        # inaccessible. The already-published backup remains available.
        failed = False
        for dest, undo in reversed(done):
            try:
                history._check_path(dest)
                if undo is None:
                    dest.unlink()
                else:
                    os.replace(undo, dest)
            except (OSError, ValueError):
                failed = True
        for folder in reversed(directories):
            with suppress(OSError):
                folder.rmdir()
        if failed:
            raise ValueError('项目恢复中断，部分文件无法复原，请检查磁盘并使用回滚前的自动备份。')
        raise
    finally:
        jobs.invalidate(main)


def _restore(main, index, rows, target, current, stamps, preview, data):
    if data.get('token') != preview['token']:
        raise ValueError(_CHANGED)
    prune = data.get('prune') is True
    changes = [c for c in preview['changes'] if c['kind'] != 'extra' or prune]
    if not changes:
        raise ValueError('没有需要回滚的文件。')
    # Keeping later additions must not put the merged project beyond the
    # capture limit and thereby make a follow-up undo impossible.
    if not prune:
        merged = {**current, **target['files']}
        if len(merged) > _FILES or sum(size for _, size in merged.values()) > _BYTES:
            raise ValueError('保留新增文件后项目将超过快照上限。请先另存新增文件。')
    backup = _record(current, '回滚前 · ' + target['title'][:72], data, True)
    with tempfile.TemporaryDirectory(dir=index.parent) as temp:
        work = Path(temp)
        plan = []
        for i, change in enumerate(changes):
            name, kind = change['file'], change['kind']
            dest = workspace.location(main, name)
            staged, undo = work / f'new-{i}', work / f'old-{i}'
            if kind != 'extra':
                value = target['files'][name]
                _copy(index.parent / value[0], staged, value)
                if kind == 'modify':
                    _copy(dest, undo, current[name])
                    mode = stat.S_IMODE(dest.lstat().st_mode) & 0o777
                    undo.chmod(mode)
                    staged.chmod(mode)
                else:
                    staged.chmod(0o600)
            plan.append((name, kind, staged, undo))
        # Never touch a working file until the whole backup can be restored.
        _publish(main, index, rows, [backup, *rows], stamps)
        _apply(main, plan, stamps)
    return dict(backup=_row(backup))


def action(main, data):
    """The server supplies main and holds its workspace lock throughout."""
    if (not isinstance(data, dict) or not isinstance(main, Path)
            or not isinstance(data.get('op'), str) or data['op'] not in OPS):
        raise ValueError('无效项目版本请求。')
    op = data['op']
    workspace.location(main, main.name)
    root = main.parent / history.FOLDER
    # Multiple TeX entry points may live in one directory, each with its own output.
    folder = root / ('snapshots-' + history._digest(main.name.encode())[:16])
    index = folder / 'index.json'
    history._check_path(root)
    history._check_path(folder)
    if op == 'projectHistory' and not folder.exists():
        return []
    with history._locked(root):
        history._check_path(folder)
        folder.mkdir(mode=0o700, exist_ok=True)
        rows = _load(index, main)
        if op == 'projectHistory':
            return [_row(r) for r in rows]
        if op == 'projectCheckpoint':
            title = history._title(data)
            files, stamps = _capture(main, data)
            record = _record(files, title, data)
            _publish(main, index, rows, [record, *rows], stamps)
            return _row(record)
        target = history._find(rows, data)
        if op == 'projectDelete':
            _publish(main, index, rows, [r for r in rows if r is not target])
            return True
        files, stamps = _capture(main, data)
        preview = _preview(main, target, files, stamps)
        if op == 'projectPreview':
            return preview
        return _restore(main, index, rows, target, files, stamps, preview, data)
