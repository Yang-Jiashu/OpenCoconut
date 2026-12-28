"""Local project operations. Only named, non-hidden paths below the main file."""
import json
import os
import re
import secrets
import tempfile
from pathlib import Path

TEXT = set(('.tex .bib .cls .sty .bst .bbx .cbx .lbx .clo .cfg .def .fd .dtx .ins .ltx '
            '.tikz .pgf .txt .md .csv .tsv .dat .json .yaml .yml .xml .toml .svg .eps '
            '.py .r .sh .lua .asy .m .c .cpp .h .jl .rs .java .js .css .html').split())
MAX_TEXT = 8 * 1024 * 1024
MAX_FILE = 256 * 1024 * 1024
TRASH = '.openoverleaf-trash'


def location(main, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or any(
            not part or part.startswith('.') or any(ord(c) < 32 for c in part)
            for part in relative.split('/')):
        raise ValueError('请使用项目内的相对路径，不能包含隐藏文件或上级目录')
    path = main.parent / relative
    if path.resolve() != path:
        raise ValueError('拒绝访问符号链接')
    return path


def editable(path):
    return path.is_file() and path.suffix.lower() in TEXT and path.stat().st_size <= MAX_TEXT


def tree(main):
    root = main.parent
    files, dirs, text = [], [], []
    for current, children, names in os.walk(root):
        folder = Path(current)
        children[:] = [d for d in children if not d.startswith('.') and not (folder/d).is_symlink()]
        dirs.extend((folder/d).relative_to(root).as_posix() for d in children)
        for name in names:
            p = folder/name
            if name.startswith('.') or p.is_symlink() or not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            files.append(rel)
            if editable(p):
                text.append(rel)
    trash = []
    bin_dir = root / TRASH
    if bin_dir.is_dir() and not bin_dir.is_symlink():
        for entry in sorted(bin_dir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink() or not (entry/'data').exists():
                continue
            try:
                info = entry/'info.json'
                if not info.is_symlink() and info.stat().st_size < 16384:
                    trash.append(dict(id=entry.name, path=json.loads(info.read_text())['path']))
            except (OSError, ValueError, KeyError, TypeError):
                continue
    return dict(files=sorted(files), dirs=sorted(dirs), editable=sorted(text), trash=trash)


def new_path(main, relative):
    path = location(main, relative)
    if path.exists():
        raise ValueError(f'{relative} 已存在，请换一个名称')
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def upload(main, relative, stream, size):
    if not 0 <= size <= MAX_FILE:
        raise ValueError('单个文件不能超过 256 MiB')
    dest = new_path(main, relative)
    with tempfile.NamedTemporaryFile(dir=dest.parent, prefix='.upload-') as tmp:
        while size:
            chunk = stream.read(min(size, 256 * 1024))
            if not chunk:
                raise ValueError('上传中断，请重试')
            tmp.write(chunk)
            size -= len(chunk)
        tmp.flush()
        os.link(tmp.name, dest)
    return relative


def manage(main, data):
    action = data['action']
    bin_dir = main.parent / TRASH
    if bin_dir.is_symlink():
        raise ValueError('无法访问回收站')
    if action == 'restore':
        key = data['trashId']
        if not re.fullmatch('[0-9a-f]{32}', key):
            raise ValueError('无效的回收站条目')
        entry = bin_dir / key
        info = entry/'info.json'
        item = entry/'data'
        if any(p.is_symlink() for p in [entry, info, item]) or not item.exists():
            raise ValueError('该条目已移除')
        dest = new_path(main, json.loads(info.read_text())['path'])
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
            if path in location(main, data['to']).parents:
                raise ValueError('不能将目录移入自身')
            path.rename(new_path(main, data['to']))
        elif action == 'trash':
            entry = bin_dir / secrets.token_hex(16)
            entry.mkdir(parents=True, mode=0o700)
            (entry/'info.json').write_text(json.dumps({'path': relative}, ensure_ascii=False))
            path.rename(entry/'data')
        else:
            raise ValueError('未知文件操作')
    return True
