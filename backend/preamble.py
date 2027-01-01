"""TeX passes and resumable checkpoints parked before the likely next edit.

Only the interactive, fixed-point path can consume it. A mismatch,
expiry or pipe failure falls back to the normal compiler. Nothing is dumped
to a format file, and only an exact byte-for-byte prefix can be reused.
"""
import atexit
import hashlib
import os
import re
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path

from . import build_graph, hardware, page_checkpoint, tex_compat, tex_kernel

_IDLE_SECONDS = 20
_CHECKPOINT_IDLE = 30 * 60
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
_reaper = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-cleanup')
_reaping = threading.BoundedSemaphore(1)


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


def _other_inputs_safe(main, stamp, overlay, *, clock_reads=None, extra=None):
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
            with open(path, 'rb', opener=build_graph._open_source) as stream:
                data = stream.read(budget + 1)
        if extra is not None and not name.endswith('.tex'):
            extra[path.relative_to(main.parent)] = data
        budget -= len(data)
        if budget < 0 or _sensitive(main, data):
            return False
        if clock_reads is not None and not clock_reads and page_checkpoint._CLOCK.search(data):
            clock_reads.append(name)
    return True


def _other_files(mapping, key):
    return {path: value for path, value in mapping.items() if path != key}


def _expire(worker, token=None):
    global _idle
    with _lock:
        if _idle is not worker or (token is not None and worker.lease is not token):
            return
        # Ordinary preambles remain single-use. Keep just one resumable
        # session through thinking pauses. Never extend stale timers, carry
        # a snapshot past midnight or hold it under critical memory pressure.
        if (token is not None and worker.checkpoint and worker.current_time()
                and time.monotonic() - worker.ready_at < _CHECKPOINT_IDLE
                and worker.child.poll() is None and hardware.reserve_capacity(hardware.profile())):
            try:
                worker.watch()
                return
            except RuntimeError:
                pass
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
    timer = child = writer = prepared_pdf = parsed = pending = None
    checkpoint = None
    kernel = chapter_gate = shared = forward = False
    spares = chunks = ()

    def __init__(self, main, info, overlay, prefix, source, focus):
        self.main = main
        self.focus = focus
        self.info = info
        self.overlay = _other_files(overlay, focus)
        self.minute = int(time.time() // 60)
        self.prefix = prefix
        self.loads = _LOADS.findall(source)
        self.temp = tempfile.TemporaryDirectory()

    def start(self, stage):
        # A regular main filename preserves jobname, source lines and SyncTeX.
        # Only the disposable input tree contains a link to the child's pipe.
        args, self.cwd, self.out, self.deps, *options = stage(Path(self.temp.name))
        self.isolated = bool(options)
        primary = self.cwd / self.main.name
        if not self.cwd.resolve().is_relative_to(Path(self.temp.name).resolve()) or primary.is_symlink():
            raise ValueError('Expected a disposable source file')
        if self.focus != Path(self.main.name):
            # LaTeX can open an included file twice. Only the main file
            # may be a pipe. Keep the chapter a normal private file, with
            # a hard error if a package reads it ahead of the boundary.
            slot = self.cwd / self.focus
            if not self.isolated or slot.is_symlink() or not slot.resolve().is_relative_to(self.cwd):
                raise ValueError('Expected a private chapter')
            slot.write_bytes(br'\errmessage{Premature chapter read}')
        env = options[0] if options else None
        if (self.isolated and getattr(self, 'original', None) and (self.shared or self.info.sync.boundaries)
                and tex_kernel.enabled()):
            env = tex_kernel.configure(args, self.out, env, parked=True)
            self.kernel = True
            if self.remainder is not None:
                env['OC_XETEX_FOCUS_V1'] = self.focus.as_posix()
                self.chapter_gate = True
        if self.checkpoint:
            if not self.kernel or not self.shared or not self.isolated:
                raise ValueError('Checkpoint requires an isolated native pass')
            primary.write_bytes(self.root_source)
            self.child = self.checkpoint.launch(args, self.cwd, env)
            self.chapter_gate = True
            self.tail = b''
            return
        if not self.chapter_gate:
            primary.unlink()
            primary.symlink_to('/dev/fd/0')
        self.child = subprocess.Popen([args[0], '--only-cached', *args[1:]], cwd=self.cwd,
                                      stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, env=env)
        if self.chapter_gate:
            self.tail = b''
            return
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
        self.watch()

    def watch(self):
        self.lease = object()
        self.timer = threading.Timer(_IDLE_SECONDS, _expire, (self, self.lease))
        self.timer.daemon = True
        self.timer.start()

    def current_time(self):
        now = int(time.time() // 60)
        # A checkpoint is eligible only after checking every source for
        # clock reads. Keep the narrower rule for ordinary preambles.
        return self.minute == now or (
            getattr(self, 'original', None) is not None and self.clock_free
            and (now == self.minute + 1 or (self.checkpoint and now > self.minute))
            and now // 1440 == self.minute // 1440
            and time.localtime(now*60)[:3] == time.localtime(self.minute*60)[:3])

    def matches(self, main, previous, stamp, overlay):
        if (self.main != main or self.info is not previous or not stamp
                or not self.current_time()
                or self.child.poll() is not None):
            return False
        key = str(main.parent / self.focus)
        return (_other_files(stamp, key) == _other_files(previous.stamp, key)
                and _other_files(overlay, self.focus) == self.overlay)

    def close(self):
        if self.parsed or self.pending:
            from . import tex_reserve
            tex_reserve.collect(self)
            tex_reserve.finish_refill(self)
        for standby in self.spares:
            standby.close()
        self.spares = ()
        self.stop_feeding()
        if self.timer:
            self.timer.cancel()
            self.timer = None
        if self.checkpoint:
            self.checkpoint.close()
            self.child = None
        if self.child:
            with suppress(OSError):
                if self.child.poll() is None:
                    self.child.kill()
            with suppress(OSError, subprocess.TimeoutExpired):
                self.child.wait(timeout=1)
            with suppress(OSError):
                self.child.stdin.close()
        if self.prepared_pdf is not None:
            self.prepared_pdf.close()
            self.prepared_pdf = None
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


def _chapter(main, focus, stamp, overlay):
    """Only park a single literal input, never a repeated or dynamic reader."""
    if (focus.is_absolute() or '..' in focus.parts or focus.suffix.lower() != '.tex'
            or not re.fullmatch(r'[\w./-]{1,256}', focus.as_posix())):
        return
    path = main.parent / focus
    if str(path) not in stamp or stamp[str(path)][0] == 'dir':
        return
    raw = focus.with_suffix('').as_posix().encode()
    literal = re.compile(br'(?m)^[ \t]*\\input\{' + re.escape(raw) + br'(?:\.tex)?\}[ \t]*(?:%[^\n]*)?\r?$')
    count = 0
    for name in stamp:
        if not name.lower().endswith(_INPUTS):
            continue
        rel = Path(name).relative_to(main.parent)
        text = overlay.get(rel)
        if text is None:
            text = Path(name).read_bytes()
        if raw in text:
            count += len(literal.findall(text))
            remaining = literal.sub(b'', text)
            if raw + b'.tex' in remaining or b'{' + raw + b'}' in remaining:
                return
    if count == 1:
        return overlay[focus] if focus in overlay else path.read_bytes()


def prepare(main, info, overlay, stage, edit_line=None, *, focus=None):
    """Create an isolated candidate. It cannot serve requests until published."""
    if (os.name != 'posix' or os.environ.get('OPENCOCONUT_PREAMBLE') == '0'
            or not hardware.profile()['standby'] or not info.graph or not info.comparable
            or info.strict or (focus is None and info.minute != int(time.time() // 60))
            or not Path('/dev/fd').is_dir()):
        return
    worker = None
    try:
        source = _source(main, overlay)
        clock_reads = []
        # Chapters count toward the size threshold even with a small root.
        total = sum(v[2] for path, v in info.stamp.items()
                    if path.lower().endswith('.tex') and v[0] != 'dir')
        if (total < 16384 or len(source) > _MAX_SOURCE or source.startswith(b'\xef\xbb\xbf')
                or source.count(br'\begin{document}') != 1 or br'\endinput' in source
                or _main_sensitive(main, source, overlay)
                or not _other_inputs_safe(main, info.stamp, overlay, clock_reads=clock_reads)):
            return
        target = focus or Path(main.name)
        if target == Path(main.name):
            # Title and abstract edits can happen before the body, even
            # when we don't yet have a cursor hint from an earlier edit.
            if edit_line is None and total >= 256 * 1024:
                early = re.search(br'(?m)^[ \t]*\\(?:abstract|title)\{', source)
                if early and early.start() < source.index(br'\begin{document}'):
                    edit_line = source.count(b'\n', 0, early.start()) + 1
            prefix = _prefix(source, edit_line, hardware.profile()['prefixBytes'])
            if not prefix:
                return
            body = source
        else:
            body = _chapter(main, target, info.stamp, overlay)
            if not body or len(body) > _MAX_SOURCE or body.startswith(b'\xef\xbb\xbf'):
                return
            prefix = _prefix(source, None)
            if not prefix:
                return
        worker = _Pass(main, info, overlay, prefix, body, target)
        worker.clock_free = not clock_reads and not page_checkpoint._CLOCK.search(source)
        worker.remainder = source[len(prefix):] if target != Path(main.name) else None
        # A large multi-file manuscript may still have several seconds of
        # body typesetting left after a short prefix. Avoid timing out and
        # then doing all that work twice. Saves still cancel immediately.
        worker.long_report = total >= 256 * 1024 and _SUPPLIED_BBL in source
        worker.timeout = 10 if worker.long_report else 5
        if worker.clock_free:
            page_checkpoint.arm(worker, source, body, overlay)
        worker.start(stage)
        if worker.kernel:
            page_checkpoint.prepare_blocks(worker)
            if worker.chapter_gate:
                path = main.parent / target
                with path.open('rb') as stream:
                    worker.disk_body = stream.read(_MAX_SOURCE + 1)
            from . import compiler, page_pdf
            with compiler._CACHE_LOCK:
                entry = compiler._cache.lookup(main)
                original = entry.export() if entry and entry.metadata is info else None
            if original:
                try:
                    worker.prepared_pdf = page_pdf.prepare(original)
                finally:
                    original.unlink(missing_ok=True)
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
            if worker.shared:
                from . import tex_reserve
                tex_reserve.schedule(worker)
        except RuntimeError:
            worker.close()


def start(main, info, overlay, stage, edit_line=None):
    publish(prepare(main, info, overlay, stage, edit_line), info)


def covers(main, previous, stamp, overlay, source):
    """Skip a prefix proof only when a short full pass is already available."""
    with _lock:
        if _consuming and _consuming.info is previous:
            return not _consuming.long_report or getattr(_consuming, 'stopping', False)
        if not _idle or not _idle.matches(main, previous, stamp, overlay):
            return False
        if getattr(_idle, 'original', None) and stamp != previous.stamp:
            return True
        return not _idle.long_report and source.startswith(_idle.prefix)


def _release(worker):
    global _consuming
    with _lock:
        _consuming = None
        if _idle is worker:  # Verified snapshot returned to the next edit.
            return
    retire(worker)


def retire(worker):
    # An invalidated standby and a consumed pass both own private trees.
    # Keep the deletion queue bounded even under rapid switching.
    if worker.kernel and _reaping.acquire(False):
        try:
            _reaper.submit(worker.close).add_done_callback(lambda _: _reaping.release())
            return
        except RuntimeError:
            _reaping.release()
    worker.close()


def saved_chapter(main, previous, stamp):
    """Reuse the isolated raster and compatibility overlays for a literal edit.

    Match the original on-disk bytes, not just the transformed chapter. Only
    edits for which the trial path can patch the same literal lines qualify.
    """
    with _lock:
        worker = _idle
        # An opening checkpoint holds the root document but has never
        # selected a chapter. It cannot supply a chapter body for a root edit.
        if (not worker or not (worker.chapter_gate or worker.shared) or worker.remainder is None
                or not stamp or not worker.matches(main, previous, stamp, worker.overlay)):
            return
        focus = worker.focus
    path = main.parent / focus
    key = stamp.get(str(path))
    if not key or key[0] == 'dir' or key[2] > _MAX_SOURCE:
        return
    try:
        with path.open('rb') as stream:
            data = stream.read(_MAX_SOURCE + 1)
        if (len(data) == key[2] and len(worker.disk_body) <= _MAX_SOURCE
                and previous.graph and previous.graph.sources.get(str(path)) == hashlib.sha256(worker.disk_body).digest()):
            return trial_overlay(main, previous, focus, worker.disk_body, data)
    except OSError:
        return


def select(main, info, focus):
    """The compiler lock serializes selection and consumption."""
    from . import tex_reserve
    with _lock:
        return bool(_idle and _idle.shared and _idle.main == main and _idle.info is info
                    and tex_reserve.select(_idle, focus))


def advance(main, previous, info, overlay):
    from . import tex_reserve
    # A consumed pass is owned by the current build's ExitStack. Neither
    # expiry nor a concurrent focus request can free it during this handoff.
    worker = _consuming
    return (worker and worker.main == main and worker.info is previous
            and tex_reserve.advance(worker, info, overlay))


def ready(main, info, focus):
    with _lock:
        return bool(_idle and _idle.main == main and _idle.info is info and _idle.isolated
                    and _idle.focus == focus and _idle.current_time()
                    and _idle.child.poll() is None)


def trial_overlay(main, info, focus, old, text):
    """Reuse a private input tree only for an exact, literal source change."""
    with _lock:
        worker = _idle
        if (not worker or worker.main != main or worker.info is not info
                or not worker.isolated or worker.focus != focus or not getattr(worker, 'original', None)):
            return
    try:
        data = page_checkpoint.trial_source(worker.original, old, text)
        if data:
            return {**worker.overlay, focus: data}
    except (ValueError, UnicodeError):
        return


def take(main, previous, stamp, overlay, job, stack, on_match=None, *, trial=None, finish_page=None, refill=None):
    """Finish with the *current* body. The caller still verifies every auxiliary."""
    global _idle, _consuming
    with _lock:
        if trial is not None and (not _idle or not _idle.isolated or _idle.focus != trial):
            return
        worker, _idle = _idle, None
        if not worker:
            return
        worker.timer.cancel()
    try:
        if worker.shared:
            from . import tex_reserve
            holder = worker
            worker = tex_reserve.closest(holder)
            # Keep a still-running parse of this exact PDF generation
            # alive during the fork. Never wait on it in the edit path.
            if not worker.checkpoint or not holder.parsed or holder.parsed.done():
                tex_reserve.collect(holder, worker)
        if not worker.matches(main, previous, stamp, overlay):
            return
        focus = worker.focus
        data = overlay.get(focus)
        if data is None:
            with (main.parent / focus).open('rb') as stream:
                data = stream.read(_MAX_SOURCE + 1)
        sensitive = (_main_sensitive(main, data, overlay) if focus == Path(main.name) else
                     _sensitive(main, data))
        if (len(data) > _MAX_SOURCE or br'\endinput' in data or sensitive
                or (worker.clock_free and page_checkpoint._CLOCK.search(data))
                or worker.loads != _LOADS.findall(data)):
            return
        if worker.checkpoint:
            if worker.remainder is None or not finish_page:
                return
            worker.checkpoint.prepare(worker, job.check)
        planned = None
        if finish_page and worker.isolated:
            try:
                planned = page_checkpoint.plan(worker, data)
            except (ValueError, OverflowError, page_checkpoint.zlib.error):
                pass
        if worker.shared and not planned:
            return
        if not planned and worker.remainder is None and not data.startswith(worker.prefix):
            return
        # Stop the nonblocking writer before Job.finish switches the same
        # descriptor to blocking mode. Send the unsent suffix exactly once.
        worker.stop_feeding()
        if worker.remainder is None:
            body = worker.tail + data[len(worker.prefix):]
        else:
            # Install exactly the reviewed/saved bytes before releasing
            # the main stream. Repeated reads see the same contents.
            slot = worker.cwd / focus
            with tempfile.NamedTemporaryFile(dir=slot.parent, delete=False) as copy:
                copy.write(data)
            os.replace(copy.name, slot)
            body = worker.tail + worker.remainder
        if planned:
            body = worker.tail + planned.body
            worker.stopping = True
        if worker.chapter_gate:
            body = b'G'
        if not body:
            return
        with _lock:
            _consuming = worker
        # After a writing pause the next pass can use idle time instead of
        # competing with the PDF that the user is currently waiting for.
        if planned and worker.shared and refill and not worker.checkpoint:
            refill(worker, data)
        if worker.checkpoint:
            code = job.restore(worker.checkpoint, timeout=worker.timeout)
            if worker.parsed:
                tex_reserve.collect(worker, worker)
                if worker.layout and worker.layout[0] == planned.raw:
                    planned = planned._replace(prepared=worker.prepared_pdf, chunks=worker.chunks)
        elif not planned and on_match and hardware.profile()['parallel'] and time.monotonic() - worker.ready_at < _RAPID_SECONDS:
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
            if planned:
                # A stopped engine can never satisfy the regular probe path.
                result = finish_page(result, planned)
                if not result:
                    return
            stack.callback(_release, worker)
            worker = None
            return result
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        if worker:
            _release(worker)
