"""Manage local figures without rendering, decoding or recompressing them."""

import os
import re
import unicodedata
from pathlib import Path
from typing import BinaryIO

from .workspace import is_link, location, staged_upload, WINDOWS_DEVICE


MAX_FIGURE_BYTES = 128 * 1024 * 1024
_MAGIC = {
    '.pdf': b'%PDF-',
    '.png': b'\x89PNG\r\n\x1a\n',
    '.jpg': b'\xff\xd8\xff',
    '.jpeg': b'\xff\xd8\xff',
}


def _is_figure(main: Path, path: Path) -> bool:
    return (path.suffix.lower() in _MAGIC and path != main.with_suffix('.pdf')
            and path.is_file() and not is_link(path))


def list_figures(main: Path) -> list[str]:
    """Only enumerate paths. Opening large PDFs is deferred until requested."""
    root = main.parent
    result = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [name for name in dirs if not name.startswith('.')
                   and not is_link(Path(folder) / name)]
        for name in names:
            path = Path(folder) / name
            if not name.startswith('.') and _is_figure(main, path):
                result.append(path.relative_to(root).as_posix())
    return sorted(result, key=str.casefold)


def resolve_figure(main: Path, relative: str) -> Path:
    """Check the path again on preview, even if it appeared in an earlier listing."""
    path = location(main, relative)
    if not _is_figure(main, path):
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

    if WINDOWS_DEVICE.match(stem):
        stem = 'figure-' + stem
    folder = location(main, 'figures')
    folder.mkdir(exist_ok=True)
    with staged_upload(folder, stream, size, _MAGIC[ext]) as commit:
        index = 1
        while True:
            dest = f'{stem}{ext}' if index == 1 else f'{stem}-{index}{ext}'
            try:
                commit(dest)
                return 'figures/' + dest
            except FileExistsError:
                index += 1
