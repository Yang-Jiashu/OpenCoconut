"""Local ZIP and gzip-compressed tar import, and ZIP export."""

import gzip
import io
import os
import re
import shutil
import stat
import tarfile
import tempfile
import zipfile
import zlib
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import BinaryIO

from .workspace import MAX_TEXT, location, is_link, _bad_name
from .paths import projects_dir, safe_stem


MAX_ZIP_BYTES = 256 * 1024 * 1024
MAX_EXPANDED_BYTES = 1024 ** 3
MAX_ENTRIES = 10_000
_MAX_TAR_OVERHEAD = 32 * 1024 * 1024
_MAX_TAR_HEADER = 64 * 1024
_CHUNK = 256 * 1024
_import_roots = {}


def project_root(main: Path) -> Path:
    """Keep siblings of a nested entry point when exporting an imported ZIP."""
    return _import_roots.get(main, main.parent)


def _hidden(name):
    return name.startswith('.') or name == '__MACOSX'


def _directory(info):
    return info.isdir() if isinstance(info, tarfile.TarInfo) else info.is_dir()


def _entries(archive, strip_root=True):
    tar = isinstance(archive, tarfile.TarFile)
    result = []
    total = 0
    for index, info in enumerate(archive if tar else archive.infolist(), 1):
        if index > MAX_ENTRIES:
            raise ValueError('压缩包文件条目过多')
        if tar:
            archive.fileobj.header_left = _MAX_TAR_HEADER
            name, directory, size = info.name, info.isdir(), info.size
            # tarfile copies global PAX metadata onto every entry. The resolved
            # path and size suffice, so do not retain thousands of copies.
            info.pax_headers = {}
            if (info.type not in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE)
                    or info.issparse() or size < 0 or (directory and size)):
                raise ValueError('TAR 中包含链接、特殊文件或无效长度')
        else:
            name, directory, size = info.orig_filename, info.is_dir(), info.file_size
            if stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise ValueError('ZIP 中包含链接或特殊文件')
        path = Path(name)
        parts = path.parts
        if not parts and directory and (not tar or name in ('.', './')):
            continue
        if (not parts or name.startswith('/') or '\\' in name or ':' in name
                or any(ord(c) < 32 for c in name) or '..' in parts or len(parts) > 64):
            raise ValueError('压缩包中包含不安全的路径')
        hidden = any(map(_hidden, parts))
        if not hidden or tar:
            total += size
            if total > MAX_EXPANDED_BYTES:
                raise ValueError('压缩包解压后超过 1 GiB')
        if hidden:
            continue
        if any(_bad_name(part) for part in parts):
            raise ValueError('压缩包中包含当前系统不支持的文件名')
        if not tar and (info.flag_bits & 1 or info.compress_type not in (
                zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError('请使用未加密的标准 ZIP 压缩格式')
        result.append((path, info))
    if not result:
        raise ValueError('压缩包中没有可导入的文件')
    if not strip_root:
        return result
    parents = [p if _directory(i) else p.parent for p, i in result]
    common = Path(os.path.commonpath(parents))
    return [(path.relative_to(common), info) for path, info in result if path != common]


def _main_file(files):
    candidates = sorted((p for p in files if p.suffix.lower() == '.tex'),
                        key=lambda p: (p.name.lower() != 'main.tex', len(p.parts), str(p)))
    if not candidates:
        raise ValueError('项目中未找到 .tex 文件')
    candidates = [p for p in candidates if p.stat().st_size <= MAX_TEXT]
    if not candidates:
        raise ValueError('项目中的主文件超过 8 MiB')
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
    raise ValueError('同名项目过多，请更改压缩包名称')


def _write_entries(archive, entries, dest):
    tar = isinstance(archive, tarfile.TarFile)
    open_member = archive.extractfile if tar else archive.open
    files = []
    for rel, info in entries:
        path = dest / rel
        if _directory(info):
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        # Never apply archived permissions, executable bits or link attributes.
        with open_member(info) as source, path.open('xb') as output:
            shutil.copyfileobj(source, output, length=_CHUNK)
            if output.tell() != (info.size if tar else info.file_size):
                raise ValueError('压缩包中的文件长度不正确')
        files.append(path)
    return files


class _TarReader(io.BufferedReader):
    """Bound TAR metadata before tarfile interprets PAX, GNU names or sparse maps."""
    header_left = _MAX_TAR_HEADER
    metadata_left = _MAX_TAR_OVERHEAD

    def read(self, size=-1):
        if self.header_left is not None:
            if not 0 <= size <= min(self.header_left, self.metadata_left):
                raise ValueError('TAR 文件头或扩展信息过大')
            self.header_left -= size
            self.metadata_left -= size
        return super().read(size)


@contextmanager
def _open_tar(body):
    # Inflate once in chunks. This also verifies the gzip CRC and bounds data
    # skipped by tarfile, including hidden entries, headers and trailing padding.
    with tempfile.TemporaryFile(buffering=0) as raw:
        with gzip.GzipFile(fileobj=body, mode='rb') as source:
            while chunk := source.read(_CHUNK):
                if raw.tell() + len(chunk) > MAX_EXPANDED_BYTES + _MAX_TAR_OVERHEAD:
                    raise ValueError('TAR 解压数据过大')
                raw.write(chunk)
        raw.seek(0)
        with _TarReader(raw) as reader, tarfile.open(fileobj=reader, mode='r:') as archive:
            yield archive


@contextmanager
def _open_archive(filename, stream, size, zip_only=False):
    if not 0 < size <= MAX_ZIP_BYTES:
        raise ValueError('请上传非空压缩包，大小不超过 256 MiB')
    suffixes = ('.zip',) if zip_only else ('.zip', '.tar.gz', '.tgz')
    suffix = next((ext for ext in suffixes if filename.lower().endswith(ext)), None)
    if not suffix or Path(filename).name != filename or any(c in filename for c in '\\:\0'):
        raise ValueError('请选择 ZIP 文件' if zip_only else '请选择 ZIP、.tar.gz 或 .tgz 文件')
    with tempfile.TemporaryFile() as body:
        while size:
            data = stream.read(min(_CHUNK, size))
            if not data:
                raise ValueError('压缩包上传中断，请重试')
            body.write(data)
            size -= len(data)
        body.seek(0)
        try:
            opener = zipfile.ZipFile if suffix == '.zip' else _open_tar
            with opener(body) as archive:
                yield archive, filename[:-len(suffix)]
        except (zipfile.BadZipFile, gzip.BadGzipFile, tarfile.TarError, zlib.error,
                EOFError, OverflowError, RecursionError, NotImplementedError) as exc:
            raise ValueError('压缩包已损坏或压缩方式不支持') from exc
        except (FileExistsError, NotADirectoryError, IsADirectoryError) as exc:
            raise ValueError('压缩包中存在重名文件或路径冲突') from exc


def import_zip(filename: str, stream: BinaryIO, size: int) -> Path:
    """Import a ZIP or gzip-compressed TAR and return its detected main file."""
    with _open_archive(filename, stream, size) as (archive, stem):
        entries = _entries(archive)
        if isinstance(archive, tarfile.TarFile):
            # Reject silently truncated indices and concatenated, unscanned archives.
            reader = archive.fileobj
            reader.header_left = None
            reader.seek(archive.offset)
            if reader.read(1024) != bytes(1024):
                raise ValueError('TAR 结束标记不完整')
            while block := reader.read(_CHUNK):
                if block.strip(b'\0'):
                    raise ValueError('TAR 包含额外数据')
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
    with _open_archive(filename, stream, size, zip_only=True) as (archive, _):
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
