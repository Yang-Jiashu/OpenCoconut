"""One explicitly shared editor tab. The MCP token cannot access editor operations."""
import atexit
import json
import os
import secrets
import select
import sys
import tempfile
import threading
import time
from contextlib import suppress

from . import paths

_IDLE = 30
_WAIT = 18
_POLL = 4
_LIMIT = 8
_lock = threading.Condition()
_active = None


def config():
    worker = paths.BASE / 'tools' / 'opencoconut_mcp.py'
    return dict(config=dict(mcpServers=dict(opencoconut=dict(
        command=sys.executable, args=['-B', str(worker)]))))


def _publish(path, token, port):
    # Hold a nonblocking, process-scoped lock. A crashed editor leaves no live lock.
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    guard = path.with_suffix('.lock').open('a+b')
    tmp = None
    try:
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(guard.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as tmp:
            json.dump(dict(port=port, token=token), tmp)
        os.replace(tmp.name, path)
        return guard
    except OSError:
        guard.close()
        if tmp is not None:
            with suppress(OSError):
                os.unlink(tmp.name)
        raise ValueError('无法启用桌面连接，请检查其他窗口是否正在共享。') from None


class _Session:
    def __init__(self, path, port, project, codex=False):
        self.codex = codex
        self.path = path
        self.project = project
        self.owner = secrets.token_urlsafe(32)
        self.token = secrets.token_urlsafe(32)
        self.jobs = {}
        self.guard = _publish(path, self.token, port)
        self.deadline = time.monotonic() + _IDLE
        self._watch()

    def _watch(self):
        with _lock:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                if _active is self:
                    shutdown()
                return
            self.timer = threading.Timer(remaining, self._watch)
            self.timer.daemon = True
            self.timer.start()


@atexit.register
def shutdown():
    global _active
    with _lock:
        if _active:
            session, _active = _active, None
            session.timer.cancel()
            session.jobs.clear()
            _lock.notify_all()
            with suppress(OSError):
                session.path.unlink()
            session.guard.close()


def _current():
    if _active and _active.deadline <= time.monotonic():
        shutdown()
    return _active


def editor(state, port, data):
    global _active
    command = data.get('command')
    with _lock:
        session = _current()
        if command in ('open', 'openCodex'):
            if session:
                raise ValueError('已有窗口正在共享，请先断开。')
            codex = command == 'openCodex'
            path = state / ('codex-bridge.json' if codex else 'desktop-bridge.json')
            _active = _Session(path, port, data['id'], codex)
            return dict(owner=_active.owner)
        if not session or session.project != data['id'] or session.owner != data.get('owner'):
            raise ValueError('桌面连接已失效。')
        if command == 'close':
            shutdown()
            return {}
        if command == 'reply':
            job = session.jobs.get(data.get('requestId'))
            if not job or not job['sent'] or job['deadline'] <= time.monotonic():
                raise ValueError('请求已失效。')
            result = data.get('result')
            if not isinstance(result, dict) or len(json.dumps(result)) > 126 * 1024:
                raise ValueError('无效的工具结果。')
            session.deadline = time.monotonic() + _IDLE
            job['result'] = result
            del session.jobs[data['requestId']]
            _lock.notify_all()
            return {}
        if command != 'poll':
            raise ValueError('无效的桌面操作。')
        session.deadline = time.monotonic() + _IDLE
        end = time.monotonic() + _POLL
        while _current() is session:
            now = time.monotonic()
            for job in session.jobs.values():
                if job['deadline'] > now and not _cancelled(job['peer']):
                    if not job['sent']:
                        job['sent'] = True
                        return dict(request=job['request'])
                    break  # Only one tool in progress, even with overlapping polls.
            if now >= end:
                return dict(request=None)
            _lock.wait(end - now)
        raise ValueError('桌面连接已失效。')


def valid(name, args, *, codex=False):
    if not isinstance(name, str) or not isinstance(args, dict):
        return False
    if codex:
        if name == 'go_to_line':
            return set(args) == {'line'} and type(args['line']) is int and 0 < args['line'] < 2**53
        if name == 'interrupt_voice':
            return not args
        if name == 'propose_edit':
            context = args.get('context')
            if (not isinstance(context, str) or len(context) != 32
                    or any(c not in '0123456789abcdef' for c in context)):
                return False
            args = {k: v for k, v in args.items() if k != 'context'}
    if name == 'propose_edit' and set(args) == {'replacement'}:
        text = args['replacement']
        return isinstance(text, str) and len(text) <= 12000 and text.strip() != '' and '\0' not in text
    if name in ('show_page', 'compile_and_show') and set(args) == {'page'}:
        return type(args['page']) is int and 0 < args['page'] < 2**53
    if name == 'zoom_pdf' and set(args) == {'action'}:
        return args['action'] in ('in', 'out', 'reset')
    return name in ('read_selection', 'compile', 'get_status') and not args


def _cancelled(peer):
    # The worker sends exactly one request per connection. EOF means it went away.
    return peer is not None and bool(select.select([peer], [], [], 0)[0])


def call(token, data, peer=None):
    with _lock:
        session = _current()
        if not session or not token.isascii() or not secrets.compare_digest(session.token, token):
            raise ValueError('未授权的桌面连接。')
        if not isinstance(data, dict) or set(data) != {'name', 'args'} or not valid(**data, codex=session.codex):
            raise ValueError('无效的工具或参数。')
        if len(session.jobs) >= _LIMIT:
            raise ValueError('工具队列已满。')
        key = secrets.token_urlsafe(16)
        deadline = time.monotonic() + _WAIT
        job = dict(request=dict(id=key, **data), sent=False, deadline=deadline, peer=peer)
        session.jobs[key] = job
        _lock.notify_all()
        try:
            while _current() is session:
                if 'result' in job:
                    return job['result']
                if _cancelled(peer):
                    raise ValueError('工具请求已取消。')
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('等待编辑器超时。')
                _lock.wait(min(remaining, 0.5))
            raise ValueError('桌面连接已断开。')
        finally:
            session.jobs.pop(key, None)
            _lock.notify_all()
