"""Local ZIP import and export for complete project directories."""

import os
import re
import shutil
import stat
import tempfile
import zipfile
import zlib
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import BinaryIO

from workspace import MAX_TEXT, location, is_link, _bad_name
from paths import projects_dir, safe_stem


MAX_ZIP_BYTES = 256 * 1024 * 1024
MAX_EXPANDED_BYTES = 1024 ** 3
MAX_ENTRIES = 10_000
_CHUNK = 256 * 1024
_import_roots = {}


def project_root(main: Path) -> Path:
    """Keep siblings of a nested entry point when exporting an imported ZIP."""
    return _import_roots.get(main, main.parent)


def _hidden(name):
    return name.startswith('.') or name == '__MACOSX'


def _entries(archive, strip_root=True):
    if len(archive.infolist()) > MAX_ENTRIES:
        raise ValueError('ZIP 文件条目过多')
    result = []
    total = 0
    for info in archive.infolist():
        name = info.orig_filename
        parts = Path(name).parts
        kind = stat.S_IFMT(info.external_attr >> 16)
        if not parts and info.is_dir():
            continue  # A ./ directory entry in a command-line ZIP.
        if (not parts or name.startswith('/') or '\\' in name or ':' in name
                or any(ord(c) < 32 for c in name)
                or '..' in parts or len(parts) > 64
                or kind not in (0, stat.S_IFREG, stat.S_IFDIR)):
            raise ValueError('ZIP 中包含不安全的路径、链接或特殊文件')
        if any(map(_hidden, parts)):
            continue
        if any(_bad_name(part) for part in parts):
            raise ValueError('ZIP 中包含当前系统不支持的文件名')
        if info.flag_bits & 1 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError('请使用未加密的标准 ZIP 压缩格式')
        total += info.file_size
        if total > MAX_EXPANDED_BYTES:
            raise ValueError('ZIP 解压后超过 1 GiB')
        result.append((Path(name), info))
    if not result:
        raise ValueError('ZIP 中没有可导入的文件')
    if not strip_root:
        return result
    common = Path(os.path.commonpath([p if i.is_dir() else p.parent for p, i in result]))
    return [(path.relative_to(common), info) for path, info in result if path != common]


def _main_file(files):
    candidates = sorted((p for p in files if p.suffix.lower() == '.tex'),
                        key=lambda p: (p.name.lower() != 'main.tex', len(p.parts), str(p)))
    if not candidates:
        raise ValueError('ZIP 中未找到 .tex 文件')
    candidates = [p for p in candidates if p.stat().st_size <= MAX_TEXT]
    if not candidates:
        raise ValueError('ZIP 中的主文件超过 8 MiB')
    for path in candidates:
        with path.open('rb') as f:
            header = f.read(64 * 1024)
        if re.search(rb'\\document(?:class|style)\b', re.sub(rb'%[^\n]*', b'', header)):
            return path
    return candidates[0]


def _destination(stem):
    stem = safe_stem(stem)
    parent = projects_dir()
    parent.mkdir(mode=0o700, exist_ok=True)
    if is_link(parent) or parent.resolve() != parent:
        raise ValueError('项目目录不能是符号链接')
    for i in range(1, 10001):
        dest = parent / (stem if i == 1 else f'{stem} ({i})')
        try:
            dest.mkdir(mode=0o700)
            return dest.resolve()
        except FileExistsError:
            continue
    raise ValueError('同名项目过多，请更改 ZIP 文件名')


def _write_entries(archive, entries, dest):
    files = []
    for rel, info in entries:
        path = dest / rel
        if info.is_dir():
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        # Never apply archived permissions, executable bits or link attributes.
        with archive.open(info) as source, path.open('xb') as output:
            shutil.copyfileobj(source, output, length=_CHUNK)
            if output.tell() != info.file_size:
                raise ValueError('ZIP 中的文件长度不正确')
        files.append(path)
    return files


@contextmanager
def _open_zip(filename, stream, size):
    if not 0 < size <= MAX_ZIP_BYTES:
        raise ValueError('请上传非空 ZIP，大小不超过 256 MiB')
    name = Path(filename)
    if (name.name != filename or name.suffix.lower() != '.zip'
            or any(ch in filename for ch in '\\:\0')):
        raise ValueError('请选择 ZIP 文件')
    stem = name.stem[:60].strip('. ') or 'Project'
    with tempfile.TemporaryFile() as body:
        while size:
            data = stream.read(min(_CHUNK, size))
            if not data:
                raise ValueError('ZIP 上传中断，请重试')
            body.write(data)
            size -= len(data)
        try:
            with zipfile.ZipFile(body) as archive:
                yield archive, stem
        except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as exc:
            raise ValueError('ZIP 已损坏或压缩方式不支持') from exc
        except (FileExistsError, NotADirectoryError) as exc:
            raise ValueError('ZIP 中存在重名文件或路径冲突') from exc


def import_zip(filename: str, stream: BinaryIO, size: int) -> Path:
    """Read exactly one bounded request body and return the extracted main file."""
    with _open_zip(filename, stream, size) as (archive, stem):
        entries = _entries(archive)
        dest = _destination(stem)
        try:
            main = _main_file(_write_entries(archive, entries, dest))
            _import_roots[main] = dest
            return main
        except Exception:
            shutil.rmtree(dest)
            raise


def add_bundle(main: Path, folder: str, filename: str, stream: BinaryIO, size: int) -> list[str]:
    """Add dependencies as-is, retaining top-level paths such as fig/."""
    root = main.parent
    target = root if folder == '' else location(main, folder)
    with _open_zip(filename, stream, size) as (archive, _):
        entries = _entries(archive, strip_root=False)
        if not any(not info.is_dir() for _, info in entries):
            raise ValueError('ZIP 中没有可导入的文件')
        for rel, info in entries:
            name = (target / rel).relative_to(root).as_posix()
            path = location(main, name)
            if path.exists() and not (info.is_dir() and path.is_dir()):
                raise ValueError(f'{name} 已存在，未导入任何文件')

        # Stage on the same volume so publishing each file is atomic and never
        # replaces a concurrent edit. Keep source links for safe rollback.
        with tempfile.TemporaryDirectory(prefix='.bundle-', dir=root) as tmp:
            stage = Path(tmp)
            files = _write_entries(archive, entries, stage)
            installed, created = [], []
            try:
                for source in files:
                    dest = target / source.relative_to(stage)
                    parent = root
                    for part in dest.parent.relative_to(root).parts:
                        parent = parent / part
                        if is_link(parent):
                            raise ValueError('拒绝访问符号链接')
                        if not parent.is_dir():
                            parent.mkdir()
                            created.append(parent)
                    os.link(source, dest)
                    installed.append((source, dest))
            except Exception:
                for source, dest in installed:
                    with suppress(FileNotFoundError):
                        if source.samefile(dest):
                            dest.unlink()
                for path in reversed(created):
                    with suppress(OSError):
                        path.rmdir()  # Keep directories with unrelated edits.
                raise
            return sorted(dest.relative_to(root).as_posix() for _, dest in installed)


def export_zip(main: Path) -> Path:
    """Archive visible regular files. Caller removes the ZIP after streaming."""
    root = project_root(main)
    if not main.is_file() or main.is_symlink() or root.resolve() != root:
        raise ValueError('项目路径已变化')
    with tempfile.NamedTemporaryFile(suffix='.zip', delete=False) as tmp:
        out = Path(tmp.name)
    try:
        remaining = MAX_EXPANDED_BYTES
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
            for folder, dirs, names in os.walk(root):
                dirs[:] = sorted(n for n in dirs if not _hidden(n) and not is_link(Path(folder) / n))
                if folder != str(root) and not dirs and not names:
                    if len(archive.filelist) >= MAX_ENTRIES:
                        raise ValueError('项目超过 10000 个文件')
                    archive.write(folder, Path(folder).relative_to(root))
                for name in sorted(names):
                    path = Path(folder) / name
                    if _hidden(name) or path == out or not stat.S_ISREG(path.lstat().st_mode):
                        continue
                    remaining -= path.stat().st_size
                    if remaining < 0 or len(archive.filelist) >= MAX_ENTRIES:
                        raise ValueError('项目超过 1 GiB 或 10000 个文件')
                    archive.write(path, path.relative_to(root))
        return out
    except Exception:
        out.unlink(missing_ok=True)
        raise
