"""Late binding for isolated XeTeX runs on large, multi-file projects.

An edit can be saved before the browser's file-focus hint reaches the server.
Keep an exact, bounded baseline of editable chapter bytes and allow a small
number of isolated processes to load the common preamble during the final
pass. Compatible engines can also retain a pair of input checkpoints.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace

from . import build_graph, hardware, page_checkpoint, page_pdf, preamble, tex_kernel, tex_snapshot

_LIMIT = 2 * 1024 * 1024
_preparing = threading.BoundedSemaphore(1)
_refilling = threading.BoundedSemaphore(1)
_refill_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-reserve')
_preview_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tex-map')


def _parse(main, info, persist=False):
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
                if persist:
                    from . import checkpoint_store
                    checkpoint_store.save(main, info, entry.seed, original)
            finally:
                original.unlink(missing_ok=True)
        return result
    except (ValueError, OSError, page_checkpoint.zlib.error):
        return None


def schedule(worker):
    """At most one map in-flight, tied to the exact PDF generation."""
    if _preparing.acquire(False):
        try:
            persist = bool(getattr(worker, 'checkpoint', None) and not getattr(worker, 'resumed', False))
            worker.parsed = _preview_pool.submit(_parse, worker.main, worker.info, persist)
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


class Launch:
    """Prepare the first workers alongside the final TeX pass, never ahead of
    validated draft input. Taking the result is a nonblocking ownership transfer.
    """
    task = None

    def __init__(self, main, stamp, chapters, overlay, seed, job):
        if _refilling.acquire(False):
            try:
                self.task = _refill_pool.submit(start, main, stamp, chapters, overlay, seed, job)
                self.task.add_done_callback(lambda _: _refilling.release())
            except RuntimeError:
                _refilling.release()

    def take(self):
        task = self.task
        if task and task.done() and not task.cancelled() and not task.exception():
            self.task = None
            return task.result()

    def close(self):
        task, self.task = self.task, None
        if task:
            task.cancel()
            task.add_done_callback(_discard_worker)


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
            or os.environ.get('OPENCOCONUT_PREAMBLE') == '0' or not Path('/dev/fd').is_dir()):
        return
    if sum(v[2] for v in stamp.values() if v[0] != 'dir') > 32 * 1024 * 1024:
        return
    initial = count is None
    if initial:
        count = hardware.reserve_capacity(profile)
        if not count or sum(map(len, chapters.values())) < 256 * 1024:
            return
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
        ahead = source[:entries[(len(entries)+7)//8]] if len(entries) >= 2 else None
        checkpoint = None
        if initial:
            checkpoint = tex_snapshot.candidate(main, source, stamp, {**extra, **chapters, **overlay},
                                                entries, ahead if count >= 2 else None)
            if checkpoint:
                count = 1
        for slot in range(count):
            forward = ahead if initial and count >= 2 and slot == count-1 else None
            opening = source[:entries[0]] if entries and slot == 1 else None
            worker = preamble._Pass(main, None, overlay, forward or opening or gate or prefix, source, root)
            worker.checkpoint = checkpoint
            if checkpoint:
                worker.prefix = source[:entries[0]]
            worker.forward = bool(forward)
            worker.ahead = ahead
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
        # Cold loading the optional native PDF module can hold the Python
        # interpreter lock. Let the final typesetter start independently.
        if not page_pdf.available():
            return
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
        worker.use_later = bool(getattr(worker, 'ahead', None) and gate.startswith(worker.ahead))
        data, rest = body, worker.root_source[len(worker.prefix):]
    worker.disk_body = sources[focus]
    worker.original, worker.remainder = data, rest
    worker.focus, worker.loads = focus, preamble._LOADS.findall(data)
    worker.overlay = preamble._other_files(worker.overrides, focus)
    return True


def closest(worker):
    """Only the owner of an untimed worker may pick a later safe gate."""
    # A refill can finish while the last PDF is travelling to WebKit.
    # Give it until the next real edit, without blocking either request.
    if worker.pending:
        finish_refill(worker, adopt=True)
    if worker.shared and worker.remainder is not None:
        for alternate in worker.spares:
            if (alternate.forward and bind(alternate, worker.info)
                    and select(alternate, worker.focus) and select(worker, Path(worker.main.name))):
                worker.spares.remove(alternate)
                alternate.spares, worker.spares = [worker, *worker.spares], ()
                return alternate
    return worker


def _replace_chapter(standby, focus, data, stamp, overlay):
    # The worker owns a private tree. Do not follow a replaced path.
    slot = standby.cwd / focus
    if slot.is_symlink() or not slot.is_file() or not slot.resolve().is_relative_to(standby.cwd):
        raise ValueError('Expected an isolated chapter')
    slot.write_bytes(data)
    standby.overrides = overlay
    standby.overlay = preamble._other_files(overlay, Path(standby.main.name))
    standby.staged_stamp = stamp


def _push_ahead(worker, stamp, overlay, data):
    """Let a spare that has already loaded LaTeX read the opening chapter.

    Only commit input to this private pipe after installing the current
    source. A failed build discards all such passes. Binding to another
    revision requires an unchanged prefix and the exact new input stamp.
    """
    if len(worker.spares) < 2 or any(w.forward for w in worker.spares):
        return
    spare = worker.spares[0]
    gate = spare.ahead
    if (not gate or not gate.startswith(spare.prefix) or spare.writer or spare.tail
            or len(gate) - len(spare.prefix) > 16384 or spare.child.poll() is not None):
        return
    try:
        _replace_chapter(spare, worker.focus, data, stamp, overlay)
        body = gate[len(spare.prefix):]
        # The pipe is nonblocking. Never pause a real edit on a speculative
        # write, even when a long prefix exceeds the kernel pipe capacity.
        sent = os.write(spare.child.stdin.fileno(), body)
        spare.tail = body[sent:]
        spare.prefix = gate
        spare.forward = True
    except (OSError, ValueError):
        worker.spares.remove(spare)
        spare.close()


def refill(worker, stamp, overlay, seed, job, data):
    """Copy inputs concurrently. A slow disk cannot delay the current PDF."""
    profile = hardware.profile()
    if (not worker.shared or not worker.remainder or not worker.info.chapters
            or not profile['parallel'] or profile.get('memoryMiB', 0) < 8192
            or sum(map(len, worker.info.chapters.values())) < 256 * 1024
            or not _refilling.acquire(False)):
        return
    try:
        capacity = hardware.reserve_capacity(profile)
        # Prefixes beyond the updated chapter have seen the previous
        # revision. The oldest remaining spare has had the most time to
        # load packages. Move it forward while the current pass runs.
        for spare in list(worker.spares):
            if spare.forward:
                worker.spares.remove(spare)
                preamble.retire(spare)
        while len(worker.spares) > capacity:
            preamble.retire(worker.spares.pop())
        count = min(2, capacity - len(worker.spares))
        if not count:
            _refilling.release()
            return
        if capacity >= 4:
            _push_ahead(worker, stamp, overlay, data)
        worker.pending = _refill_pool.submit(start, worker.main, stamp, worker.info.chapters,
                                             overlay, seed, job, count=count)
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
            first = task.result()
            worker.spares = [*worker.spares, first, *first.spares]
            first.spares = ()
    else:
        task.cancel()
        task.add_done_callback(_discard_worker)


def advance(consumed, info, overlay):
    """Carry unused passes across a verified one-chapter edit. Each has an
    independent input tree. Only unopened chapters can be updated this way.
    """
    if consumed.pending and consumed.pending.done():
        finish_refill(consumed, adopt=True)
    restoring = getattr(consumed, 'checkpoint', None)
    if (not consumed.spares and not restoring) or consumed.remainder is None:
        return False
    focus = consumed.focus
    if (not info.chapters or changed(consumed.main, consumed.info, info.stamp) != focus
            or not info.graph or not info.graph.sources.get(str(consumed.main.parent / focus))
            or consumed.overlay != preamble._other_files(overlay, focus)):
        return False
    try:
        if restoring:
            if not hardware.reserve_capacity(hardware.profile()) or not bind(consumed, info):
                return False
            # The full PDF and its auxiliaries have been accepted. Preserve
            # only the exact private tree that produced this new generation.
            consumed.resumed = False
            consumed.overrides = overlay
            consumed.staged_stamp = info.stamp
            consumed.prepared_pdf = consumed.layout = None
            consumed.chunks = ()
            consumed.focus = None
            if not select(consumed, Path(consumed.main.name)):
                return False
            (consumed.out.parent / 'limit.bin').unlink(missing_ok=True)
            restoring.prefetch()
            preamble.publish(consumed, info)
            return True
        # A speculative pass past the first chapter might have seen
        # the old bytes already. Never carry it to a different revision.
        for standby in list(consumed.spares):
            if standby.forward and standby.staged_stamp != info.stamp:
                consumed.spares.remove(standby)
                preamble.retire(standby)
        if not consumed.spares:
            return False
        for standby in consumed.spares:
            if not bind(standby, info):
                return False
            if standby.staged_stamp == info.stamp:
                continue
            _replace_chapter(standby, focus, overlay.get(focus, info.chapters[focus]), info.stamp, overlay)
        consumed.spares.sort(key=lambda s: s.forward)
        if consumed.spares[0].forward:
            return False
        first = consumed.spares.pop(0)
        first.spares, consumed.spares = consumed.spares, ()
        first.pending, consumed.pending = consumed.pending, None
        preamble.publish(first, info)
        return True
    except (OSError, ValueError):
        return False


def rearm(main, info, stamp, focus, overlay, seed, job):
    """Recreate an expired session, including when a save beats the focus hint."""
    if (not getattr(info, 'chapters', None) or focus == Path(main.name)
            or not tex_snapshot.supported()):
        return False
    worker = start(main, stamp, info.chapters, overlay, seed, job)
    if not worker:
        return False
    try:
        if worker.checkpoint and bind(worker, info) and select(worker, focus):
            preamble.publish(worker, info)
            worker = None
            return True
    finally:
        if worker:
            worker.close()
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
        if rearm(main, info, stamp, focus, overlay, warm, job):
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
