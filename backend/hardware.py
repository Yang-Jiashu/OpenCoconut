"""One local resource snapshot for scheduling optional TeX work.

These are capacity hints, not a promise of free memory or a particular clock
speed. Never read project files or launch a system profiler on a build.
"""
import os
import platform
import sys
from functools import lru_cache
from pathlib import Path

_MIB = 1024 * 1024


def _sysctl(name):
    """Integer sysctl on Apple Silicon and Intel macOS, with no subprocess."""
    try:
        import ctypes as c
        read = c.CDLL(None).sysctlbyname
        read.argtypes = [c.c_char_p, c.c_void_p, c.POINTER(c.c_size_t), c.c_void_p, c.c_size_t]
        read.restype = c.c_int
        value = c.c_uint64()
        size = c.c_size_t(c.sizeof(value))
        if not read(name.encode('ascii'), c.byref(value), c.byref(size), None, 0) and size.value in (4, 8):
            return value.value
    except (ImportError, OSError, AttributeError):
        pass
    return 0


def _windows_memory():
    try:
        import ctypes as c

        class Status(c.Structure):
            _fields_ = [('dwLength', c.c_uint32), ('dwMemoryLoad', c.c_uint32),
                        ('ullTotalPhys', c.c_uint64), ('other', c.c_uint64 * 6)]

        get = c.WinDLL('kernel32').GlobalMemoryStatusEx
        get.argtypes, get.restype = [c.POINTER(Status)], c.c_int
        status = Status(c.sizeof(Status))
        if get(c.byref(status)):
            return status.ullTotalPhys
    except (ImportError, OSError, AttributeError):
        pass
    return 0


def _physical_memory():
    try:
        pages = os.sysconf('SC_PHYS_PAGES')
        page_size = os.sysconf('SC_PAGE_SIZE')
        if pages > 0 and page_size > 0:
            return pages * page_size
    except (AttributeError, OSError, ValueError):
        pass
    return 0


def _read(path):
    try:
        with path.open('r', encoding='utf8') as stream:
            return stream.read(4096).strip()
    except (OSError, ValueError):
        return ''


def _number(text):
    return int(text) if text.isascii() and text.isdigit() and len(text) <= 20 else 0


def _groups(root, subpath):
    # A child with an unlimited quota may still inherit a narrower parent.
    # Namespace-relative paths containing '..' must never escape the mount.
    parts = subpath.strip('/').split('/')
    yield root
    if '..' not in parts and len(parts) <= 64:
        for part in parts:
            if part:
                root = root / part
                yield root


def _linux_limits(cores, memory, root=Path('/sys/fs/cgroup'), proc=Path('/proc/self/cgroup')):
    try:
        cores = min(cores, len(os.sched_getaffinity(0)) or cores)
    except (AttributeError, OSError):
        pass
    groups = {}
    for line in _read(proc).splitlines():
        fields = line.split(':', 2)
        if len(fields) == 3:
            for controller in fields[1].split(','):
                groups[controller] = fields[2]

    def quota(limit, period):
        if limit and period:
            # Even a fractional CPU must leave one worker for normal builds.
            return max(1, limit // period)
        return cores

    def cap(amount):
        # cgroup v1 represents unlimited memory with a very large sentinel.
        if amount and amount < 1 << 60:
            return min(memory or amount, amount)
        return memory

    for directory in _groups(root, groups.get('', '')):
        pair = _read(directory / 'cpu.max').split()
        if len(pair) == 2:
            cores = min(cores, quota(*map(_number, pair)))
        memory = cap(_number(_read(directory / 'memory.max')))
    if 'cpu' in groups:
        for name in ('cpu', 'cpu,cpuacct', 'cpuacct,cpu'):
            for directory in _groups(root / name, groups['cpu']):
                cores = min(cores, quota(_number(_read(directory / 'cpu.cfs_quota_us')),
                                         _number(_read(directory / 'cpu.cfs_period_us'))))
    if 'memory' in groups:
        for directory in _groups(root / 'memory', groups['memory']):
            memory = cap(_number(_read(directory / 'memory.limit_in_bytes')))
    return cores, memory


def _policy(system, arch, cores, performance, memory):
    mib = max(1, memory // _MIB) if memory else 0
    proof = cores >= 2 and (not mib or mib >= 4096)
    standby = proof and cores >= 4 and system in ('linux', 'darwin')
    parallel = standby and mib >= 8192 and (cores >= 6 or performance >= 4)
    prefix = 0
    if standby:
        prefix = 64 if mib < 8192 else 256
        if cores >= 8 and mib >= 16384:
            prefix = 512
    return dict(platform=system, arch=arch, cores=cores, performanceCores=performance,
                memoryMiB=mib, parallel=parallel, standby=standby, proof=proof,
                prefixBytes=prefix * 1024)


@lru_cache(maxsize=1)
def _snapshot():
    system = sys.platform
    try:
        machine = platform.machine().lower()
    except (OSError, ValueError):
        machine = ''
    try:
        cores = max(1, os.cpu_count() or 1)
    except OSError:
        cores = 1
    performance = 0
    if system == 'darwin':
        if _sysctl('hw.optional.arm64') or _sysctl('sysctl.proc_translated'):
            machine = 'arm64'
        if machine in ('arm64', 'aarch64'):
            performance = min(cores, _sysctl('hw.perflevel0.physicalcpu'))
        memory = _sysctl('hw.memsize') or _physical_memory()
    elif system == 'win32':
        machine = (os.environ.get('PROCESSOR_ARCHITEW6432') or machine or
                   os.environ.get('PROCESSOR_ARCHITECTURE', '')).lower()
        memory = _windows_memory()
    else:
        memory = _physical_memory()
        if system == 'linux':
            cores, memory = _linux_limits(cores, memory)
    arch = {'aarch64': 'arm64', 'amd64': 'x86_64', 'x64': 'x86_64'}.get(machine, machine or 'unknown')
    return _policy(system, arch, cores, performance, memory)


def profile():
    """Return a JSON-safe copy. Unknown performance-core count and memory are zero."""
    return _snapshot().copy()


def reserve_capacity(profile):
    """Recheck headroom at launch and refill, independently of cached CPU info.

    This limits optional isolated workers only. Never cancel the foreground
    compilation because memory pressure changed while a PDF was being built.
    """
    if not profile.get('parallel') or profile.get('memoryMiB', 0) < 8192:
        return 0
    maximum = 4 if profile['memoryMiB'] >= 16384 and profile.get('cores', 0) >= 8 else 1
    system = profile.get('platform')
    if system == 'darwin':
        pressure = _sysctl('kern.memorystatus_vm_pressure_level')
        if pressure >= 4:
            return 0
        if pressure >= 2:
            return min(maximum, 2)
    elif system == 'linux':
        # MemAvailable accounts for reclaimable caches. The static profile
        # already caps RAM and CPUs to the container's limits.
        for line in _read(Path('/proc/meminfo')).splitlines():
            if line.startswith('MemAvailable:'):
                parts = line.split()
                if len(parts) == 3 and parts[2] == 'kB' and parts[1].isdigit():
                    available = int(parts[1]) // 1024
                    if available < 512:
                        return 0
                    if available < 2048:
                        return min(maximum, 2)
                break
    return maximum
