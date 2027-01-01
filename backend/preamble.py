"""One disposable, single-use TeX pass parked before the likely next edit.

Only the interactive, fixed-point path can consume it. A mismatch,
expiry or pipe failure falls back to the normal compiler. Nothing is dumped
to a format file, and only an exact byte-for-byte prefix can be reused.
"""
import atexit
import os
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from . import hardware, tex_compat

_IDLE_SECONDS = 20
_RAPID_SECONDS = 0.9
_MAX_SOURCE = 2 * 1024 * 1024
_MAX_PREFIX = 512 * 1024
_BEGIN = re.compile(rb'(?m)^[ \t]*\\begin\{document\}')
_SUPPLIED_BBL = br'\input{\jobname.bbl}'
_BBL_LINE = re.compile(rb'(?m)^' + re.escape(_SUPPLIED_BBL) + rb'[ \t]*\r?$')
_UNSAFE = re.compile(rb'filemoddate|filesize|filedump|mdfivesum|elapsedtime|randomseed|'
                     rb'uniformdeviate|normaldeviate|\\(?:openin|readline|catcode|'
                     rb'verbatiminput|lstinputlisting|inputminted|XeTeXinputencoding|currfilename|'
                     rb'jobname)(?![a-z@])|\\(?:ior_|file_get|file_size|file_mdfive)', re.I)
# The standby engine is offline. An edit that may introduce a new resource
# must go through the ordinary compiler, which can resolve missing packages.
_LOADS = re.compile(rb'\\(?:input|include(?:only|graphics)?|IfFileExists|InputIfFileExists|'
                    rb'addbibresource|bibliography(?:style)?|usepackage|RequirePackage|'
                    rb'fontspec|set(?:main|sans|mono)font|usefont|font|import|subfile)'
                    rb'(?![a-zA-Z@])[^\r\n]*')
_INPUTS = ('.tex', '.ltx', '.sty', '.cls', '.cfg', '.clo', '.def', '.bbl',
           '.bib', '.bst', '.dtx', '.inc', '.tikz', '.pgf', '.code', '.lua')
_lock = threading.Lock()
_idle = None
_consuming = None


def _source(main, overlay):
    name = Path(main.name)
    if name in overlay:
        return overlay[name]
    with main.open('rb') as stream:
        return stream.read(_MAX_SOURCE + 1)


def _sensitive(main, data):
    # A pipe has different metadata and cannot be reopened as a second
    # independent reader. Be conservative even for commented-out directives.
    return bool(_UNSAFE.search(data) or main.name.lower().encode() in data.lower())


def supplied_bbl(main, overlay):
    """Recognize only the literal bibliography read introduced by tex_compat."""
    source = overlay.get(Path(main.name), b'')
    if len(source) > _MAX_SOURCE or _SUPPLIED_BBL not in source:
        return False
    line = _BBL_LINE.search(source)
    if not line or source.count(_SUPPLIED_BBL) != 1:
        return False
    try:
        original = _source(main, {})
    except OSError:
        return False
    if len(original) > _MAX_SOURCE or _sensitive(main, original):
        return False
    declarations = list(tex_compat._BIB.finditer(original))
    return (len(declarations) == 1 and
            original.count(b'\n', 0, declarations[0].start()) == source.count(b'\n', 0, line.start()))


def _main_sensitive(main, data, overlay):
    # A parked pass preserves jobname. Exempt only this exact lookup in
    # our main-file overlay; all other jobname uses remain disqualifying.
    if supplied_bbl(main, overlay):
        data = data.replace(_SUPPLIED_BBL, b'', 1)
    return _sensitive(main, data)


def _other_inputs_safe(main, stamp, overlay):
    # Only needed at launch. Consumption requires an identical stamp and
    # identical overlays for every input other than the main source.
    budget = 8 * 1024 * 1024
    for name in stamp:
        if name == str(main) or not name.lower().endswith(_INPUTS):
            continue
        path = Path(name)
        data = overlay.get(path.relative_to(main.parent))
        if data is None:
            if path.stat().st_size > budget:
                return False
            with path.open('rb') as stream:
                data = stream.read(budget + 1)
        budget -= len(data)
        if budget < 0 or _sensitive(main, data):
            return False
    return True


def _other_files(mapping, key):
    return {path: value for path, value in mapping.items() if path != key}


def _expire(worker):
    global _idle
    with _lock:
        if _idle is worker:
            _idle = None
            worker.close()


def clear():
    global _idle
    with _lock:
        if _idle:
            _idle.close()
            _idle = None


atexit.register(clear)


class _Pass:
    timer = child = writer = None

    def __init__(self, main, info, overlay, prefix, source):
        self.main = main
        self.info = info
        self.overlay = _other_files(overlay, Path(main.name))
        self.prefix = prefix
        self.loads = _LOADS.findall(source)
        self.temp = tempfile.TemporaryDirectory()

    def start(self, stage):
        # A regular main filename preserves jobname, source lines and SyncTeX.
        # Only the disposable input tree contains a link to the child's pipe.
        args, self.cwd, self.out, self.deps = stage(Path(self.temp.name))
        primary = self.cwd / self.main.name
        if not self.cwd.resolve().is_relative_to(Path(self.temp.name).resolve()) or primary.is_symlink():
            raise ValueError('Expected a disposable source file')
        primary.unlink()
        primary.symlink_to('/dev/fd/0')
        self.child = subprocess.Popen([args[0], '--only-cached', *args[1:]], cwd=self.cwd,
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
        # XeTeX sniffs two BOM bytes and cannot rewind a pipe. Initial ASCII
        # spaces are ignored at the start of the first ordinary LaTeX line,
        # including on engines that put the sniffed bytes back.
        data = b'  ' + self.prefix
        fd = self.child.stdin.fileno()
        os.set_blocking(fd, False)
        self.tail = data[os.write(fd, data):]
        if self.tail:
            # The pipe can hold less than a single chapter. Continue feeding
            # at most one bounded prefix while the engine is reading it.
            self.stop = threading.Event()
            writer = threading.Thread(target=self._feed, args=(fd,), daemon=True)
            writer.start()
            self.writer = writer

    def _feed(self, fd):
        deadline = time.monotonic() + 3
        pending = memoryview(self.tail)
        try:
            while pending and not self.stop.is_set() and time.monotonic() < deadline:
                try:
                    pending = pending[os.write(fd, pending):]
                except BlockingIOError:
                    self.stop.wait(0.025)
                except OSError:
                    break
        finally:
            self.tail = bytes(pending)

    def stop_feeding(self):
        if self.writer:
            self.stop.set()
            self.writer.join()
            self.writer = None

    def arm(self):
        self.ready_at = time.monotonic()
        self.timer = threading.Timer(_IDLE_SECONDS, _expire, (self,))
        self.timer.daemon = True
        self.timer.start()

    def matches(self, main, previous, stamp, overlay):
        if (self.main != main or self.info is not previous or not stamp
                or self.info.minute != int(time.time() // 60)
                or self.child.poll() is not None):
            return False
        return (_other_files(stamp, str(main)) == _other_files(previous.stamp, str(main))
                and _other_files(overlay, Path(main.name)) == self.overlay)

    def close(self):
        self.stop_feeding()
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.child:
            with suppress(OSError):
                if self.child.poll() is None:
                    self.child.kill()
            with suppress(OSError, subprocess.TimeoutExpired):
                self.child.wait(timeout=1)
            with suppress(OSError):
                self.child.stdin.close()
        with suppress(OSError):
            self.temp.cleanup()


def _prefix(source, edit_line, limit=_MAX_PREFIX):
    """The editor supplies a zero-based hint, never a trusted content offset."""
    begin = _BEGIN.search(source)
    if not begin or begin.start() > 65536 or br'\documentclass' not in source[:begin.start()]:
        return
    stop = begin.start()
    # Nearby work often stays within a paragraph. Keep the preceding line
    # mutable and never park beyond an end-of-document command.
    if type(edit_line) is int and 1 < edit_line <= 65536:
        end = source.find(br'\end{document}', stop)
        if end > stop:
            lines = source[:min(limit, end)].split(b'\n', edit_line - 1)
            nearby = sum(len(line) + 1 for line in lines[:-1])
            # Some classes collect the title, authors and entire abstract
            # before \begin{document}. Leave those lines editable while
            # the engine loads the class. take() still checks every byte.
            if nearby >= stop or br'\documentclass' in source[:nearby]:
                stop = nearby
    return source[:stop]


def prepare(main, info, overlay, stage, edit_line=None):
    """Create an isolated candidate. It cannot serve requests until published."""
    if (os.name != 'posix' or os.environ.get('OPENCOCONUT_PREAMBLE') == '0'
            or not hardware.profile()['standby'] or not info.graph or not info.comparable
            or info.strict or info.minute != int(time.time() // 60)
            or not Path('/dev/fd').is_dir()):
        return
    worker = None
    try:
        source = _source(main, overlay)
        # Chapters count toward the size threshold even with a small root.
        total = sum(v[2] for path, v in info.stamp.items()
                    if path.lower().endswith('.tex') and v[0] != 'dir')
        if (total < 16384 or len(source) > _MAX_SOURCE or source.startswith(b'\xef\xbb\xbf')
                or source.count(br'\begin{document}') != 1 or br'\endinput' in source
                or _main_sensitive(main, source, overlay) or not _other_inputs_safe(main, info.stamp, overlay)):
            return
        prefix = _prefix(source, edit_line, hardware.profile()['prefixBytes'])
        if not prefix:
            return
        worker = _Pass(main, info, overlay, prefix, source)
        # A large multi-file manuscript may still have several seconds of
        # body typesetting left after a short prefix. Avoid timing out and
        # then doing all that work twice. Saves still cancel immediately.
        worker.long_report = total >= 256 * 1024 and _SUPPLIED_BBL in source
        worker.timeout = 10 if worker.long_report else 5
        worker.start(stage)
        return worker
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        if worker:
            worker.close()


def publish(worker, info):
    """The build lock serializes publishers. Expiry starts only at handoff."""
    global _idle
    if not worker:
        return
    with _lock:
        if _idle:
            _idle.close()
            _idle = None
        try:
            worker.info = info
            worker.arm()
            _idle = worker
        except RuntimeError:
            worker.close()


def start(main, info, overlay, stage, edit_line=None):
    publish(prepare(main, info, overlay, stage, edit_line), info)


def covers(main, previous, stamp, overlay, source):
    """Skip a prefix proof only when a short full pass is already available."""
    with _lock:
        if _consuming and _consuming.info is previous:
            return not _consuming.long_report
        return bool(_idle and not _idle.long_report and _idle.matches(main, previous, stamp, overlay)
                    and source.startswith(_idle.prefix))


def _release(worker):
    global _consuming
    with _lock:
        _consuming = None
    worker.close()


def take(main, previous, stamp, overlay, job, stack, on_match=None):
    """Finish with the *current* body. The caller still verifies every auxiliary."""
    global _idle, _consuming
    with _lock:
        worker, _idle = _idle, None
        if not worker:
            return
        worker.timer.cancel()
    try:
        if not worker.matches(main, previous, stamp, overlay):
            return
        data = _source(main, overlay)
        if (len(data) > _MAX_SOURCE or not data.startswith(worker.prefix)
                or br'\endinput' in data or _main_sensitive(main, data, overlay)
                or worker.loads != _LOADS.findall(data)):
            return
        # Stop the nonblocking writer before Job.finish switches the same
        # descriptor to blocking mode. Send the unsent suffix exactly once.
        worker.stop_feeding()
        body = worker.tail + data[len(worker.prefix):]
        if not body:
            return
        with _lock:
            _consuming = worker
        # After a writing pause the next pass can use idle time instead of
        # competing with the PDF that the user is currently waiting for.
        if on_match and hardware.profile()['parallel'] and time.monotonic() - worker.ready_at < _RAPID_SECONDS:
            job.check()
            # Do not delay the current input pipe while building the next
            # shadow tree. Join on every exit, including timeout/cancellation:
            # the callback registers its candidate in the caller's ExitStack.
            with ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-prepare') as pool:
                try:
                    pending = pool.submit(on_match)
                except RuntimeError:
                    pending = None  # Thread unavailable. Finish the current pass.
                code = job.finish(worker.child, body, timeout=worker.timeout)
                if pending is not None:
                    pending.result()
            job.check()  # A save can arrive while awaiting the candidate.
        else:
            code = job.finish(worker.child, body, timeout=worker.timeout)
        if code == 0:
            result = worker.cwd, worker.out, worker.deps
            stack.callback(_release, worker)
            worker = None
            return result
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        if worker:
            _release(worker)
