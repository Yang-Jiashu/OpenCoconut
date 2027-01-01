"""Overlap class and package loading with the private reference pass.

The real pass may read only the exact source prefix before \\begin{document}.
LaTeX opens its generated references at that boundary. The caller still has
to compare *every* auxiliary file and validate the final source tree.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import os
from pathlib import Path
import subprocess

from . import hardware, page_checkpoint, preamble


def start_references(main, stamp, overlay, stack, seed):
    """Read original PNG dimensions in the private XDV pass while the
    publishing tree prepares lossless image wrappers. No publishing source
    or preamble is shared with this draft. The fixed-point test still checks
    every sidecar after the final engine renders the prepared images.
    """
    if (not stamp or os.environ.get('OPENCOCONUT_PREAMBLE') == '0'
            or str(main.with_suffix('.bbl')) not in stamp
            or not any(path.endswith('.png') for path in stamp)
            or not hardware.reserve_capacity(hardware.profile())
            or not preamble.supplied_bbl(main, overlay)):
        return
    try:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-refs'))
        return pool.submit(seed, overlay.copy())
    except RuntimeError:
        return  # Thread creation unavailable. Keep serial preparation.


def _stage(worker, rendered, work, stamp, job):
    from .voice_check import isolated_pass
    # A package might inspect a generated file without executing its TeX.
    # Detect even those reads. Decline the optimization on noatime mounts.
    witness = work / 'atime-check'
    witness.write_bytes(b'x')
    os.utime(witness, ns=(0, witness.stat().st_mtime_ns))
    witness.read_bytes()
    if not witness.stat().st_atime_ns:
        raise ValueError('No read detection')
    staged = isolated_pass(worker.main, worker.focus, worker.slots, rendered, work, stamp, job)
    for name in worker.slots:
        dest = staged[1] / name
        os.utime(dest, ns=(0, dest.stat().st_mtime_ns))
    return staged


def begin(main, stamp, rendered, job, stack):
    """Start one disposable publishing worker for a large two-pass project."""
    if (not stamp or os.name != 'posix' or not Path('/dev/fd').is_dir()
            or os.environ.get('OPENCOCONUT_PREAMBLE') == '0'
            or not hardware.reserve_capacity(hardware.profile())
            or sum(item[2] for item in stamp.values() if item[0] != 'dir') > 32 * 1024 * 1024
            or not preamble.supplied_bbl(main, rendered)
            or any(path.lower().endswith(('.aux', '.out')) for path in stamp)):
        return
    try:
        source = rendered[Path(main.name)]
        prefix = preamble._prefix(source, None)
        clocks = []
        if (not prefix or len(source) > preamble._MAX_SOURCE or source.startswith(b'\xef\xbb\xbf')
                or source.count(br'\begin{document}') != 1 or br'\endinput' in source
                or preamble._main_sensitive(main, source, rendered)
                or page_checkpoint._CLOCK.search(source)
                or not preamble._other_inputs_safe(main, stamp, rendered, clock_reads=clocks) or clocks):
            return
        worker = preamble._Pass(main, None, rendered, prefix, source, Path(main.name))
        stack.callback(worker.close)
        worker.original = source
        worker.clock_free = worker.shared = True
        worker.remainder = None
        # Expose only the two standard root sidecars to the engine. A package
        # trying to input these files too early must invalidate the probe.
        worker.slots = {worker.focus.with_suffix(ext): br'\errmessage{Premature auxiliary read}'
                        for ext in ('.aux', '.out')}
        worker.start(lambda d: _stage(worker, rendered, d, stamp, job))
        return worker
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        job.check()


def finish(worker, seed, job):
    """Release the real body only after installing the draft's exact outputs."""
    try:
        job.check()
        if (worker.child.poll() is not None or not worker.current_time()
                or not worker.slots.keys() <= seed.keys()):
            return
        # Keep the sentinel inodes open through exit. Atomic replacement
        # prevents partial reads, and also detects a preamble that opened
        # a sentinel earlier but delayed reading it until after the swap.
        with ExitStack() as stack:
            guards = {}
            for name, data in seed.items():
                dest = worker.cwd / name
                if (name.is_absolute() or '..' in name.parts or dest.is_symlink()
                        or not dest.resolve().is_relative_to(worker.cwd)):
                    return
                if name in worker.slots:
                    guard = stack.enter_context(dest.open('rb'))
                    if os.fstat(guard.fileno()).st_atime_ns:
                        return
                    guards[guard] = worker.slots[name]
                elif name.suffix != '.aux' or dest.exists():
                    return
                staged = Path(worker.temp.name) / 'pending-reference'
                staged.write_bytes(data)
                staged.replace(dest)
            worker.stop_feeding()
            body = worker.tail + worker.original[len(worker.prefix):]
            if (job.finish(worker.child, body, timeout=18) == 0
                    and all(not os.fstat(guard.fileno()).st_atime_ns
                            and guard.read() == expected
                            for guard, expected in guards.items())):
                return worker.cwd, worker.out, worker.deps
    except (OSError, ValueError, subprocess.SubprocessError):
        job.check()
