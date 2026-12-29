"""Check stable GitHub Releases and atomically select a verified ZIP on restart."""
import hashlib
import io
import json
import os
import re
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import launcher
from . import paths

REPO = 'Yang-Jiashu/OpenCoconut'
API = 'https://api.github.com/repos/' + REPO + '/releases/latest'
LIMIT = 32 * 1024 * 1024
DAY = 86400
MODES = ('off', 'notify', 'auto')


class Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        dest = urlsplit(newurl)
        if dest.scheme != 'https' or dest.netloc not in (
                'api.github.com', 'github.com', 'release-assets.githubusercontent.com',
                'objects.githubusercontent.com'):
            raise ValueError('更新地址不受信任')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    req = urllib.request.Request(url, headers={'User-Agent':'OpenCoconut-Updater'})
    with urllib.request.build_opener(Redirects()).open(req, timeout=20) as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('更新文件超过大小限制')
    return raw


def latest():
    try:
        release = json.loads(fetch(API, 1024 * 1024))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        if error.code not in (403, 429):
            raise
        # Public networks can share GitHub's anonymous API quota. The
        # latest-release checksum asset is also available via github.com.
        base = f'https://github.com/{REPO}/releases/'
        sums = fetch(base+'latest/download/SHA256SUMS', 4096).decode('ascii')
        rows = re.findall(r'^([0-9a-f]{64})  OpenCoconut-([0-9.]+)\.zip\r?$', sums, re.M)
        if len(rows) != 1:
            raise ValueError('发布校验信息无效')
        digest, version = rows[0]
        launcher.number(version)
        return version, base+f'download/v{version}/OpenCoconut-{version}.zip', digest
    tag = release['tag_name']
    if release['draft'] or release['prerelease'] or not tag.startswith('v'):
        raise ValueError('发布版本无效')
    version = tag[1:]
    launcher.number(version)
    name = f'OpenCoconut-{version}.zip'
    url = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
    for asset in release['assets']:
        digest = asset.get('digest') or ''
        if (asset['name'] == name and asset['browser_download_url'] == url
                and re.fullmatch(r'sha256:[0-9a-f]{64}', digest)):
            return version, url, digest[7:]
    raise ValueError('正式版缺少可校验的应用包')


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False, encoding='ascii') as f:
        f.write(value)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def unpack(raw, folder, version):
    """No executable bits, links, special files, absolute paths or collisions."""
    prefix = f'OpenCoconut-{version}/'
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if len(entries) > 2048 or sum(item.file_size for item in entries) > 64 * 1024 * 1024:
            raise ValueError('更新包超出解压限制')
        for item in entries:
            # ZipInfo normalizes Windows separators and truncates at NUL.
            if item.orig_filename != item.filename or not item.filename.startswith(prefix):
                raise ValueError('更新包目录错误')
            name = item.filename[len(prefix):]
            kind = stat.S_IFMT(item.external_attr >> 16)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or re.search(r'[\\:\x00-\x1f]', name):
                raise ValueError('更新包包含异常文件')
            if not name and item.is_dir():
                continue
            parts = name.rstrip('/').split('/')
            if any(not part or part.endswith((' ', '.')) or part.lower() == '.opencoconut'
                   or re.fullmatch(r'(con|prn|aux|nul|com\d|lpt\d)(\..*)?', part, re.I) for part in parts):
                raise ValueError('更新包路径无效')
            if item.is_dir():
                continue
            path = folder.joinpath(*parts)
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open('xb') as f:
                f.write(archive.read(item))
    if (folder / 'VERSION').read_text('ascii').strip() != version:
        raise ValueError('版本号与发布记录不符')
    for file in ('backend/cli.py','backend/__init__.py','backend/server.py','frontend/index.html',
                 'frontend/js/app.js','third_party/cpmo/duplex.js'):
        if not (folder / file).is_file():
            raise ValueError('更新包不完整')


class Updater:
    def __init__(self, root, base, state):
        self.root, self.base, self.state = root, base, state / 'updates.json'
        self.version = (base / 'VERSION').read_text('ascii').strip()
        self.git = (root / '.git').exists()
        self.lock = threading.RLock()
        self.busy = False
        self.error = ''
        self.mode = 'off' if self.git else 'notify'
        self.checked = 0
        self.found = ''
        try:
            old = json.loads(self.state.read_text('ascii'))
            if old['mode'] in MODES:
                self.mode = old['mode']
            if old['found']:
                launcher.number(old['found'])
            self.checked = int(old['checked'])
            self.found = old['found']
        except (OSError, ValueError, TypeError, KeyError, OverflowError):
            pass
        if self.git and self.mode == 'auto':
            self.mode = 'notify'

    def save(self):
        atomic(self.state, json.dumps(dict(mode=self.mode, checked=self.checked, found=self.found)))

    def stage(self, version, url, digest):
        if self.git or (self.root / '.git').exists():
            raise ValueError('Git 工作区请使用 Git 更新')
        raw = fetch(url, LIMIT)
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError('下载校验失败')
        store = self.root / '.opencoconut'
        versions = store / 'versions'
        if versions.resolve() != versions:
            raise ValueError('不能通过链接安装')
        versions.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=versions) as temp:
            folder = Path(temp) / 'payload'
            folder.mkdir()
            unpack(raw, folder, version)
            # Prepare dependencies before activation. A failed download leaves
            # the running version and its dependencies completely untouched.
            self.prepare(folder)
            folder.rename(versions / version)
        atomic(store / 'current', version)

    @staticmethod
    def prepare(folder):
        import subprocess
        import sys
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', '-c',
                        'import sys;sys.path.insert(0,sys.argv[1]);from backend import bootstrap;bootstrap.ensure()',
                        str(folder)], cwd=folder, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=240)

    def check(self, install=False):
        try:
            info = latest()
            with self.lock:
                self.found = info[0] if info else ''
                self.checked = int(time.time())
                self.save()
                should_install = install or self.mode == 'auto'
            if info and should_install and launcher.number(info[0]) > self.highest():
                self.stage(*info)
        except Exception:
            self.error = '更新未完成，请检查网络、安装目录权限和发布包校验信息。当前版本仍可使用。'
        finally:
            with self.lock:
                self.busy = False

    def highest(self):
        active = launcher.active(self.root)
        return max(launcher.number(self.version), launcher.number((active / 'VERSION').read_text('ascii').strip()))

    def action(self, command, mode=None):
        with self.lock:
            if command == 'mode':
                if mode not in MODES or (self.git and mode == 'auto') or self.busy:
                    raise ValueError('无法切换更新方式')
                self.mode = mode
                self.save()
            elif command in ('startup', 'check', 'install'):
                due = self.mode != 'off' and not 0 <= time.time() - self.checked < DAY
                if not self.busy and (command != 'startup' or due):
                    if command == 'install' and self.git:
                        raise ValueError('Git 工作区请使用 Git 更新')
                    self.error, self.busy = '', True
                    threading.Thread(target=self.check, args=(command == 'install',), daemon=True).start()
            elif command != 'status':
                raise ValueError('未知更新操作')
            top = self.highest()
            return dict(version=self.version, git=self.git, mode=self.mode, busy=self.busy,
                        checked=self.checked, latest=self.found, error=self.error,
                        pending='.'.join(map(str, top)) if top > launcher.number(self.version) else '',
                        available=bool(self.found and launcher.number(self.found) > top))


service = Updater(launcher.ROOT, paths.BASE, paths.state_dir())
