"""Manage local figures without rendering, decoding or recompressing them."""

import os
import re
import secrets
import unicodedata
from pathlib import Path
from typing import BinaryIO


MAX_FIGURE_BYTES = 128 * 1024 * 1024
_CHUNK = 256 * 1024
_MAGIC = {
    '.pdf': b'%PDF-',
    '.png': b'\x89PNG\r\n\x1a\n',
    '.jpg': b'\xff\xd8\xff',
    '.jpeg': b'\xff\xd8\xff',
}


def _is_figure(main: Path, path: Path) -> bool:
    return (path.suffix.lower() in _MAGIC and path != main.with_suffix('.pdf')
            and path.is_file() and not path.is_symlink())


def list_figures(main: Path) -> list[str]:
    """Only enumerate paths. Opening large PDFs is deferred until requested."""
    root = main.parent
    result = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [name for name in dirs if not name.startswith('.')]
        for name in names:
            path = Path(folder) / name
            if not name.startswith('.') and _is_figure(main, path):
                result.append(path.relative_to(root).as_posix())
    return sorted(result, key=str.casefold)


def resolve_figure(main: Path, relative: str) -> Path:
    """Check the path again on preview, even if it appeared in an earlier listing."""
    name = Path(relative)
    root = main.parent.resolve()
    path = root / name
    if (name.is_absolute() or any(part.startswith('.') for part in name.parts)
            or not _is_figure(root / main.name, path) or path.resolve() != path):
        raise ValueError('找不到项目中的图像文件')
    return path


def import_figure(main: Path, filename: str, stream: BinaryIO, size: int) -> str:
    """Copy the exact bytes into figures/, publishing only complete files."""
    if not 0 < size <= MAX_FIGURE_BYTES:
        raise ValueError('请上传非空文件，大小不超过 128 MiB')
    name = Path(filename)
    ext = name.suffix.lower()
    if ext not in _MAGIC or name.name != filename or '\\' in filename:
        raise ValueError('请选择 PDF、PNG 或 JPEG 文件')
    ascii_stem = unicodedata.normalize('NFKD', name.stem).encode('ascii', 'ignore').decode()
    stem = re.sub('[^A-Za-z0-9]+', '-', ascii_stem)[:100].strip('-') or 'figure'

    folder = main.parent / 'figures'
    if folder.is_symlink():
        raise ValueError('figures 目录不能是符号链接')
    folder.mkdir(exist_ok=True)
    directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Keep a partial upload out of the list and never replace an existing asset.
        temp = '.upload-' + secrets.token_hex(16)
        fd = os.open(temp, os.O_CREAT | os.O_RDWR | os.O_EXCL, 0o644, dir_fd=directory)
        try:
            with os.fdopen(fd, 'w+b') as output:
                remaining = size
                while remaining:
                    chunk = stream.read(min(_CHUNK, remaining))
                    if not chunk:
                        raise ValueError('上传中断，请重试')
                    output.write(chunk)
                    remaining -= len(chunk)
                output.seek(0)
                if output.read(len(_MAGIC[ext])) != _MAGIC[ext]:
                    raise ValueError('文件内容与扩展名不匹配')
            index = 1
            while True:
                dest = f'{stem}{ext}' if index == 1 else f'{stem}-{index}{ext}'
                try:
                    os.link(temp, dest, src_dir_fd=directory, dst_dir_fd=directory)
                    return 'figures/' + dest
                except FileExistsError:
                    index += 1
        finally:
            os.unlink(temp, dir_fd=directory)
    finally:
        os.close(directory)
