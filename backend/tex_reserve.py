"""Late binding for isolated XeTeX runs on large, multi-file projects.

An edit can be saved before the browser's file-focus hint reaches the server.
Keep an exact, bounded baseline of editable chapter bytes and allow a small
number of single-use processes to load the common preamble while the last
pass is running. Nothing advances past the pipe until a build owns the pass.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace

from . import build_graph, hardware, page_checkpoint, page_pdf, preamble, tex_kernel

_LIMIT = 2 * 1024 * 1024
_preparing = threading.BoundedSemaphore(1)
_refilling = threading.BoundedSemaphore(1)
_refill_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-reserve')
_preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-map')


def _parse(main, info):
    from . import compiler
    try:
        raw = page_checkpoint._unpack(info.sync)
        result = SimpleNamespace(layout=(raw, page_checkpoint._pages(raw)), pdf=None)
        page_checkpoint.prepare_blocks(result)
        with compiler._CACHE_LOCK:
            entry = compiler._cache.lookup(main)
            original = entry.export() if entry and entry.metadata is info else None
        if original:
            try:
                result.pdf = page_pdf.prepare(original)
            finally:
                original.unlink(missing_ok=True)
        return result
    except (ValueError, OSError, page_checkpoint.zlib.error):
        return None


def schedule(worker):
    """At most one map in-flight, tied to the exact PDF generation."""
    if _preparing.acquire(False):
        try:
            worker.parsed = _preview_pool.submit(_parse, worker.main, worker.info)
            worker.parsed.add_done_callback(lambda _: _preparing.release())
        except RuntimeError:
            _preparing.release()


def _discard(future):
    if not future.cancelled() and not future.exception():
        assets = future.result()
        if assets and assets.pdf:
            assets.pdf.close()


def collect(holder, target=None):
    # Never block the edit or worker expiry on optional PDF parsing.
    task, holder.parsed = holder.parsed, None
    if not task:
        return
    if target is not None and task.done() and not task.cancelled() and not task.exception():
        assets = task.result()
        if assets:
            target.layout, target.chunks, target.prepared_pdf = assets.layout, assets.chunks, assets.pdf
    else:
        task.cancel()
        task.add_done_callback(_discard)


def snapshot(main, stamp):
    if (not stamp or main.suffix != '.tex' or str(main) not in stamp or not tex_kernel.enabled()
            or not hardware.profile()['standby'] or os.environ.get('OPENCOCONUT_PREAMBLE') == '0'):
        return
    files = [(Path(k), v[2]) for k, v in stamp.items() if v[0] != 'dir' and k.endswith('.tex')]
    if not (2 <= len(files) <= 512 and 16384 <= sum(n for _, n in files) <= _LIMIT):
        return
    try:
        result = {}
        for path, size in files:
            with open(path, 'rb', opener=build_graph._open_source) as stream:
                raw = stream.read(size + 1)
            if len(raw) != size:
                return
            result[path.relative_to(main.parent)] = raw
        return result
    except (ValueError, OSError):
        return


def changed(main, info, stamp):
    if not (getattr(info, 'chapters', None) and info.graph and info.stamp and stamp and stamp.keys() == info.stamp.keys()):
        return
    delta = [key for key in stamp if stamp[key] != info.stamp[key]]
    if len(delta) != 1 or delta[0] == str(main):
        return
    name = delta[0]
    if stamp[name][0] == 'dir' or stamp[name][2] > _LIMIT:
        return
    rel = Path(name).relative_to(main.parent)
    old = info.chapters.get(rel)
    if old and info.graph.sources.get(name) == hashlib.sha256(old).digest():
        return rel


def start(main, stamp, chapters, overlay, seed, job, *, count=None):
    try:
        return _start(main, stamp, chapters, overlay, seed, job, count)
    except (ValueError, OSError):
        return None


def _start(main, stamp, chapters, overlay, seed, job, count):
    """Prepare isolated inputs with exact draft auxiliaries. Publish only
    if the final pass produced identical auxiliary bytes and a valid trace.
    """
    from .voice_check import isolated_pass
    profile = hardware.profile()
    if (not chapters or not seed or not tex_kernel.enabled() or not profile['standby']
            or os.environ.get('OPENCOCONUT_PREAMBLE') == '0' or not Path('/dev/fd').is_dir()
            or not page_pdf.available()):
        return
    if sum(v[2] for v in stamp.values() if v[0] != 'dir') > 32 * 1024 * 1024:
        return
    if count is None:
        if (not profile['parallel'] or profile.get('memoryMiB', 0) < 8192
                or sum(map(len, chapters.values())) < 256 * 1024):
            return
        count = 3 if profile.get('memoryMiB', 0) >= 16384 and profile.get('cores', 0) >= 8 else 1
    root = Path(main.name)
    source = overlay.get(root, chapters[root])
    prefix = preamble._prefix(source, None)
    if (not prefix or source.startswith(b'\xef\xbb\xbf') or source.count(br'\begin{document}') != 1
            or br'\endinput' in source or br'\ocBoundaryEnd' in source
            or preamble._main_sensitive(main, source, overlay) or page_checkpoint._CLOCK.search(source)):
        return
    pending = []
    try:
        clocks, extra = [], {}
        if not preamble._other_inputs_safe(main, stamp, overlay, clock_reads=clocks, extra=extra) or clocks:
            return
        gate = page_checkpoint._abstract_gate(main, source, stamp, overlay)
        # Keep the common gate for edits near the start. On larger systems
        # let one sibling consume the opening chapter(s) in parallel, so
        # jumping past a dense first section needn't run those tables again.
        entries = [m.start() for m in page_checkpoint._INPUT.finditer(source)
                   if len(gate or prefix) < m.start() < page_checkpoint._LIMIT]
        ahead = source[:entries[max(1, len(entries)//8)]] if count >= 3 and len(entries) >= 2 else None
        for slot in range(count):
            forward = ahead if slot == count-1 else None
            worker = preamble._Pass(main, None, overlay, forward or gate or prefix, source, root)
            worker.forward = bool(forward)
            worker.staged_stamp = stamp
            pending.append(worker)
            worker.shared = True
            worker.original = worker.root_source = source
            worker.deferred_abstract = bool(gate)
            worker.clock_free = worker.long_report = True
            worker.timeout = 10
            worker.remainder = None
            worker.overrides = overlay
            worker.extra = extra
            worker.start(lambda d: isolated_pass(main, root, seed, overlay, d, stamp, job))
        first = pending.pop(0)
        first.spares, pending = pending, []
        return first
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return
    finally:
        for worker in pending:
            worker.close()


def bind(worker, info):
    if (not worker or not info.sync or not info.sync.boundaries or not info.graph
            or not info.chapters or not info.comparable or not info.rules or info.strict
            or not worker.current_time() or worker.child.poll() is not None):
        return False
    worker.info = info
    return True


def select(worker, focus):
    try:
        return _select(worker, focus)
    except (ValueError, OSError):
        return False


def _select(worker, focus):
    """Change only the pending body. No pipe writes or process restarts
    during focus changes. Cross-check the on-disk snapshot at consumption.
    """
    if (not worker.shared or not worker.current_time() or worker.child.poll() is not None
            or focus.as_posix() not in worker.info.rules):
        return False
    if focus == worker.focus:
        return True
    root = Path(worker.main.name)
    sources = worker.info.chapters
    if focus not in sources:
        return False
    if focus == root:
        data, rest = worker.root_source, None
    else:
        overlay = {**worker.extra, **sources, **worker.overrides}
        body = preamble._chapter(worker.main, focus, worker.info.stamp, overlay)
        gate = page_checkpoint._chapter_gate(worker.main, worker.root_source, focus, worker.info.stamp, overlay)
        if (not gate or not gate.startswith(worker.prefix) or not body or body.startswith(b'\xef\xbb\xbf')
                or br'\endinput' in body or preamble._sensitive(worker.main, body)):
            return False
        data, rest = body, worker.root_source[len(worker.prefix):]
    worker.disk_body = sources[focus]
    worker.original, worker.remainder = data, rest
    worker.focus, worker.loads = focus, preamble._LOADS.findall(data)
    worker.overlay = preamble._other_files(worker.overrides, focus)
    return True


def closest(worker):
    """Only the owner of an untimed worker may pick a later safe gate."""
    if worker.shared and worker.remainder is not None:
        for alternate in worker.spares:
            if (alternate.forward and bind(alternate, worker.info)
                    and select(alternate, worker.focus) and select(worker, Path(worker.main.name))):
                worker.spares.remove(alternate)
                alternate.spares, worker.spares = [worker, *worker.spares], ()
                return alternate
    return worker


def refill(worker, stamp, overlay, seed, job):
    """Copy inputs concurrently. A slow disk cannot delay the current PDF."""
    profile = hardware.profile()
    if (not worker.shared or not worker.remainder or not worker.info.chapters
            or not profile['parallel'] or profile.get('memoryMiB', 0) < 8192
            or sum(map(len, worker.info.chapters.values())) < 256 * 1024
            or len(worker.spares) >= 2 or not _refilling.acquire(False)):
        return
    try:
        worker.pending = _refill_pool.submit(start, worker.main, stamp, worker.info.chapters,
                                             overlay, seed, job, count=1)
        worker.pending.add_done_callback(lambda _: _refilling.release())
    except RuntimeError:
        _refilling.release()


def _discard_worker(task):
    if not task.cancelled() and not task.exception() and task.result():
        task.result().close()


def finish_refill(worker, *, adopt=False):
    task, worker.pending = worker.pending, None
    if not task:
        return
    if adopt and task.done() and not task.cancelled() and not task.exception():
        if task.result():
            worker.spares = [*worker.spares, task.result()]
    else:
        task.cancel()
        task.add_done_callback(_discard_worker)


def advance(consumed, info, overlay):
    """Carry unused passes across a verified one-chapter edit. Each has an
    independent input tree. Only unopened chapters can be updated this way.
    """
    finish_refill(consumed, adopt=True)
    if not consumed.spares or consumed.remainder is None:
        return False
    focus = consumed.focus
    if (not info.chapters or changed(consumed.main, consumed.info, info.stamp) != focus
            or not info.graph or not info.graph.sources.get(str(consumed.main.parent / focus))
            or consumed.overlay != preamble._other_files(overlay, focus)):
        return False
    try:
        # A speculative pass past the first chapter might have seen
        # the old bytes already. Never carry it to a different revision.
        for standby in list(consumed.spares):
            if standby.forward and standby.staged_stamp != info.stamp:
                consumed.spares.remove(standby)
                standby.close()
        if not consumed.spares:
            return False
        for standby in consumed.spares:
            if not bind(standby, info):
                return False
            if standby.staged_stamp == info.stamp:
                continue
            slot = standby.cwd / focus
            if slot.is_symlink() or not slot.is_file() or not slot.resolve().is_relative_to(standby.cwd):
                return False
            slot.write_bytes(overlay.get(focus, info.chapters[focus]))
            standby.overrides = overlay
            standby.overlay = preamble._other_files(overlay, Path(standby.main.name))
        first = consumed.spares.pop(0)
        first.spares, consumed.spares = consumed.spares, ()
        preamble.publish(first, info)
        return True
    except (OSError, ValueError):
        return False


def recover(main, info, stamp, focus, overlay, warm, job):
    """Recover a missed focus hint only for an untransformed literal edit."""
    if (focus in overlay or not info.sync or not info.sync.boundaries or not info.comparable
            or focus.as_posix() not in info.rules):
        return
    try:
        with open(main.parent / focus, 'rb', opener=build_graph._open_source) as stream:
            updated = stream.read(_LIMIT + 1)
        old = info.chapters[focus]
        if len(updated) > _LIMIT or not page_checkpoint.trial_source(old, old, updated):
            return
        worker = start(main, stamp, info.chapters, overlay, warm, job, count=1)
        if worker:
            try:
                if bind(worker, info) and select(worker, focus):
                    preamble.publish(worker, info)
                    worker = None
            finally:
                if worker:
                    worker.close()
    except (OSError, ValueError):
        return
