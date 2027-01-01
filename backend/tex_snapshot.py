"""Bounded, reusable process snapshots for the isolated XeTeX driver.

The application has one private input tree and one writer. The first
snapshot is just before opening the first literal chapter. An optional
descendant reads through the opening chapters. Before changing an earlier
chapter we discard the descendant and get the original checkpoint back.
Each resumed TeX pass has a new address space and empty output directory.
"""
from functools import lru_cache
import mmap
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
import time

from . import page_checkpoint, preamble, tex_kernel


@lru_cache(maxsize=2)
def _protocol(path, version):
    # A previous OpenCoconut binary supports cuts but cannot restore a
    # snapshot. Do not accidentally feed the new protocol to its stdin.
    with path.open('rb') as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as image:
        return image.find(b'OC_XETEX_SNAPSHOT_V1\0') >= 0


def supported():
    if not tex_kernel.enabled() or os.getenv('OPENCOCONUT_SNAPSHOT') == '0':
        return False
    try:
        path = tex_kernel.ENGINE
        stat = path.stat()
        return _protocol(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns))
    except (OSError, ValueError):
        return False


def candidate(main, source, stamp, inputs, entries, ahead):
    if not entries or not supported():
        return
    # Only the native input hook can authorize a checkpoint. The source scan
    # restricts it to a unique, literal, top-level file in the input snapshot.
    def name(pos):
        m = page_checkpoint._INPUT.match(source, pos)
        if m:
            target = Path(m[1].decode('ascii'))
            if not target.suffix:
                target = target.with_suffix('.tex')
            if (target in inputs and target != Path(main.name) and
                    preamble._chapter(main, target, stamp, inputs)):
                return target.as_posix()

    first = name(entries[0])
    if first:
        return Session(first, name(len(ahead)) if ahead else None)


class Session:
    """The control channel never carries source, paths or TeX commands."""

    def __init__(self, first, later):
        self.first, self.later = first, later
        self.reader = self.proc = None
        self.expected = b''
        self.advanced = False
        self.runs = 0

    def launch(self, args, cwd, env):
        r, w = os.pipe()
        try:
            if w >= 256:
                raise OSError('No low descriptor for snapshot replies')
            env['OC_XETEX_SNAPSHOT_V1'] = str(w)
            env['OC_XETEX_FOCUS_V1'] = self.first
            if self.later:
                env['OC_XETEX_NEXT_V1'] = self.later
            self.proc = subprocess.Popen(
                [args[0], '--only-cached', *args[1:]], cwd=cwd, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, pass_fds=(w,))
        except BaseException:
            os.close(r)
            raise
        finally:
            os.close(w)
        self.reader = r
        self.expected = b'S'
        self.prefetch()
        return self.proc

    def _command(self, opcode, event):
        if os.write(self.proc.stdin.fileno(), opcode) != 1:
            raise OSError('Short checkpoint command')
        self.expected += event

    def _wait(self, deadline, check=None):
        while self.expected:
            if check:
                check()
            left = deadline - time.monotonic()
            if left <= 0:
                raise subprocess.TimeoutExpired('XeTeX checkpoint', 10)
            # Rebuilding an expired snapshot can take longer than another
            # edit. Yield to a superseding save even before a G is sent.
            if not select.select([self.reader], [], [], min(left, .05) if check else left)[0]:
                continue
            if os.read(self.reader, 1) != self.expected[:1]:
                raise OSError('XeTeX checkpoint was not resumed')
            self.expected = self.expected[1:]

    def prefetch(self):
        if self.later and not self.advanced:
            self._command(b'F', b'N')
            self.advanced = True

    def prepare(self, worker, check=None):
        # The speculative descendant must stop reading BEFORE we install the
        # changed bytes or arm a new cut. Only it is allowed past the prefix.
        if self.advanced and not worker.use_later:
            self._command(b'X', b'S')
            self.advanced = False
        self._wait(time.monotonic() + worker.timeout, check)
        if self.runs:
            shutil.rmtree(worker.out)
            worker.out.mkdir()
            worker.deps.unlink(missing_ok=True)
            (worker.out.parent / 'incremental.pdf').unlink(missing_ok=True)

    def resume(self, timeout):
        self._command(b'G', b'N' if self.advanced else b'S')
        self._wait(time.monotonic() + timeout)
        self.runs += 1

    def kill(self):
        # All descendants are in the private session created above. Never
        # target the server's own process group or a reaped process ID.
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except PermissionError:
                # Darwin may return EPERM for a group with only a zombie
                # left between the first poll() and killpg().
                if self.proc.poll() is None:
                    self.proc.kill()

    def close(self):
        self.kill()
        if self.proc:
            self.proc.stdin.close()
            self.proc.wait()
            self.proc = None
        if self.reader is not None:
            os.close(self.reader)
            self.reader = None
