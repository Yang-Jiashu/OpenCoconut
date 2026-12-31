"""ModelBest settings, with one-use connection tickets instead of key export."""
import json
import re
import secrets
import threading
import time

from . import credential_store, remembered_keys
from .credentials import account


_SITES = {'modelbest': 'api.modelbest.cn', 'modelbest-ai': 'api.modelbest.ai'}
_LOCK = threading.Lock()
_TICKETS = {}
_STALE = '语音设置已更改，请重新打开语音设置。'
_MISSING = '没有找到该站点的密钥，请在语音设置中重新输入。'


def _read(path):
    try:
        if path.is_symlink():
            raise ValueError
        if not path.exists():
            return '', set(), 'initial'
        if not path.is_file():
            raise ValueError
        with path.open('rb') as handle:
            raw = handle.read(1025)
        if len(raw) > 1024:
            raise ValueError
        config = json.loads(raw)
        active, saved, revision = config['active'], config['saved'], config['revision']
        if (not isinstance(saved, list) or not set(saved).issubset(_SITES)
                or active != '' and active not in saved or not re.fullmatch('[0-9a-f]{32}', revision)):
            raise ValueError
        return active, set(saved), revision
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError('无法读取 ModelBest 站点设置，请检查本机配置。') from None


def _slot(path, site):
    return account(path.parent, 'modelbest', _SITES[site])


def settings(state_dir, data):
    path = state_dir / 'modelbest.json'
    with _LOCK:
        active, saved, revision = _read(path)
        command = data.get('command')
        site = data.get('provider', '')
        if command != 'get' and data.get('revision') != revision:
            raise ValueError(_STALE)
        if command == 'ticket':
            omni = data.get('omni', False)
            if not active or active != site or not isinstance(omni, bool):
                raise ValueError(_STALE)
            now = time.monotonic()
            for token, item in list(_TICKETS.items()):
                if item[0] <= now:
                    del _TICKETS[token]
            if len(_TICKETS) >= 32:
                raise ValueError('请稍后再连接。')
            ticket = secrets.token_urlsafe(32)
            _TICKETS[ticket] = (now + 15, path, revision, site, omni)
            return dict(ticket=ticket)
        if command == 'save':
            # Empty provider only deselects ModelBest. Never persist a
            # self-hosted URL, audio permissions, or a session-only secret.
            if not isinstance(site, str) or (site != '' and site not in _SITES):
                raise ValueError('未知语音站点。')
            value = data.get('apiKey')
            if 'apiKey' in data and (not site or not isinstance(value, str)
                                     or not re.fullmatch(r'[A-Za-z0-9._~-]{0,2048}', value)):
                raise ValueError('请检查 ModelBest 密钥格式。')
            if value:
                saved.add(site)
            elif value == '':
                saved.discard(site)
            elif site and site not in saved:
                raise ValueError(_MISSING)
            active = site if site in saved else ''
            revision = secrets.token_hex(16)
            raw = json.dumps(dict(active=active, saved=sorted(saved), revision=revision)).encode()
            try:
                remembered_keys.write(path, raw, _slot(path, site) if site else '', value)
            except OSError:
                raise ValueError('无法保存 ModelBest 站点设置，请检查本机数据目录。') from None
        elif command != 'get':
            raise ValueError('未知语音设置操作。')
        return dict(active=active, saved=sorted(saved), revision=revision,
                    canRemember=credential_store.available())


def redeem(state_dir, token):
    """Internal relay only. No HTTP operation returns the stored credential."""
    with _LOCK:
        item = _TICKETS.pop(token, None)
        if not item or item[0] <= time.monotonic() or item[1] != state_dir / 'modelbest.json':
            raise ValueError(_STALE)
        _, path, revision, site, omni = item
        active, saved, current = _read(path)
        if active != site or site not in saved or current != revision:
            raise ValueError(_STALE)
        key = remembered_keys.load(_slot(path, site))
        if not re.fullmatch(r'[A-Za-z0-9._~-]{1,2048}', key):
            raise ValueError(_MISSING)
        return _SITES[site], 'omni' if omni else 'audio', key
