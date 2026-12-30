"""One revocable, single-source editor. Never forward the owner's HTTP server."""
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import history, paths, workspace

_ROOM = None
_SWITCH = threading.Lock()
_ALLOWED = {'watch', 'reviews', 'save', 'comment', 'suggest'}
_ASSETS = {
    '/': (paths.FRONTEND/'guest.html', 'text/html; charset=utf-8'),
    '/coconut.svg': (paths.FRONTEND/'assets/coconut.svg', 'image/svg+xml'),
}
for name in ('cm.js', 'stex.js', 'codemirror.min.css'):
    _ASSETS['/' + name] = (paths.VENDOR/name, 'text/css' if name.endswith('.css') else 'application/javascript')
for name in ('guest', 'history'):
    _ASSETS['/' + name + '.js'] = (paths.FRONTEND/'js'/(name + '.js'), 'application/javascript')
for name in ('style', 'guest', 'history'):
    _ASSETS['/' + name + '.css'] = (paths.FRONTEND/'css'/(name + '.css'), 'text/css')


class Guest(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def send(self, body, mime='application/json', status=200):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.headers.get('Host') != self.server.host or self.path not in _ASSETS:
            return self.send(b'{}', status=404)
        path, mime = _ASSETS[self.path]
        self.send(path.read_bytes(), mime)

    def do_POST(self):
        room = self.server
        if (self.path != '/' or self.headers.get('Host') != room.host
                or not secrets.compare_digest(self.headers.get('X-Invite', '').encode(), room.key.encode())
                or self.headers.get('Origin', room.origin) != room.origin):
            return self.send(b'{}', status=403)
        try:
            size = int(self.headers.get('Content-Length', 0))
            if not 0 < size <= 32 * 1024 * 1024:
                return self.send(b'{}', status=413)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                return self.send(b'{}', status=400)
            with room.lock:
                if room.closed or time.monotonic() >= room.expires:
                    return self.send(b'{}', status=403)
                if data.get('file', room.file) != room.file:
                    return self.send(b'{}', status=403)
                if not room.valid():
                    return self.send(b'{}', status=403)
                if data.get('op') == 'join':
                    value = {'file': room.file}
                elif data.get('op') == 'read':
                    value = history.action(room.main, dict(op='watch', file=room.file))['text']
                elif data.get('op') in _ALLOWED:
                    data['file'] = room.file
                    data['origin'] = 'manual'
                    data.pop('compiledBase', None)
                    data['author'] = '访客 · ' + str(data.get('author') or '协作者')[:26]
                    value = edit(room.main, data)
                else:
                    return self.send(b'{}', status=403)
            answer = {'value': value}
        except (ValueError, KeyError, TypeError, RecursionError) as exc:
            answer = {'error': str(exc)[:280] if isinstance(exc, ValueError) else '请求无效'}
        except OSError:
            answer = {'error': '共享文件不可用，请联系发起人。'}
        self.send(json.dumps(answer).encode())


class Room(ThreadingHTTPServer):
    def __init__(self, main, name, lock):
        self.stamp = history._stamp(workspace.location(main, name))
        super().__init__(('127.0.0.1', 0), Guest)
        self.host = f'127.0.0.1:{self.server_port}'
        self.origin = 'http://' + self.host
        self.key = secrets.token_urlsafe(32)
        self.main, self.file, self.lock = main, name, lock
        self.closed = False
        self.expires = time.monotonic() + 8 * 3600

    def valid(self):
        # A newly created document at the same path must not inherit the invitation.
        # Only writes mediated by this instance can renew a room's file stamp.
        if self.closed or time.monotonic() >= self.expires:
            return False
        try:
            path = workspace.location(self.main, self.file)
            if workspace.editable(path) and self.stamp and history._stamp(path) == self.stamp:
                return True
        except (ValueError, OSError):
            pass
        self.closed = True
        return False

    def run(self):
        self.timeout = .3
        try:
            while not self.closed and time.monotonic() < self.expires:
                self.handle_request()
        finally:
            self.closed = True
            self.server_close()


def active(main):
    """Caller holds the file lock so a room cannot open mid-restore."""
    return bool(_ROOM and _ROOM.main == main and _ROOM.valid())


def edit(main, data):
    """Caller holds file_lock, including over the atomic replace and stamp update."""
    room = _ROOM
    renew = (data['op'] in ('save', 'restore', 'undoVersion', 'accept') and room and
             room.main == main and room.file == data['file'] and room.valid())
    value = history.action(main, data)
    if renew:
        room.stamp = history._stamp(workspace.location(main, room.file))
    return value


def action(main, data, lock):
    global _ROOM
    with _SWITCH:
        with lock:
            if _ROOM and not _ROOM.valid():
                _ROOM = None
        command = data.get('command')
        if command == 'start':
            name = data['file']
            with lock:
                path = workspace.location(main, name)
                if path.suffix.lower() not in ('.tex', '.bib') or not workspace.editable(path) or path.stat().st_nlink != 1:
                    raise ValueError('请选择项目内的普通 .tex 或 .bib 文件')
                if _ROOM:
                    raise ValueError('已有协作链接，请先停止原来的共享。')
                _ROOM = Room(main, name, lock)
                _ROOM.thread = threading.Thread(target=_ROOM.run, daemon=True)
                _ROOM.thread.start()
        elif command == 'stop':
            with lock:
                if _ROOM and data.get('room') == _ROOM.key:
                    _ROOM.closed = True
                    _ROOM = None
                elif _ROOM:
                    raise ValueError('链接已变更，请重新打开邀请窗口。')
        elif command != 'status':
            raise ValueError('未知协作操作')
        if _ROOM:
            return dict(file=_ROOM.file, url=_ROOM.origin + '/#' + _ROOM.key, room=_ROOM.key,
                        port=_ROOM.server_port, current=main == _ROOM.main)
        return None
