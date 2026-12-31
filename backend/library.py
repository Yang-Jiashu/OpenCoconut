"""Local project catalogue and non-ZIP imports for OpenCoconut."""
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

from . import package, paths, workspace

BASE = paths.BASE
TEMPLATES = BASE / 'templates'
_UPLOADS = {}
_LOCK = threading.Lock()
_CATALOG_LOCK = threading.Lock()


def _title(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise ValueError('项目名称应为 1 到 120 个字符')
    if any(ord(c) < 32 for c in value):
        raise ValueError('名称中不能包含控制字符')
    return value.strip()


def _valid(main):
    try:
        return (main.is_absolute() and main.suffix.lower() == '.tex'
                and main.parent != BASE and not main.name.startswith('.')
                and main.resolve(strict=True) == main
                and workspace.editable(main))
    except (OSError, RuntimeError):
        return False


def _record(entries, main, root, opened):
    for key, entry in entries.items():
        if Path(entry['path']) == main:
            if opened:
                entry['opened'] = opened
            return key
    return _insert(entries, main, root, opened)


def _insert(entries, main, root, opened):
    key = secrets.token_hex(16)
    entries[key] = dict(path=str(main), root=str(root), title=root.name, opened=opened,
                        pinned=False, archived=False)
    return key


def _migrate(entries, last):
    try:
        state = json.loads(last.read_text(encoding='utf8'))
        main = Path(state['main'])
        root = Path(state.get('root', main.parent))
        if _valid(main):
            if root not in main.parents or root.parent not in paths.project_dirs():
                root = main.parent
            _record(entries, main, root, last.stat().st_mtime_ns // 1_000_000)
    except (OSError, ValueError, TypeError, KeyError):
        pass


@contextmanager
def _locked(filename):
    # Multiple launcher windows can edit the catalogue in separate processes.
    # A distinct lock file stays valid while projects.json is replaced.
    with _CATALOG_LOCK, filename.open('a+b') as lock:
        if os.name == 'nt':
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield


@contextmanager
def _catalogue():
    state = paths.state_dir()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    filename = state / 'projects.json'
    with _locked(state/'projects.lock'):
        before = filename.read_text(encoding='utf8') if filename.exists() else ''
        entries = json.loads(before) if before else {}
        if not before:
            _migrate(entries, state/'last.json')
        # If both installations have a catalogue, expose legacy records
        # (including external Git projects) without rewriting either index.
        legacy = paths.state_dirs()[1]
        inherited = {}
        if state != legacy and (legacy/'projects.json').is_file():
            try:
                old = json.loads((legacy/'projects.json').read_text(encoding='utf8'))
                known = {entry['path'] for entry in entries.values()}
                inherited = {key: entry for key, entry in old.items()
                             if key not in entries and entry['path'] not in known}
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                pass
            entries.update({key: entry.copy() for key, entry in inherited.items()})
        yield entries
        changed = {key: entry for key, entry in entries.items() if entry != inherited.get(key)}
        encoded = json.dumps(changed, ensure_ascii=False)
        if encoded != before:
            with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=state, delete=False) as tmp:
                try:
                    tmp.write(encoded)
                    tmp.close()
                    os.replace(tmp.name, filename)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)


def _summary(key, entry):
    main = Path(entry['path'])
    valid = _valid(main)
    try:
        modified = max(main.stat().st_mtime_ns, main.parent.stat().st_mtime_ns) if valid else 0
    except OSError:
        valid, modified = False, 0
    return dict(id=key, title=entry['title'], main=main.name, pinned=entry['pinned'],
                archived=entry['archived'], opened=entry['opened'],
                modified=modified // 1_000_000, missing=not valid)


def _files(root, *, tex_only=False):
    for folder, dirs, names in os.walk(root):
        folder = Path(folder)
        dirs[:] = [d for d in dirs if not package._hidden(d) and not workspace.is_link(folder/d)]
        for name in names:
            if tex_only and not name.lower().endswith('.tex'):
                continue
            path = folder/name
            if not package._hidden(name) and not path.is_symlink() and path.is_file():
                yield path


def _detect(root):
    files = list(_files(root, tex_only=True))
    if not files:
        raise ValueError('项目中没有找到 .tex 文件')
    return package._main_file(files)


def list_projects():
    """Only walk new directories. A known entry keeps its metadata if temporarily offline."""
    with _catalogue() as entries:
        known = {Path(e['root']) for e in entries.values()}
        indexed = None
        for home in paths.project_dirs():
            if not home.is_dir() or workspace.is_link(home):
                continue
            for root in home.iterdir():
                if (root in known or package._hidden(root.name)
                        or workspace.is_link(root) or not root.is_dir()):
                    continue
                try:
                    main = _detect(root)
                except (ValueError, OSError):
                    continue
                # A file chosen manually can already be registered under a
                # nested root. Index once per discovery pass, never per folder.
                if indexed is None:
                    indexed = {Path(e['path']) for e in entries.values()}
                if main not in indexed:
                    _insert(entries, main, root, 0)
                    indexed.add(main)
        result = [_summary(key, value) for key, value in entries.items()]
    return sorted(result, key=lambda p: (p['archived'], not p['pinned'], -p['opened'], -p['modified']))


def register(main: Path):
    """Register a validated, locally selected entry point or mark it recently opened."""
    if not _valid(main):
        raise ValueError('项目主文件不存在或无法读取')
    with _catalogue() as entries:
        root = package.project_root(main)
        key = _record(entries, main, root, time.time_ns() // 1_000_000)
        # The native file picker may select a previously imported nested main file.
        saved = Path(entries[key]['root'])
        if saved.parent in paths.project_dirs() and saved in main.parents:
            package._import_roots[main] = saved
        return _summary(key, entries[key])


def _lookup(entries, key):
    if not isinstance(key, str) or key not in entries:
        raise ValueError('找不到该项目')
    return entries[key]


def resolve_project(key):
    with _catalogue() as entries:
        entry = _lookup(entries, key)
        main, root = Path(entry['path']), Path(entry['root'])
        if not _valid(main):
            raise ValueError('主文件已移动或无法读取，请重新打开主文件')
        if root.parent in paths.project_dirs() and root in main.parents:
            package._import_roots[main] = root
        return main


def update_project(key, changes):
    """Only catalogue metadata may change, never the files or their paths."""
    if not isinstance(changes, dict) or set(changes) - {'title', 'pinned', 'archived'}:
        raise ValueError('无效的项目设置')
    with _catalogue() as entries:
        entry = _lookup(entries, key)
        for name, value in changes.items():
            if name == 'title':
                value = _title(value)
            elif not isinstance(value, bool):
                raise ValueError('无效的项目状态')
            entry[name] = value
        return _summary(key, entry)


def _stage():
    parent = paths.projects_dir()
    parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if parent.is_symlink() or parent.resolve() != parent:
        raise ValueError('项目目录不能是符号链接')
    return tempfile.TemporaryDirectory(prefix='.import-', dir=parent)


def _publish_directory(root, stem):
    if os.name == 'nt':
        # Windows rename is exclusive even for an empty destination directory.
        # Let the rename reserve the name instead of first creating a directory.
        for index in range(1, 10001):
            dest = root.parent / (stem if index == 1 else f'{stem} ({index})')
            try:
                root.rename(dest)
                return dest
            except OSError:
                # Existing directories can also report Windows access denied.
                if not dest.exists() and not dest.is_symlink():
                    raise
        raise ValueError('同名项目过多，请更改项目名')
    dest = package._destination(stem)
    try:
        root.rename(dest)  # POSIX can replace the empty directory we reserved.
    except Exception:
        dest.rmdir()
        raise
    return dest


def _publish(root, title):
    # Validation happens before any visible project folder is created.
    main = _detect(root)
    try:
        main.read_text(encoding='utf8')
    except UnicodeDecodeError as exc:
        raise ValueError('请先将主文件转换为 UTF-8 再导入') from exc
    rel = main.relative_to(root)
    stem = paths.safe_stem(title)
    dest = _publish_directory(root, stem)
    main = dest / rel
    package._import_roots[main] = dest
    if stem != title:
        # Keep the display title even if it would make an invalid folder name.
        with _catalogue() as entries:
            key = _record(entries, main, dest, 0)
            entries[key]['title'] = title + dest.name[len(stem):]
    return main


def create_project(slug, title):
    if not isinstance(slug, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', slug):
        raise ValueError('无效的模板名称')
    folder = TEMPLATES / slug
    if not folder.is_dir() or folder.resolve() != folder or not _valid(folder/'main.tex'):
        raise ValueError('模板不存在或缺少 main.tex')
    with _stage() as temp:
        stage = Path(temp)
        for path in _files(folder):
            target = stage/path.relative_to(folder)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        return _publish(stage, _title(title))


def import_tex(filename, stream, size):
    name = Path(filename)
    if name.name != filename or name.suffix.lower() != '.tex' or not 0 < size <= workspace.MAX_TEXT:
        raise ValueError('请选择 8 MiB 以内的非空 .tex 文件')
    with _stage() as temp:
        root = Path(temp)
        workspace.upload(root/'main.tex', filename, stream, size)
        return _publish(root, _title(name.stem))


def begin_folder(title):
    title = _title(title)
    with _LOCK:
        now = time.monotonic()
        for key in list(_UPLOADS):
            if now - _UPLOADS[key]['last'] > 3600:
                _UPLOADS.pop(key)['stage'].cleanup()
        token = secrets.token_hex(16)
        _UPLOADS[token] = dict(stage=_stage(), title=title, count=0, total=0, last=now)
        return token


def upload_folder(token, relative, stream, size):
    """One browser-selected file at a time, relative to the selected directory."""
    with _LOCK:
        item = _lookup(_UPLOADS, token)
        if item['count'] >= package.MAX_ENTRIES or item['total'] + size > package.MAX_EXPANDED_BYTES:
            raise ValueError('项目不能超过 1 GiB 或 10000 个文件')
        if ':' in relative or len(Path(relative).parts) > 64:
            raise ValueError('无效的文件路径')
        workspace.upload(Path(item['stage'].name)/'main.tex', relative, stream, size)
        item['count'] += 1
        item['total'] += size
        item['last'] = time.monotonic()
        return True


def finish_folder(token):
    with _LOCK:
        item = _lookup(_UPLOADS, token)
        del _UPLOADS[token]
    with item['stage'] as temp:
        return _publish(Path(temp), item['title'])


def cancel_folder(token):
    with _LOCK:
        item = _UPLOADS.pop(token, None)
    if item:
        item['stage'].cleanup()
    return True
