"""Short-lived, per-browser-page jobs for the local HTTP compiler."""
import os
import re
import subprocess
import threading
from contextlib import suppress


_active = set()
_lock = threading.Lock()


class Cancelled(ValueError):
    """A newer edit or build superseded this request."""


def _communicate(child, timeout, body=None):
    # POSIX wait(timeout) can sleep up to 50 ms past the child's exit.
    # Use a deadline watchdog for disk logs and parked stdin-only passes.
    # Keep communicate's multiplexing for output pipes and Windows waits.
    payload = {} if body is None else {'input': body}
    if (os.name != 'posix' or timeout is None or timeout <= 0
            or child.stdout is not None or child.stderr is not None
            or (child.stdin is not None and body is None)):
        return child.communicate(timeout=timeout, **payload)

    if child.stdin is not None:
        # The preamble writer parks a nonblocking pipe. communicate() with
        # no timeout uses one blocking write and waitpid for this case.
        os.set_blocking(child.stdin.fileno(), True)

    expired = False

    def expire():
        nonlocal expired
        if child.poll() is None:
            expired = True
            with suppress(OSError):
                child.kill()

    timer = threading.Timer(timeout, expire)
    timer.start()
    try:
        result = child.communicate(**payload)
    finally:
        timer.cancel()
        timer.join()
    if expired:
        raise subprocess.TimeoutExpired(child.args, timeout)
    return result


class Job:
    def __init__(self, main, client):
        self.main = main
        self.client = client
        self._cancelled = threading.Event()
        self._process = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        with _lock:
            _active.discard(self)

    def _cancel(self):
        # Called under _lock. Target only our own Tectonic child or its
        # isolated snapshot session. The worker finishes the wait.
        if not self._cancelled.is_set():
            self._cancelled.set()
            if self._process is not None:
                # An exiting child must not turn an already committed save into
                # an HTTP error. The worker still discards the obsolete result.
                with suppress(OSError):
                    self._process.kill()

    def cancel(self):
        """Stop only this registered job, at most once."""
        with _lock:
            if self not in _active or self._cancelled.is_set():
                return False
            self._cancel()
            return True

    def check(self):
        if self._cancelled.is_set():
            raise Cancelled('已有更新的修改或编译请求，本次编译已取消。')

    def run(self, args, *, timeout=None, **kwargs):
        """Run one Tectonic pass, with the same timeout and result as run()."""
        self.check()
        with subprocess.Popen(args, **kwargs) as child:
            stdout, stderr = self._wait(child, timeout)
            return subprocess.CompletedProcess(args, child.returncode, stdout, stderr)

    def finish(self, child, body, *, timeout):
        """Attach an already parked single-pass engine to normal cancellation."""
        self._wait(child, timeout, body)
        return child.returncode

    def restore(self, snapshot, *, timeout):
        """A resumable child stays alive between calls. Cancel its whole
        private session if another revision supersedes a running pass.
        """
        try:
            with _lock:
                self._process = snapshot
                self.check()
            snapshot.resume(timeout)
            self.snapshot_run = snapshot.runs
        except BaseException:
            snapshot.kill()
            raise
        finally:
            with _lock:
                self._process = None
        self.check()
        return 0

    def _wait(self, child, timeout, body=None):
        try:
            with _lock:
                self._process = child
                # A save may have landed during Popen or before adoption.
                self.check()
            result = _communicate(child, timeout, body)
        except BaseException:
            child.kill()
            child.wait()
            raise
        finally:
            with _lock:
                self._process = None
        self.check()
        return result


def register(main, client=None):
    """Register before entering the compiler queue. Use the result with 'with'."""
    if client is not None and (not isinstance(client, str)
                               or not re.fullmatch(r'[A-Za-z0-9._-]{1,128}', client)):
        raise ValueError('无效的编译客户端标识')
    job = Job(main, client)
    with _lock:
        # Older clients without a page identifier must not cancel each other.
        if client is not None:
            for other in _active:
                if other.client == client:
                    other._cancel()
        _active.add(job)
    return job


def invalidate(main):
    """Only call after successfully changing the underlying source."""
    with _lock:
        for job in _active:
            if job.main == main:
                job._cancel()
