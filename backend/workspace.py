"""Local project operations. Only named, non-hidden paths below the main file."""
import json
import os
import re
import secrets
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path

TEXT = set(('.tex .bib .bbl .cls .sty .bst .bbx .cbx .lbx .clo .cfg .def .fd .dtx .ins .ltx '
            '.tikz .pgf .txt .md .csv .tsv .dat .json .yaml .yml .xml .toml .svg .eps '
            '.py .r .sh .lua .asy .m .c .cpp .h .jl .rs .java .js .css .html').split())
MAX_TEXT = 8 * 1024 * 1024
MAX_FILE = 256 * 1024 * 1024
TRASH = '.opencoconut-trash'
_LEGACY_TRASH = '.openoverleaf-trash'
WINDOWS_DEVICE = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³]) *(?:\.|$)', re.I)


def is_link(path):
    """Include directory junctions, which os.walk may descend into on Windows."""
    if path.is_symlink():
        return True
    if os.name != 'nt':
        return False
    try:
        return getattr(path.lstat(), 'st_reparse_tag', 0) == stat.IO_REPARSE_TAG_MOUNT_POINT
    except FileNotFoundError:
        return False


def _bad_name(part, windows=os.name == 'nt'):
    if not part or part.startswith('.') or ':' in part or any(ord(c) < 32 for c in part):
        return True
    # Reject Win32 aliases, reserved devices and alternate streams.
    return windows and (part.endswith((' ', '.')) or WINDOWS_DEVICE.match(part)
                        or any(c in part for c in '<>"|?*'))


def location(main, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or any(
            _bad_name(part) for part in relative.split('/')):
        raise ValueError('请使用项目内的相对路径，不能包含隐藏文件或上级目录')
    path = main.parent / relative
    if path.resolve() != path or is_link(path):
        raise ValueError('拒绝访问符号链接')
    return path


def editable(path):
    return path.is_file() and path.suffix.lower() in TEXT and path.stat().st_size <= MAX_TEXT


def tree(main):
    root = main.parent
    files, dirs, text = [], [], []
    # Retain DirEntry's cached type information. Asset-heavy projects need
    # file sizes only for potential editor inputs, never for every image.
    pending = [(root, '')]
    while pending:
        folder, prefix = pending.pop()
        try:
            # A queued directory may have been replaced since its parent
            # was enumerated. Recheck links before descending, as os.walk does.
            if is_link(Path(folder)):
                continue
            with os.scandir(folder) as entries:
                for entry in entries:
                    name = entry.name
                    if name.startswith('.'):
                        continue
                    try:
                        if entry.is_symlink() or (os.name == 'nt' and is_link(Path(entry.path))):
                            continue
                        rel = prefix + name
                        if entry.is_dir(follow_symlinks=False):
                            dirs.append(rel)
                            pending.append((entry.path, rel + '/'))
                        elif entry.is_file(follow_symlinks=False):
                            files.append(rel)
                            if (os.path.splitext(name)[1].lower() in TEXT and
                                    entry.stat(follow_symlinks=False).st_size <= MAX_TEXT):
                                text.append(rel)
                    except OSError:
                        continue  # A file may disappear during a refresh.
        except OSError:
            continue
    trash = []
    for bin_dir in (root / TRASH, root / _LEGACY_TRASH):
        if not bin_dir.is_dir() or is_link(bin_dir):
            continue
        for entry in sorted(bin_dir.iterdir(), key=lambda p: p.name):
            if is_link(entry) or is_link(entry/'data') or not (entry/'data').exists():
                continue
            try:
                info = entry/'info.json'
                if not is_link(info) and info.stat().st_size < 16384:
                    trash.append(dict(id=entry.name, path=json.loads(info.read_text(encoding='utf-8'))['path']))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return dict(files=sorted(files), dirs=sorted(dirs), editable=sorted(text), trash=trash)


def new_path(main, relative):
    path = location(main, relative)
    if path.exists():
        raise ValueError(f'{relative} 已存在，请换一个名称')
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_upload(output, stream, size, signature):
    while size:
        chunk = stream.read(min(size, 256 * 1024))
        if not chunk:
            raise ValueError('上传中断，请重试')
        output.write(chunk)
        size -= len(chunk)
    if signature:
        output.seek(0)
        if output.read(len(signature)) != signature:
            raise ValueError('文件内容与扩展名不匹配')


def publish(staged, dest):
    """Publish a closed staging file atomically without replacing any user file."""
    if os.name == 'nt':
        # Unlike POSIX rename, Windows rename fails when the destination exists.
        staged.rename(dest)
    else:
        os.link(staged, dest)


_DIR_FD = (hasattr(os, 'O_DIRECTORY') and hasattr(os, 'O_NOFOLLOW')
           and {os.open, os.link, os.unlink} <= os.supports_dir_fd)


@contextmanager
def staged_upload(folder, stream, size, signature=b''):
    """Stage bytes once and allow retrying a publication under a different leaf name."""
    if is_link(folder) or folder.resolve() != folder:
        raise ValueError('拒绝访问符号链接')
    if not _DIR_FD:
        # Windows may forbid rename/link of an open temporary file. The staging
        # directory is inside the target folder so publication never crosses volumes.
        with tempfile.TemporaryDirectory(dir=folder, prefix='.upload-') as temp:
            staged = Path(temp)/'data'
            with staged.open('x+b') as output:
                _write_upload(output, stream, size, signature)
            if is_link(folder) or folder.resolve() != folder:
                raise ValueError('上传期间目录发生变更')
            yield lambda name: publish(staged, folder/name)
        return
    # Pin the parent directory on platforms supporting descriptor-relative I/O.
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        temp = '.upload-' + secrets.token_hex(16)
        fd = os.open(temp, os.O_CREAT | os.O_RDWR | os.O_EXCL, 0o600, dir_fd=directory)
        try:
            with os.fdopen(fd, 'w+b') as output:
                _write_upload(output, stream, size, signature)
            yield lambda name: os.link(temp, name, src_dir_fd=directory, dst_dir_fd=directory)
        finally:
            os.unlink(temp, dir_fd=directory)
    finally:
        os.close(directory)


def upload(main, relative, stream, size):
    if not 0 <= size <= MAX_FILE:
        raise ValueError('单个文件不能超过 256 MiB')
    dest = new_path(main, relative)
    with staged_upload(dest.parent, stream, size) as commit:
        commit(dest.name)
    return relative


def manage(main, data):
    action = data['action']
    bin_dir = main.parent / TRASH
    if is_link(bin_dir):
        raise ValueError('无法访问回收站')
    if action == 'restore':
        key = data['trashId']
        if not re.fullmatch('[0-9a-f]{32}', key):
            raise ValueError('无效的回收站条目')
        entry = bin_dir / key
        if not entry.exists():
            legacy = main.parent / _LEGACY_TRASH
            if is_link(legacy):
                raise ValueError('无法访问回收站')
            entry = legacy / key
        info = entry/'info.json'
        item = entry/'data'
        if any(is_link(p) for p in [entry, info, item]) or not item.exists():
            raise ValueError('该条目已移除')
        dest = new_path(main, json.loads(info.read_text(encoding='utf-8'))['path'])
        item.rename(dest)
        info.unlink()
        entry.rmdir()
        return True
    relative = data['path']
    if action == 'create':
        path = new_path(main, relative)
        if path.suffix.lower() not in TEXT:
            raise ValueError('请使用 .tex、.bib、.sty、.txt 等文本扩展名')
        path.touch(exist_ok=False)
    elif action == 'mkdir':
        new_path(main, relative).mkdir()
    else:
        path = location(main, relative)
        if not path.exists() or path.samefile(main):
            raise ValueError('文件不存在或为当前主文件')
        if action == 'rename':
            from . import history
            destination = location(main, data['to'])
            if path in destination.parents:
                raise ValueError('不能将目录移入自身')
            history.rename(main, path, destination)
        elif action == 'trash':
            entry = bin_dir / secrets.token_hex(16)
            entry.mkdir(parents=True, mode=0o700)
            (entry/'info.json').write_text(json.dumps({'path': relative}, ensure_ascii=False), encoding='utf-8')
            path.rename(entry/'data')
        else:
            raise ValueError('未知文件操作')
    return True
