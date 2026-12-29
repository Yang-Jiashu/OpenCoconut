"""Lossless PNG row deinterleaving via macOS Accelerate, when available."""
import os
import sys
from functools import lru_cache


@lru_cache(maxsize=1)
def _load():
    if sys.platform != 'darwin':
        return None
    try:
        import ctypes as c

        class Buffer(c.Structure):
            _fields_ = [('data', c.c_void_p), ('height', c.c_ulong),
                        ('width', c.c_ulong), ('rowBytes', c.c_size_t)]

        lib = c.CDLL('/System/Library/Frameworks/Accelerate.framework/Accelerate')
        convert = lib.vImageConvert_RGBA8888toRGB888
        extract = lib.vImageExtractChannel_ARGB8888
        buf = c.POINTER(Buffer)
        convert.argtypes = [buf, buf, c.c_uint32]
        extract.argtypes = [buf, buf, c.c_long, c.c_uint32]
        convert.restype = extract.restype = c.c_ssize_t
        return c, Buffer, convert, extract
    except (ImportError, OSError, AttributeError):
        return None


def available():
    return os.environ.get('OPENCOCONUT_ACCELERATE') != '0' and _load() is not None


def split(rows: bytes, width: int, count: int):
    """Split at most 64 filtered RGBA rows, or return None for the portable path."""
    if (type(width) is not int or type(count) is not int or type(rows) is not bytes
            or not 1 <= width <= 32768 or not 1 <= count <= 64
            or len(rows) != (width * 4 + 1) * count or not available()):
        return None
    c, Buffer, convert, extract = _load()
    src_stride, rgb_stride, mask_stride = width * 4 + 1, width * 3 + 1, width + 1
    filters = rows[::src_stride]
    if max(filters) > 4:
        return None
    try:
        # Start each vImage buffer just beyond the first row's filter byte.
        # The stride skips the remaining predictors. No decoding, blending
        # or color management is valid on these still-filtered channel bytes.
        source = c.c_char_p(rows)
        src = Buffer(c.c_void_p.from_buffer(source).value + 1, count, width, src_stride)
        rgb = bytearray(rgb_stride * count)
        mask = bytearray(mask_stride * count)
        dst = Buffer(c.addressof(c.c_char.from_buffer(rgb, 1)), count, width, rgb_stride)
        alpha = Buffer(c.addressof(c.c_char.from_buffer(mask, 1)), count, width, mask_stride)
        # kvImageDoNotTile keeps each small batch on one CPU. The extraction
        # index follows memory order, so the fourth byte of RGBA is channel 3.
        if convert(src, dst, 16) or extract(src, alpha, 3, 16):
            return None
        rgb[::rgb_stride] = mask[::mask_stride] = filters
        return rgb, mask
    except (c.ArgumentError, MemoryError, OSError, ValueError, OverflowError):
        return None
