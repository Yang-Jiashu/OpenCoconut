"""Serialized full builds, one optional page proof and bounded local caches."""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple, Optional

from .paths import engine_path
from .build_cache import BuildCache
from . import build_graph, hardware, stage_plan, tex_compat
from . import page_checkpoint, pdf_speed, preamble, table_pass
from . import checkpoint_store, cold_start, reference_seed, synctex, tex_kernel, tex_reserve

_ENGINE = engine_path().resolve()
_LOCK = threading.Lock()
_PROOF_LOCK = threading.Lock()
_CACHE_LOCK = threading.Lock()
_SYNC_LOCK = threading.Lock()
_LABEL_LOCK = threading.Lock()
_AUX = ('.aux', '.toc', '.out', '.lof', '.lot', '.nav', '.snm', '.brf')
_CACHE_LIMIT = 8 * 1024 * 1024
_cache = BuildCache()
# A verified edit is private until the same editor has saved exactly those
# bytes. Never publish a suggestion as the current PDF, even transiently.
_checked = BuildCache(max_projects=1)


class Build(NamedTuple):
    # A missing path means the browser already displays these exact bytes.
    path: Optional[Path]
    etag: Optional[str]
    notes: tuple = ()
    reused: bool = False
    refresh: bool = False
    sync: Optional[str] = None
    replay: str = ""
    incremental: int = 0
    snapshot_run: int = 0


class RenderProfile(NamedTuple):
    """Staging steps used for this edition, including any native retry."""
    images: bool = True
    tables: bool = True

    def compatible(self, other, main, overlay):
        # Table staging only applies to a supplied bibliography. Regular
        # manuscripts can still warm a worker after a noninteractive build.
        return self.images == other.images and (
            self.tables == other.tables or not preamble.supplied_bbl(main, overlay))


class _LastBuild(NamedTuple):
    comparable: bool
    stamp: Optional[dict]
    minute: int
    notes: tuple
    strict: bool
    sync: Optional[synctex.Index] = None
    graph: Optional[build_graph.Graph] = None
    rules: frozenset = frozenset()
    chapters: Optional[dict] = None
    profile: RenderProfile = RenderProfile()


class _CheckedEdit(NamedTuple):
    base: _LastBuild
    client: str
    target: str
    digest: bytes
    minute: int
    rules: frozenset
    index: synctex.Index
    comparable: bool


def sync_map(main: Path, token):
    return _build_map(main, token, lambda entry, path: synctex.mapping(entry.metadata.sync, path),
                      lock=_SYNC_LOCK)


def trial_inputs(main: Path, notes):
    """Bind the auxiliary files and drawing profile to one unedited edition."""
    with _CACHE_LOCK:
        entry = _cache.lookup(main)
    if (entry and not entry.metadata.strict and entry.metadata.notes == notes
            and entry.metadata.stamp and entry.metadata.stamp == _stamp(main.parent)):
        return entry.seed or {}, entry.metadata.profile
    return {}, RenderProfile()


def trial_seed(main: Path, notes):
    return trial_inputs(main, notes)[0]


def trial_base(main, files):
    """Only a complete prior build with the same isolated inputs can qualify."""
    with _CACHE_LOCK:
        entry = _cache.lookup(main)
    info = entry and entry.metadata
    if not (info and info.graph and info.sync and info.stamp and not info.strict and entry.seed):
        return None
    # The trial excludes private/hidden paths. A different namespace can
    # change TeX lookup even if none of the previously read files changed.
    actual = {str(main.parent / name) for name in files}
    if actual != {path for path, key in info.stamp.items() if key[0] != 'dir'}:
        return None
    return info if info.stamp == _stamp(main.parent) else None


def remember_trial(main, base, client, target, text, minute, work, incremental=None):
    """Save the offline engine's own PDF, dependencies, auxiliaries and map."""
    if minute != int(time.time() // 60) or base.stamp != _stamp(main.parent):
        return
    out, deps = work / 'out', work / 'deps'
    pdf = out / main.with_suffix('.pdf').name
    try:
        if incremental:
            pdf, index, rules, seed, _ = incremental
        else:
            rules = build_graph.inputs(main, out, deps)
            seed = _snapshot(out, main, deps)
            index = synctex.capture(pdf.with_suffix('.synctex.gz'), work / 'source')
        if not (rules and seed and index and target in rules):
            return
        info = _CheckedEdit(base, client, str(main.parent / target), hashlib.sha256(text).digest(),
                            minute, frozenset(rules), index, bool(incremental) or _can_compare(out, main, seed))
        with _CACHE_LOCK:
            previous = _cache.lookup(main)
            if previous and previous.metadata is base:
                _checked.store(main, pdf, seed, info)
    except (OSError, ValueError):
        pass  # A successful validation remains valid without a reusable copy.


def _checked_edit(main, previous, stamp, minute, client):
    if not (previous and client and stamp):
        return None
    with _CACHE_LOCK:
        entry = _checked.lookup(main)
        if not entry or not entry.etag:
            return None
        info = entry.metadata
        if info.minute != minute or previous.metadata is not info.base:
            _checked.clear()
            return None
    if info.client != client or stamp.keys() != info.base.stamp.keys():
        return None
    if any(info.base.stamp[p] != key for p, key in stamp.items() if p != info.target):
        return None
    try:
        graph = build_graph.capture(main, info.rules, stamp, info.base)
    except (OSError, ValueError):
        return None
    if not graph or graph.sources.get(info.target) != info.digest:
        return None
    return entry, graph


def _promote_trial(main, previous, stamp, minute, job):
    hit = _checked_edit(main, previous, stamp, minute, getattr(job, 'client', None))
    if not hit:
        return None
    entry, graph = hit
    trial = entry.metadata
    with _CACHE_LOCK:
        if _checked.lookup(main) is not entry:
            return None
        pdf = entry.export()
        _checked.clear()
    if not pdf:
        return None
    try:
        job.check()
        if stamp != _stamp(main.parent):
            raise ValueError('项目在编译期间发生变化，请重新编译。')
        info = _LastBuild(trial.comparable, stamp, minute, trial.base.notes, False, trial.index, graph,
                          trial.rules, tex_reserve.snapshot(main, stamp), trial.base.profile)
        with _CACHE_LOCK:
            # The previous version is still useful for an immediate undo.
            # Across a minute boundary it can supply only a marked proof.
            active = _cache.store(main, pdf, entry.seed, info, retain=True)
        return Build(pdf, active.etag, info.notes, True, False, trial.index.token, 'trial')
    except BaseException:
        pdf.unlink(missing_ok=True)
        raise


def figure_labels(main: Path, token):
    from . import voice_figure_labels

    def resolve(entry, path):
        if entry.metadata.stamp is None:
            return {}
        if entry.figure_labels is None:
            entry.figure_labels = voice_figure_labels.read(entry.seed, path.with_suffix('.aux').name)
        return entry.figure_labels

    return _build_map(main, token, resolve, lock=_LABEL_LOCK, stale={'stale': True})


def _build_map(main: Path, token, resolve, *, lock, stale=None):
    """Resolve the current project's opaque build token, independently of PDF bytes."""
    if not isinstance(token, str) or len(token) != 32:
        return {}
    try:
        main = main.resolve(strict=True)
    except (OSError, RuntimeError):
        return {}
    # Serialize large SyncTeX inflates separately from small .aux lookups.
    # Both retain the same file and build identity checks after parsing.
    with lock:
        with _CACHE_LOCK:
            entry = _cache.lookup(main)
        index = entry and entry.metadata.sync
        if not index or token != index.token:
            return {}
        result = resolve(entry, main)
        if entry.metadata.stamp is not None and _stamp(main.parent) != entry.metadata.stamp:
            return stale or {}
        with _CACHE_LOCK:
            return result if _cache.lookup(main) is entry else (stale or {})


def _stamp(root):
    """Watch additions, removals, atomic replacements and external edits too."""
    files = {}
    folders = [root]
    budget = 64 * 1024 * 1024
    try:
        while folders:
            with os.scandir(folders.pop()) as entries:
                for entry in entries:
                    if entry.name == '.opencoconut' and Path(entry.path).parent == root:
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if (len(files) >= 10000 or getattr(info, 'st_reparse_tag', 0)
                            or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))):
                        return None
                    key = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
                    if stat.S_ISDIR(info.st_mode):
                        # A directory's membership is represented by its children.
                        # Windows can refresh a stale directory timestamp mid-run.
                        folders.append(entry.path)
                        key = ('dir',)
                    elif os.name == 'nt':
                        # Read size, identity and mtime from the same open handle
                        # as the contents. FindFirstFile metadata can lag a save.
                        digest = hashlib.sha256()
                        with open(entry.path, 'rb') as stream:
                            current = os.fstat(stream.fileno())
                            if current.st_size > budget or not stat.S_ISREG(current.st_mode):
                                return None
                            for data in iter(lambda: stream.read(256 * 1024), b''):
                                budget -= len(data)
                                if budget < 0:
                                    return None
                                digest.update(data)
                        key = (current.st_dev, current.st_ino, current.st_size,
                               current.st_mtime_ns, digest.digest())
                    files[entry.path] = key
    except OSError:
        return None
    return files


def _local_dependencies(out, deps):
    # Tectonic writes relative inputs under the absolute output prefix in
    # --makefile-rules. Unrecognized layouts and external inputs cannot be
    # reproduced reliably by a shadow tree.
    if not deps.is_file() or deps.stat().st_size > 1024 * 1024:
        return False
    raw = deps.read_bytes().replace(b'\\', b'/')
    if b'../' in raw or b' : ' not in raw or b'/.opencoconut/' in raw.lower():
        return False
    prefix = (out.as_posix() + '/').encode('utf8')
    return all(line.strip().startswith(prefix) for line in raw.splitlines()[1:] if line.strip())


def _snapshot(out, main, deps):
    if not _local_dependencies(out, deps):
        return {}
    budget = _CACHE_LIMIT
    files = {}
    primary = {main.with_suffix(s).name for s in (*_AUX, '.bbl')}
    for path in out.rglob('*'):
        rel = path.relative_to(out)
        if path.suffix != '.aux' and str(rel) not in primary:
            continue
        if not path.is_file() or path.is_symlink():
            continue
        budget -= path.stat().st_size
        if budget < 0 or len(files) >= 512:
            return {}
        files[rel] = path.read_bytes()
    return files


def _layout_stamp(stamp):
    return stamp if os.environ.get('OPENCOCONUT_GRAPH') != '0' else None


def _shadow(root, shadow, files, overlay=None, stamp=None):
    if stage_plan.materialize(root, shadow, files, overlay, stamp):
        return shadow
    # Tectonic reads auxiliary files beside the input, never in --outdir.
    # Link sources and large figures without copying or writing to them.
    shadow.mkdir()
    for rel, data in {**files, **(overlay or {})}.items():
        dest = shadow / rel
        if not (root / rel.parent).is_dir():
            continue
        if rel.suffix == '.bbl' and (root / rel).exists() and not (overlay and rel in overlay):
            continue  # Respect manuscripts with an author-supplied bibliography.
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    folders = [Path('.')]
    links = 0
    copy_only = False
    budget = 48 * 1024 * 1024
    while folders:
        rel = folders.pop()
        sources = list((root / rel).iterdir())
        # A flat workspace can exceed the link limit before a single link is
        # made. Don't create thousands of entries only to tear them all down.
        if len(sources) + links > 2048 + len(files) + len(overlay or {}) + 1:
            raise OSError('Too many links for incremental compilation')
        for source in sources:
            if rel == Path('.') and source.name == '.opencoconut':
                continue
            dest = shadow / rel / source.name
            if dest.is_dir():
                folders.append(rel / source.name)
            elif not dest.exists():
                links += 1
                if links > 2048:
                    raise OSError('Too many links for incremental compilation')
                if not copy_only:
                    try:
                        dest.symlink_to(source, target_is_directory=source.is_dir())
                        continue
                    except (OSError, NotImplementedError):
                        # Some Windows accounts cannot create symlinks. Copy
                        # small workspaces into the disposable shadow instead.
                        copy_only = True
                info = source.lstat()
                if getattr(info, 'st_reparse_tag', 0) or source.is_symlink():
                    raise OSError('Cannot mirror links')
                if source.is_dir():
                    dest.mkdir()
                    folders.append(rel / source.name)
                else:
                    budget -= info.st_size
                    if budget < 0 or not stat.S_ISREG(info.st_mode):
                        raise OSError('Cannot mirror workspace')
                    shutil.copyfile(source, dest)
    return shadow


def _export(pdf):
    # Each response owns its path, even during simultaneous HTTP downloads.
    with tempfile.NamedTemporaryFile(delete=False, suffix='.pdf') as tmp:
        path = Path(tmp.name)
    try:
        os.replace(pdf, path)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def _complete(pdf):
    if not pdf.is_file():
        return False
    with pdf.open('rb') as stream:
        if stream.read(5) != b'%PDF-':
            return False
        stream.seek(max(0, pdf.stat().st_size - 1024))
        return stream.read().rstrip().endswith(b'%%EOF')


def _can_probe(main, seed, overlay, before, now):
    """Skip a speculative pass after a change to BibTeX inputs."""
    if not before or not now:
        return False
    for path in before.keys() | now.keys():
        if path.lower().endswith(('.bib', '.bst')) and before.get(path) != now.get(path):
            return False
    # TeX reads a supplied .bbl in preference to the seed. Compare it
    # before the probe as well as checking all regenerated files afterward.
    source = main.with_suffix('.bbl')
    name = Path(source.name)
    if name not in seed and (str(source) in before or str(source) in now or name in overlay):
        # tex_compat can consume a supplied bibliography as a read-only
        # input. There is no generated .bbl to compare in that case. A
        # parked pass also requires unchanged non-main files and overlays.
        return (str(source) in now and before.get(str(source)) == now[str(source)]
                and Path(main.with_suffix('.aux').name) in seed
                and not any(br'\bibdata' in data for key, data in seed.items() if key.suffix == '.aux')
                and preamble.supplied_bbl(main, overlay))
    if name in overlay:
        return overlay[name] == seed.get(name)
    if not source.exists():
        return True
    expected = seed.get(name)
    try:
        if (not expected or source.is_symlink() or not source.is_file()
                or source.stat().st_size != len(expected)):
            return False
        with source.open('rb') as stream:
            return stream.read(len(expected) + 1) == expected
    except OSError:
        return False


def _can_compare(out, main, seed):
    # A stable .aux without BibTeX is also enough for a parked pass,
    # provided every output is accounted for and no bibliography is pending.
    if Path(main.with_suffix('.aux').name) not in seed:
        return False
    if Path(main.with_suffix('.bbl').name) not in seed and any(
            br'\bibdata' in data for name, data in seed.items() if name.suffix == '.aux'):
        return False
    outputs = {out / main.with_suffix(s).name for s in ('.pdf', '.synctex.gz')}
    return all(p.relative_to(out) in seed or p in outputs
               for p in out.rglob('*') if p.is_file())


def _hidden(main, seed):
    # Never use a leftover auxiliary file when the previous build didn't
    # produce one. An old .brf can inject stale page numbers after a nocite.
    for suffix in _AUX:
        sidecar = main.with_suffix(suffix).name
        if Path(sidecar) not in seed:
            yield '--hide'
            yield sidecar


def _stage(main, warm, mode, tmp, overlay, sync=True, stamp=None):
    tmp.mkdir()
    out = tmp / 'output'
    out.mkdir()
    deps = tmp / 'deps'
    cwd = main.parent
    args = [str(_ENGINE), '--untrusted', '-k']
    if sync:
        args.append('--synctex')
    args.extend(_hidden(main, {} if mode == 'clean' else warm))
    if mode != 'clean' or overlay:
        cwd = _shadow(cwd, tmp.resolve() / 'inputs', {} if mode == 'clean' else warm, overlay, stamp)
    if mode in ('probe', 'verify'):
        args.extend(['-r', '0'])
    args.extend(['--makefile-rules', str(deps), '-o', str(out), '--', main.name])
    return args, cwd, out, deps


def _render_tables(main, stamp, overlay):
    # Keep the exact PGF graphics scopes and transforms on every real pass,
    # including the ones that can supply later page checkpoints. A forced
    # build, strict mode or a failed optimized run uses the original package.
    if stamp and preamble.supplied_bbl(main, overlay):
        table_pass.prepare(main, stamp, overlay, render=True)


def _table_seed(main, stamp, overlay, job, work, deadline):
    """Bootstrap references only. Never publish this worker's layout or maps."""
    if not stamp or str(main.with_suffix('.bbl')) not in stamp:
        return {}
    draft = overlay.copy()
    try:
        if not preamble.supplied_bbl(main, draft) or not table_pass.prepare(main, stamp, draft):
            return {}
        # Generate all labels including .out and nested .aux, but skip
        # font embedding and PDF output until the ordinary convergence run.
        # A bounded source scan can provide provisional label widths for
        # the draft only. Never pass these hints to the publishing engine.
        hints = reference_seed.build(main, stamp, overlay)
        args, cwd, out, deps = _stage(main, hints, 'warm' if hints else 'clean',
                                      work/'references', draft, False, stamp)
        args[1:1] = ['--only-cached', '--outfmt', 'xdv', '-r', '0' if hints else '1']
        options = {}
        if tex_kernel.enabled():
            options['env'] = tex_kernel.configure(args, out)
        result = job.run(args, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         timeout=min(18, deadline - time.monotonic()), **options)
        seed = _snapshot(out, main, deps) if not result.returncode else {}
        if (Path(main.with_suffix('.aux').name) in seed and
                all(name.suffix in _AUX and not (main.parent / name).exists() for name in seed)
                and stamp == _stamp(main.parent)):
            return seed
    except (OSError, ValueError, NotImplementedError, subprocess.TimeoutExpired):
        job.check()
    return {}


def _compile(main, warm, probe, deadline, work, overlay, job, *, sync=True, parked=None, stamp=None):
    # A single pass is conclusive only at a fixed point: ALL auxiliary files,
    # including the newly generated bibliography, must be byte-for-byte equal.
    # Otherwise run the normal multi-pass engine, with clean retry on failure.
    verify = False
    for mode in ('probe', 'verify', 'warm', 'clean'):
        if mode == 'verify' and not verify:
            continue
        if mode != 'clean' and not warm:
            continue
        if mode == 'probe' and not probe:
            continue
        if mode == 'probe' and parked and _complete(parked[1] / main.with_suffix('.pdf').name):
            cwd, out, deps = parked
            pdf = out / main.with_suffix('.pdf').name
        else:
            try:
                args, cwd, out, deps = _stage(main, warm, mode, work / mode, overlay, sync, stamp)
            except (OSError, NotImplementedError):
                if mode == 'clean':
                    raise ValueError('无法创建兼容排版临时目录，请检查可用空间或使用原始模式。')
                warm = {}
                continue
            with tempfile.TemporaryFile() as log:
                execute = job.run if job else subprocess.run
                options = {}
                if (sync and stamp and job and getattr(job, 'client', None) and tex_kernel.enabled()
                        and sum(v[2] for k, v in stamp.items() if v[0] != 'dir' and k.endswith('.tex')) >= 16384):
                    options['env'] = tex_kernel.configure(args, out)
                try:
                    run = execute(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=deadline - time.monotonic(), **options)
                except OSError:
                    if not options:
                        raise
                    run = None
                if options and (run is None or run.returncode):
                    job.check()
                    # Retry with a fresh output directory and the original
                    # executable if the optional build cannot load or run.
                    original = work / (mode + '-stock')
                    args, cwd, out, deps = _stage(main, warm, mode, original, overlay, sync, stamp)
                    run = execute(args, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=deadline - time.monotonic())
                pdf = out / main.with_suffix('.pdf').name
                if run.returncode or not _complete(pdf):
                    if mode != 'clean':
                        # A changed template may invalidate old .aux macros.
                        warm = {}
                        continue
                    log.seek(max(0, log.tell() - 10000))
                    message = log.read().decode(errors='replace')
                    # Older binaries may reject the option. Retry in a fresh output
                    # directory only for SyncTeX failures, not ordinary TeX errors.
                    if sync and ('--synctex' in message.lower() or '.synctex.gz' in message.lower()):
                        retry = work / 'without-sync'
                        retry.mkdir()
                        return _compile(main, {}, False, deadline, retry, overlay, job, sync=False, stamp=stamp)
                    raise ValueError(message or '没有生成完整 PDF')
        try:
            seed = _snapshot(out, main, deps)
            comparable = _can_compare(out, main, seed)
        except OSError:
            seed, comparable = {}, False
        if mode in ('probe', 'verify') and (not comparable or seed != warm):
            # For a changed label with an unchanged bibliography, try just
            # one more pass. A second change still requires normal convergence.
            bib = Path(main.with_suffix('.bbl').name)
            verify = bool(mode == 'probe' and comparable and bib in warm and seed.get(bib) == warm[bib])
            # Newly computed labels are a better seed for the next pass.
            warm = seed
            continue
        index = synctex.capture(pdf.with_suffix('.synctex.gz'), cwd) if sync else None
        if index:
            index = index._replace(boundaries=tex_kernel.trace(out))
        try:
            rules = build_graph.inputs(main, out, deps) if seed else None
        except (OSError, ValueError):
            rules = None
        return pdf, seed, comparable, index, rules


def _replay(main, stamp, minute, *, preview=False):
    """Reuse a full PDF only for a verified input graph, never a partial proof."""
    if not stamp:
        return None
    with _CACHE_LOCK:
        candidates = [_cache.lookup(main), *_cache.variants(main)]
    hashes = {}
    earlier = None
    for i, candidate in enumerate(candidates):
        if not candidate or not candidate.etag:
            continue
        info = candidate.metadata
        if not info.graph or info.strict or (info.minute != minute and not preview):
            continue
        try:
            if info.graph.matches(info.stamp, stamp, hashes):
                if info.minute != minute:
                    earlier = earlier or (candidate, 'earlier')
                    continue
                return candidate, 'revision' if i else 'inputs'
        except (OSError, ValueError):
            return None
    return earlier


def page_finisher(main, base, job):
    def finish(candidate, planned):
        with _CACHE_LOCK:
            entry = _cache.lookup(main)
            if not entry or entry.metadata is not base or not entry.seed:
                return
            original = entry.export()
        if original:
            try:
                return page_checkpoint.complete(main, base, original, entry.seed, candidate, planned, job)
            except (ValueError, OSError, page_checkpoint.zlib.error):
                job.check()
            finally:
                original.unlink(missing_ok=True)
    return finish


def prepare_edit(main, filename, token, job):
    """Use idle time after switching files. Never queue behind a full build."""
    if not (isinstance(filename, str) and token and hardware.profile()['standby']
            and _LOCK.acquire(blocking=False)):
        return False
    try:
        with _CACHE_LOCK:
            entry = _cache.lookup(main)
        info = entry and entry.metadata
        focus = Path(filename)
        if (not info or info.strict or not info.sync or token != info.sync.token
                or not info.graph or not info.comparable or not entry.seed
                or focus.is_absolute() or '..' in focus.parts or focus.suffix.lower() != '.tex'
                or str(main.parent / focus) not in info.graph.sources):
            return False
        if preamble.select(main, info, focus) or preamble.ready(main, info, focus):
            return True
        stamp = _stamp(main.parent)
        if not stamp or info.stamp != stamp:
            return False
        overlay, notes = tex_compat.prepare(main, stamp)
        if (notes != info.notes or not info.profile.compatible(RenderProfile(), main, overlay)
                or not _can_probe(main, entry.seed, overlay, stamp, stamp)):
            return False
        pdf_speed.prepare(main, stamp, overlay, job, cached_only=True)
        _render_tables(main, _layout_stamp(stamp), overlay)
        if tex_reserve.rearm(main, info, stamp, focus, overlay, entry.seed, job):
            return True
        from .voice_check import isolated_pass
        worker = preamble.prepare(main, info, overlay, lambda d: isolated_pass(
            main, focus, entry.seed, overlay, d, stamp, job), focus=focus)
        if not worker:
            return False
        preamble.publish(worker, info)
        return True
    except (ValueError, OSError, NotImplementedError, subprocess.SubprocessError):
        return False
    finally:
        _LOCK.release()


def _restart(main, stamp, minute, job):
    """Resume a verified, unchanged managed project. Never used by force builds."""
    saved = checkpoint_store.load(main, stamp)
    if not saved:
        return
    pdf, seed, index, rules = saved
    try:
        job.check()
        chapters = tex_reserve.snapshot(main, stamp)
        graph = build_graph.capture(main, rules, stamp)
        overlay, notes = tex_compat.prepare(main, stamp)
        if (not graph or not chapters or not _can_probe(main, seed, overlay, stamp, stamp)
                or not _complete(pdf)):
            return
        pdf_speed.prepare(main, stamp, overlay, job)
        _render_tables(main, _layout_stamp(stamp), overlay)
        info = _LastBuild(True, stamp, minute, notes, False, index, graph, rules, chapters)
        worker = tex_reserve.start(main, stamp, chapters, overlay, seed, job)
        try:
            if (not worker or not worker.checkpoint or not tex_reserve.bind(worker, info)
                    or stamp != _stamp(main.parent)):
                return
            job.check()
            with _CACHE_LOCK:
                entry = _cache.store(main, pdf, seed, info)
            worker.resumed = True
            preamble.publish(worker, info)
            worker = None
            result = Build(pdf, entry.etag, notes, True, False, index.token, 'checkpoint')
            pdf = None
            return result
        finally:
            if worker:
                worker.close()
    except (ValueError, OSError, subprocess.SubprocessError):
        job.check()
    finally:
        if pdf:
            pdf.unlink(missing_ok=True)


def build(main: Path, *, force=False, displayed=None, job=None, strict=False, resume=False,
          edit_line=None) -> Build:
    """A forced build bypasses both caches. The caller unlinks nonempty paths."""
    main = main.resolve(strict=True)
    with _LOCK:
        if job:
            job.check()
        stamp = _stamp(main.parent)
        minute = int(time.time() // 60)
        with _CACHE_LOCK:
            previous = None if force else _cache.lookup(main)
        if previous and previous.metadata.strict != strict:
            previous = None
        if previous and previous.etag and stamp is not None and stamp == previous.metadata.stamp:
            refresh = minute != previous.metadata.minute
            if not refresh or resume:
                if job:
                    job.check()
                same = displayed == previous.etag
                path = None if same else previous.export()
                if same or path:
                    index = previous.metadata.sync
                    return Build(path, previous.etag, previous.metadata.notes, True, refresh,
                                 index.token if index else None)
        replay = _replay(main, stamp, minute) if previous and not strict else None
        if replay:
            entry, reason = replay
            if stamp != _stamp(main.parent):
                raise ValueError('项目在编译期间发生变化，请重新编译。')
            if job:
                job.check()
            with _CACHE_LOCK:
                same = displayed == entry.etag
                path = None if same else entry.export()
                if same or path:
                    _cache.activate(main, entry)
                    # Bind the original SyncTeX map to this filesystem snapshot.
                    info = entry.metadata = entry.metadata._replace(stamp=stamp)
                    return Build(path, entry.etag, info.notes, True, False,
                                 info.sync.token if info.sync else None, reason)
        if previous and not strict:
            prepared = _promote_trial(main, previous, stamp, minute, job)
            if prepared:
                return prepared
        interactive = bool(job and getattr(job, 'client', None) and not force and not strict)
        profile = RenderProfile(not (force or strict), interactive)
        first_build = interactive and not previous
        if first_build and resume:
            restored = _restart(main, stamp, minute, job)
            if restored:
                return restored
        changed = tex_reserve.changed(main, previous.metadata, stamp) if interactive and previous else None
        if changed:
            preamble.select(main, previous.metadata, changed)
        fast = preamble.saved_chapter(main, previous.metadata, stamp) if interactive and previous else None
        if fast:
            overlay, notes = fast, previous.metadata.notes
            native = None
        else:
            overlay, notes = ({}, ()) if strict else tex_compat.prepare(main, stamp)
            native = overlay.copy()
            if not force and not strict and not first_build:
                pdf_speed.prepare(main, stamp, overlay, job)
        layout = None if force or strict else _layout_stamp(stamp)
        if interactive and previous and not fast:
            _render_tables(main, layout, overlay)
        warm = previous.seed if previous and notes == previous.metadata.notes else {}
        probe = (bool(warm) and previous.metadata.comparable
                 and previous.metadata.profile.compatible(profile, main, overlay)
                 and _can_probe(main, warm, overlay, previous.metadata.stamp, stamp))
        with ExitStack() as stack, tempfile.TemporaryDirectory() as work:
            def stage(directory, seed, sync):
                if stamp and (str(main.with_suffix('.bbl')) in stamp or page_checkpoint.supported(sync)):
                    from .voice_check import isolated_pass
                    return isolated_pass(main, Path(main.name), seed, overlay, directory, stamp, job)
                # Prepare only a disposable copy, even on symlink-capable hosts.
                inputs = {**overlay, Path(main.name): b''}
                return _stage(main, seed, 'probe', directory / 'probe', inputs, stamp=layout)

            parked = candidate = None
            if changed and probe and not preamble.ready(main, previous.metadata, changed):
                # A save may win the race against a file-focus request. The
                # old bytes are fixed by the previous dependency graph.
                tex_reserve.recover(main, previous.metadata, stamp, changed, overlay, warm, job)
            if interactive and probe:
                # The current TeX pass can finish while the next one reads the
                # same prefix. Keep the candidate private until aux convergence
                # and the final input stamp check. Any failure reaps both jobs.
                speculative = stack.enter_context(ExitStack())

                def prepare_next():
                    nonlocal candidate
                    job.check()
                    candidate = preamble.prepare(main, previous.metadata, overlay,
                                                 lambda d: stage(d, warm, previous.metadata.sync), edit_line)
                    if candidate:
                        speculative.callback(candidate.close)

                parked = preamble.take(main, previous.metadata, stamp, overlay, job, stack, prepare_next,
                                       finish_page=page_finisher(main, previous.metadata, job),
                                       refill=lambda worker, data: tex_reserve.refill(worker, stamp, overlay, warm, job, data))
            else:
                preamble.clear()
            if fast and not isinstance(parked, page_checkpoint.Result):
                # A rejected speculative run must never change the regular
                # compiler's staging rules or its diagnostics.
                parked = None
                overlay, notes = tex_compat.prepare(main, stamp)
                native = overlay.copy()
                pdf_speed.prepare(main, stamp, overlay, job)
                _render_tables(main, layout, overlay)
            # Without BibTeX the normal engine can converge in one pass. Only
            # probe such a manuscript when the earlier pass actually survived.
            probe = probe and (parked is not None or Path(main.with_suffix('.bbl').name) in warm)
            deadline = time.monotonic() + 600
            cold = None
            if first_build:
                def seed_references(inputs):
                    return _table_seed(main, layout, inputs, job, Path(work), deadline)

                # Join the isolated draft before its temporary directory can
                # disappear, even if conversion fails or the project changes.
                with ExitStack() as draft:
                    references = cold_start.start_references(main, layout, overlay, draft, seed_references)
                    pdf_speed.prepare(main, stamp, overlay, job)
                    rendered = overlay.copy()
                    _render_tables(main, layout, rendered)
                    if rendered != overlay:
                        cold = cold_start.begin(main, layout, rendered, job, stack)
                    warm = references.result() if references else seed_references(overlay)
                    job.check()
                overlay = rendered
            chapters = tex_reserve.snapshot(main, stamp) if interactive else None
            launch = None
            if interactive and not previous and warm and chapters:
                launch = tex_reserve.Launch(main, stamp, chapters, overlay, warm, job)
                stack.callback(launch.close)
            if cold and warm:
                parked = cold_start.finish(cold, warm, job)
                probe = bool(parked)
            changed_page = 0
            try:
                if isinstance(parked, page_checkpoint.Result):
                    pdf, index, rules, seed, changed_page = parked
                    comparable = True
                else:
                    pdf, seed, comparable, index, rules = _compile(
                        main, warm, probe, deadline, Path(work), overlay, job, parked=parked, stamp=layout)
            except ValueError:
                if job:
                    job.check()
                if native == overlay:
                    raise
                # An unsupported driver or project can always retry with the original PNGs.
                overlay = native
                profile = RenderProfile(False, False)
                retry = Path(work) / 'native'
                retry.mkdir()
                pdf, seed, comparable, index, rules = _compile(
                    main, {}, False, deadline, retry, native, job, stamp=layout)
            if job:
                job.check()
            graph = None
            if not strict and stamp and rules:
                try:
                    graph = build_graph.capture(main, rules, stamp, previous.metadata if previous else None)
                except (OSError, ValueError):
                    pass  # The optimization must never turn a valid PDF into an error.
            if stamp is not None and stamp != _stamp(main.parent):
                raise ValueError('项目在编译期间发生变化，请重新编译。')
            info = _LastBuild(comparable, stamp, minute, notes, strict, index, graph, frozenset(rules or ()),
                              chapters, profile)
            with _CACHE_LOCK:
                retain = bool(graph and previous and previous.metadata.graph
                              and previous.metadata.minute == minute)
                entry = _cache.store(main, pdf if stamp is not None and seed else None,
                                     seed, info, retain=retain)
            reserve = launch.take() if launch else None
            if reserve:
                reservations = stack.enter_context(ExitStack())
                reservations.callback(reserve.close)
            if changed_page:
                preamble.advance(main, previous.metadata, info, overlay)
            elif (reserve and seed == warm and native is not overlay and entry.seed
                  and _can_probe(main, entry.seed, overlay, stamp, stamp) and tex_reserve.bind(reserve, info)):
                reservations.pop_all()
                preamble.publish(reserve, info)
            elif interactive and profile.tables and entry.seed and _can_probe(main, entry.seed, overlay, stamp, stamp):
                if (candidate and parked and seed == warm and info.comparable and info.graph
                        and candidate.matches(main, previous.metadata, stamp, overlay)):
                    speculative.pop_all()
                    preamble.publish(candidate, info)
                else:
                    if candidate:
                        speculative.close()
                    preamble.start(main, info, overlay, lambda d: stage(d, entry.seed, index), edit_line)
            return Build(_export(pdf), entry.etag, notes, sync=index.token if index else None,
                         incremental=changed_page,
                         snapshot_run=getattr(job, 'snapshot_run', 0) if changed_page else 0)


# A prefix proof never supplies the download, auxiliary files or a cache entry.
# shipout runs in an internal vertical list. Wait until its enclosing groups
# have closed before ending XeTeX without flushing the rest of the manuscript.
_BEGIN = re.compile(rb'(?m)^[ \t]*\\begin\{document\}')
_HALT = (br'\def\ooPreviewHalt{\ifinner\aftergroup\ooPreviewHalt'
         br'\else\csname @@end\endcsname\fi}'
         br'\AddToHook{shipout/after}{\ifnum\ReadonlyShipoutCounter=%d'
         br'\relax\aftergroup\ooPreviewHalt\fi}')


_TITLE_CLASS = re.compile(br'\\documentclass(?:\[[^]\n]*\])?\{([a-zA-Z0-9_-]+)\}')
_OPTIONAL_PACKAGES = re.compile(
    br'(?m)^([ \t]*\\(?:RequirePackage|usepackage))'
    br'(?:\{(?:nicematrix|siunitx|lipsum|nicefrac|makecell|wrapfig|framed)\}|\[most\]\{tcolorbox\})'
    br'(?=[ \t]*(?:%[^\n]*)?\r?$)')


def _title_proof(main, stamp, overlay):
    """Try a lighter title-page proof. Never used by a build or validation."""
    key = Path(main.name)
    source = overlay[key] if key in overlay else main.read_bytes()
    cls = _TITLE_CLASS.search(source)
    if not cls or br'\maketitle' not in source:
        return
    style = Path(cls[1].decode('ascii') + '.cls')
    path = main.parent / style
    if str(path) not in stamp or path.stat().st_size > 512 * 1024:
        return
    template = overlay[style] if style in overlay else path.read_bytes()
    # Only target packages with a large initial cost, in self-contained
    # title styles. If the first page uses a missing feature TeX fails and
    # the normal proof runs with its unmodified preamble.
    if (br'[most]{tcolorbox}' not in template or
            br'{nicematrix}' not in source + template or
            br'\begin{Nice' in source or br'\begin{Nice' in template):
        return
    def simplify(match):
        if match[0].endswith(br'{tcolorbox}'):
            return match[1] + br'[skins]{tcolorbox}'
        return b'%'
    return {**overlay, key:_OPTIONAL_PACKAGES.sub(simplify, source),
            style:_OPTIONAL_PACKAGES.sub(simplify, template)}


def proof(main, page, *, job, opening=False):
    """Try one cached-only prefix in parallel. Skip busy/unsupported projects."""
    if type(page) is not int or not 1 <= page <= 12:
        raise ValueError('无效的快览页码')
    if not hardware.profile()['proof'] or not _PROOF_LOCK.acquire(blocking=False):
        return None
    try:
        job.check()
        with _CACHE_LOCK:
            previous = _cache.lookup(main)
        if previous and previous.metadata.strict:
            return None
        seed = previous.seed if previous else {}
        if not seed and not (opening and page == 1):
            return None
        stamp = _stamp(main.parent)
        if not stamp or (previous and stamp == previous.metadata.stamp):
            return None
        replay = previous and _replay(main, stamp, int(time.time() // 60), preview=True)
        if replay:
            entry, reason = replay
            if reason != 'earlier' or stamp != _stamp(main.parent):
                return None
            # Same inputs, possibly different TeX clock. Render only the
            # requested page while a new full build verifies this revision.
            job.check()
            with _CACHE_LOCK:
                pdf = entry.export()
            return Build(pdf, None, replay='earlier') if pdf else None
        client = getattr(job, 'client', None)
        if client and client.endswith('.proof') and _checked_edit(
                main, previous, stamp, int(time.time() // 60), client[:-6]):
            return None
        overlay, notes = tex_compat.prepare(main, stamp)
        if previous and notes != previous.metadata.notes:
            return None
        pdf_speed.prepare(main, stamp, overlay, job, cached_only=True)
        _render_tables(main, _layout_stamp(stamp), overlay)
        rel = Path(main.name)
        source = overlay[rel] if rel in overlay else main.read_bytes()
        if previous and preamble.covers(main, previous.metadata, stamp, overlay, source):
            return None
        start = _BEGIN.search(source)
        if not start or source.count(br'\begin{document}') != 1 or br'\ooPreviewHalt' in source:
            return None
        pos = start.start()
        overlay[rel] = source[:pos] + _HALT % page + b'\n' + source[pos:]
        light = _title_proof(main, stamp, overlay) if page == 1 else None
        deadline = time.monotonic() + 2.8
        for inputs in ([light, overlay] if light else [overlay]):
            with tempfile.TemporaryDirectory() as work:
                shadow = _shadow(main.parent, Path(work) / 'in', seed, inputs, _layout_stamp(stamp))
                out = Path(work) / 'out'
                out.mkdir()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                run = job.run([str(_ENGINE), '--untrusted', '--only-cached', '-r', '0', *_hidden(main, seed),
                               '-o', str(out), '--', main.name], cwd=shadow,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=remaining)
                pdf = out / main.with_suffix('.pdf').name
                if run.returncode or not _complete(pdf):
                    continue
                if pdf.stat().st_size > 16 * 1024 * 1024 or stamp != _stamp(main.parent):
                    return None
                job.check()
                return Build(_export(pdf), None, replay='title' if inputs is light else '')
    except (OSError, NotImplementedError, subprocess.TimeoutExpired):
        return None
    finally:
        _PROOF_LOCK.release()


def compile_pdf(main: Path, *, force=False) -> Path:
    """Return a complete PDF. The caller must unlink it when done."""
    return build(main, force=force).path
