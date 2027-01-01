"""Optional Tectonic/XeTeX build with a private page-builder trace.

A record describes a physical page boundary, not a restorable format file.
Only isolated one-pass jobs can receive a cut request. Full jobs only record.
"""
import os
from pathlib import Path
import struct

from .paths import VENDOR

ENGINE = VENDOR / 'page-engine' / 'oc-tectonic'
_TRACE = 'OC_XETEX_TRACE_V1'
_REQUEST = 'OC_XETEX_CUT_V1'
_WINDOW = 6


def enabled():
    return (os.name == 'posix' and os.getenv('OPENCOCONUT_PAGE_ENGINE') != '0'
            and os.getenv('OPENCOCONUT_NATIVE') != '0'
            and ENGINE.is_file() and os.access(ENGINE, os.X_OK))


def configure(args, out, env=None, *, parked=False):
    args[0] = str(ENGINE)
    result = dict(os.environ if env is None else env)
    result[_TRACE] = str(out.parent / 'boundary.bin')
    result.pop(_REQUEST, None)
    result.pop('OC_XETEX_FOCUS_V1', None)
    result.pop('OC_XETEX_SNAPSHOT_V1', None)
    result.pop('OC_XETEX_NEXT_V1', None)
    if parked:
        result[_REQUEST] = str(out.parent / 'limit.bin')
    return result


def trace(out):
    path = out.parent / 'boundary.bin'
    try:
        if not path.is_symlink() and path.is_file():
            with path.open('rb') as stream:
                data = stream.read(4096 * 8 + 1)
            if len(data) % 8 == 0:
                return data
    except OSError:
        pass
    return b''


def request(out, first, last, records):
    cap = min(len(records) // 8 - 1, first + _WINDOW - 1)
    if not 1 <= first <= last <= cap:
        raise ValueError('Outside the incremental window')
    temp = out.parent / 'pending.bin'
    temp.write_bytes(struct.pack('=II', last, cap) + records)
    temp.replace(out.parent / 'limit.bin')


def convergence(base, actual, first, last):
    """Verify the kernel stopped at a matching boundary, not just the cap."""
    end = len(actual) // 8
    if (len(actual) % 8 or len(base) % 8 or not 1 <= first <= last <= end
            or end >= first + _WINDOW or end >= len(base) // 8
            or actual[-8:] == bytes(8) or base[(end-1)*8:end*8] != actual[-8:]
            or actual[:(first-1)*8] != base[:(first-1)*8]):
        return None
    return end
