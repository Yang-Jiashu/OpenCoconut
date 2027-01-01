"""Offline TeX validation of a proposed edit. No writes to the live build."""
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import threading
import time

from . import compiler, history, jobs, pdf_speed, tex_compat, voice_logo, workspace

_SLOT = threading.Lock()
_REGISTRY = threading.Lock()
_active = {}
_ID = re.compile(r'[A-Za-z0-9._-]{1,128}')
_SECONDS = 30
_MAX_BYTES = 96 * 1024 * 1024
_MAX_ITEMS = 4096
_CHANGED = '项目已变化，请重新定位并检查建议。'
_UNAVAILABLE = '本地试编译不可用，请检查编译器和已缓存的宏包。'
_TOO_LARGE = '项目超过本地试编译的大小或文件数限制。'
_LOCATION = re.compile(r'^\s*error:\s*([^:\x00-\x1f]{1,2048}):\s*(\d{1,8}):\s*(.+)$', re.I)
_CATEGORIES = (
    'Undefined control sequence', 'Missing $ inserted', 'Missing } inserted',
    'Missing { inserted', 'Extra }', 'Runaway argument', 'Missing number',
    'Double subscript', 'Double superscript', 'Misplaced alignment tab character',
    'Missing \\begin{document}', 'No \\title given', 'Too many }',
)


def _issue(raw, files, target):
    """Return a fixed error category only. Compiler messages may contain source."""
    text = re.sub(r'\x1b\[[0-9;]*m', '', raw.decode('utf8', 'replace'))
    result = dict(ok=False, issue=dict(line=0, message='TeX compilation failed'), sameFile=False)
    for row in text.splitlines():
        match = _LOCATION.match(row)
        if not match or not int(match[2]):
            continue
        parts = match[1].replace('\\', '/').split('/')
        if any(p in ('', '..') for p in parts):
            continue
        name = '/'.join(p for p in parts if p != '.')
        if name not in files:
            name += '.tex'
        if name not in files:
            return result
        message = match[3].removeprefix('LaTeX Error: ').strip()
        category = next((key for key in _CATEGORIES if message.lower().startswith(key.lower())), None)
        if re.search(r'\bended by\s+\\end\s*\{', message, re.I):
            category = '环境闭合不匹配'
        if not category and re.search(r'\bfile\b.+\bnot found\b', message, re.I):
            category = 'File not found'
        result.update(sameFile=name == target)
        result['issue']['line'] = int(match[2])
        if category:
            result['issue']['message'] = category
        break
    return result


def _remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise ValueError('试编译超时，建议未写入。')
    return seconds


def _snapshot(root, deadline, job):
    files, stack = {}, [root]
    count = total = 0
    while stack:
        folder = stack.pop()
        if folder.resolve() != folder or workspace.is_link(folder):
            raise ValueError('试编译不支持链接目录。')
        with os.scandir(folder) as entries:
            for entry in entries:
                job.check()
                _remaining(deadline)
                count += 1
                if count > _MAX_ITEMS:
                    raise ValueError(_TOO_LARGE)
                # Do not copy version history, trash or configuration.
                if entry.name.startswith('.'):
                    continue
                path = Path(entry.path)
                # DirEntry.stat() can return zero link counts and file IDs
                # on Windows. Both matter for isolating the trial build.
                info = path.lstat()
                if getattr(info, 'st_reparse_tag', 0) or workspace._bad_name(entry.name):
                    raise ValueError('试编译只支持项目内的普通文件。')
                if stat.S_ISDIR(info.st_mode):
                    stack.append(path)
                    continue
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError('试编译不支持链接或特殊文件。')
                total += info.st_size
                if total > _MAX_BYTES:
                    raise ValueError(_TOO_LARGE)
                files[path.relative_to(root).as_posix()] = (
                    info.st_size, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
    return files


def _read(path, limit):
    # Reuse the editor's checked, non-following file reader. Its internal
    # history errors don't apply to this disposable build.
    try:
        return history._read(path, limit)
    except (ValueError, OSError):
        raise ValueError(_CHANGED) from None


def _verify(target, old):
    raw = _read(target, workspace.MAX_TEXT)
    if raw.replace(b'\r\n', b'\n').replace(b'\r', b'\n') != old:
        raise ValueError(_CHANGED)
    return raw


def _stage_files(main, target, text, files, work, deadline, job):
    source, out = work / 'source', work / 'out'
    source.mkdir()
    out.mkdir()
    for name, stamp in files.items():
        job.check()
        _remaining(deadline)
        dest = source / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Never symlink, hardlink or copy executable permissions into the trial.
        data = text if name == target else _read(main.parent / name, stamp[0])
        dest.write_bytes(data)
    return source, out


def _stage_overlay(source, overlay, seed):
    for name, data in overlay.items():
        (source / name).write_bytes(data)
    for name, data in seed.items():
        dest = source / name
        if name.suffix == '.bbl' and dest.exists():
            continue
        if dest.parent.is_dir():
            dest.write_bytes(data)


def _environment(work):
    return dict(os.environ, PATH=str(work / 'no-helpers'), NoDefaultCurrentDirectoryInExePath='1')


def isolated_pass(main, focus, seed, overlay, work, stamp, job):
    """A standby engine that can serve either a manual save or a voice trial."""
    deadline = time.monotonic() + 2
    files = _snapshot(main.parent, deadline, job)
    if (focus.as_posix() not in files or
            {str(main.parent / name) for name in files} != {n for n, k in stamp.items() if k[0] != 'dir'}):
        raise ValueError(_CHANGED)
    work = work.resolve()
    source, out = _stage_files(main, focus.as_posix(), b'', files, work, deadline, job)
    _stage_overlay(source, overlay, seed)
    if stamp != compiler._stamp(main.parent):
        raise ValueError(_CHANGED)
    deps = work / 'deps'
    args = [str(compiler._ENGINE), '--untrusted', '-k', '--synctex', '-r', '0',
            *compiler._hidden(main, seed), '--makefile-rules', str(deps), '-o', str(out), '--', main.name]
    return args, source, out, deps, _environment(work)


def _standby(main, base, target, current, job, stack):
    parked = compiler.preamble.take(main, base, base.stamp, current, job, stack,
                                    trial=Path(target), finish_page=compiler.page_finisher(main, base, job))
    if isinstance(parked, compiler.page_checkpoint.Result):
        return dict(ok=True, checkpoint=parked)
    if parked:
        _, candidate, deps = parked
        seed = compiler.trial_seed(main, base.notes)
        if (seed and compiler._complete(candidate / main.with_suffix('.pdf').name)
                and compiler._snapshot(candidate, main, deps) == seed
                and compiler._can_compare(candidate, main, seed)):
            return dict(ok=True, artifacts=candidate.parent)


def _trial(main, target, text, files, work, deadline, job, strict, *, logo=False, base=None, stack=None,
           original=None):
    if not (strict or logo) and base and stack and original:
        current = compiler.preamble.trial_overlay(main, base, Path(target), original, text)
        if current:
            checked = _standby(main, base, target, current, job, stack)
            if checked:
                return checked
    source, out = _stage_files(main, target, text, files, work, deadline, job)
    seed = {}
    if not strict:
        stamp = compiler._stamp(source) if logo or base else {str(source / n) for n in files}
        overlay, notes = tex_compat.prepare(source / main.name, stamp)
        if logo or base:
            # Match the visible PDF's PNG wrappers and PGF drawing commands.
            # Otherwise unrelated pages can differ during logo verification.
            seed, profile = compiler.trial_inputs(main, notes)
            if profile.images:
                pdf_speed.prepare(source / main.name, stamp, overlay, job)
            if profile.tables:
                compiler._render_tables(source / main.name, compiler._layout_stamp(stamp), overlay)
        if base and (notes != base.notes or not seed):
            base = None
        if (not logo and base and stack and
                compiler.preamble.ready(main, base, Path(target))):
            current = {Path(target): text, **overlay}
            checked = _standby(main, base, target, current, job, stack)
            if checked:
                return checked
        _stage_overlay(source, overlay, seed)

    # Record the same artifacts as a full build without relaxing trial
    # isolation. A different compatibility profile never qualifies.
    artifacts = ['-k', '--synctex', '--makefile-rules', str(work / 'deps')] if base else []
    args = [str(compiler._ENGINE), '--untrusted', '--only-cached', '--color', 'never', *artifacts,
            *compiler._hidden(main, seed), '-o', str(out), '--', main.name]
    # Use no shell and do not search for helpers in the project or user PATH.
    env = _environment(work)
    with tempfile.TemporaryFile(dir=work) as log:
        run = job.run(args, cwd=source, timeout=_remaining(deadline), env=env,
                      stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
        if not run.returncode and compiler._complete(out / main.with_suffix('.pdf').name):
            if logo:
                # Return only the preview for visual comparison. Promotion
                # requires a separate build of the exact saved revision.
                pdf = out / main.with_suffix('.pdf').name
                if pdf.stat().st_size > _MAX_BYTES:
                    raise ValueError('试编译 PDF 超过本机对比上限。')
                return _read(pdf, _MAX_BYTES)
            return dict(ok=True)
        log.seek(max(0, log.tell() - 16384))
        raw = log.read(16384)
        if run.returncode < 0 or any(token in raw.lower() for token in (
                b'not in the cache', b'not cached', b'bundle is not available',
                b'could not open the default bundle', b'unexpected argument')):
            raise ValueError(_UNAVAILABLE)
        return _issue(raw, files, target)


def _identity(main, data, required=False):
    if not isinstance(data, dict) or not isinstance(main, Path):
        raise ValueError('无效的试编译请求。')
    client, trial = data.get('client'), data.get('trial')
    for token in (client, trial):
        if token is None and not required and trial is None:
            continue
        if not isinstance(token, str) or not _ID.fullmatch(token):
            raise ValueError('无效的试编译标识。')
    return (main, client, trial) if trial else None


def cancel(main: Path, data: dict):
    """An interrupted turn must never cancel a newer trial or the full build."""
    key = _identity(main, data, required=True)
    with _REGISTRY:
        job = _active.get(key)
        return dict(cancelled=bool(job and job.cancel()))


@contextmanager
def _registered(main, key):
    # Anonymous in the compiler queue so normal saves still invalidate the
    # job, but a trial can never supersede a build with the same client id.
    with jobs.register(main) as job:
        if key:
            with _REGISTRY:
                _active[key] = job
        try:
            yield job
        finally:
            if key:
                with _REGISTRY:
                    _active.pop(key, None)
        job.check()


def logo_candidates(main: Path):
    """Read source fragments locally and reject changes during the scan."""
    deadline = time.monotonic() + _SECONDS
    try:
        with jobs.register(main) as job:
            workspace.location(main, main.name)
            files = _snapshot(main.parent, deadline, job)
            if main.name not in files:
                raise ValueError(_CHANGED)
            result = voice_logo.find(main, files, _read)
            if files != _snapshot(main.parent, deadline, job):
                raise ValueError(_CHANGED)
            job.check()
            return result
    except (OSError, RuntimeError):
        raise ValueError(_CHANGED) from None


def check(main: Path, data: dict, *, logo=False):
    """Validate one CodeMirror LF snapshot without authorizing any write."""
    key = _identity(main, data, required=logo)
    name = data.get('file')
    if not _SLOT.acquire(blocking=False):
        raise ValueError('正在检查另一份建议，请稍后再试。')
    try:
        deadline = time.monotonic() + _SECONDS
        with _registered(main, key) as job, tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            workspace.location(main, main.name)
            target = workspace.location(main, name)
            extensions = ('.tex', '.ltx')
            allowed = extensions + ('.cls', '.sty') if logo else extensions
            if target.suffix.lower() not in allowed or main.suffix.lower() not in extensions:
                raise ValueError('仅支持 TeX 源文件。')
            for value in (data.get('old'), data.get('text')):
                if (not isinstance(value, str) or '\0' in value or '\r' in value
                        or len(value.encode('utf8')) > workspace.MAX_TEXT):
                    raise ValueError('请提供 8 MiB 以内的 LF 文本。')
            old, text = data['old'].encode('utf8'), data['text'].encode('utf8')
            files = _snapshot(main.parent, deadline, job)
            if main.name not in files or name not in files:
                raise ValueError(_CHANGED)
            if len(text) + sum(meta[0] for key, meta in files.items() if key != name) > _MAX_BYTES:
                raise ValueError(_TOO_LARGE)
            original = _verify(target, old)
            if logo:
                voice_logo.validate(main, files, _read, data)
            strict = data.get('strict') is True
            base = compiler.trial_base(main, files) if key and not strict else None
            work = Path(temp).resolve()
            minute = int(time.time() // 60)
            if base and b'\r\n' in original:
                text = text.replace(b'\n', b'\r\n')
            result = _trial(main, name, text, files, work, deadline, job, strict,
                            logo=logo, base=base, stack=stack, original=original)
            checkpoint = None
            if not logo:
                work = result.pop('artifacts', work)
                checkpoint = result.pop('checkpoint', None)
                if checkpoint:
                    result['incremental'] = checkpoint.page
            _verify(target, old)
            if files != _snapshot(main.parent, deadline, job):
                raise ValueError(_CHANGED)
            job.check()
            if logo and not isinstance(result, bytes):
                raise ValueError('隐藏标志的建议未通过本机试编译，未写入。')
            if base and (logo or result.get('ok')) and (checkpoint or (work / 'deps').is_file()):
                # A successful page checkpoint has already rejected clock
                # reads. Start its promotion window when the PDF is ready.
                checked_minute = int(time.time() // 60) if checkpoint else minute
                compiler.remember_trial(main, base, data['client'], name, text, checked_minute,
                                        work, checkpoint)
            return result
    except subprocess.TimeoutExpired:
        raise ValueError('试编译超时，建议未写入。') from None
    except (OSError, RuntimeError, UnicodeError):
        raise ValueError(_UNAVAILABLE) from None
    finally:
        _SLOT.release()
