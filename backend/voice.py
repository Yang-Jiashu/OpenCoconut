"""One SDP handshake per explicit WebRTC call. Optional local ASR lives in voice_asr."""
import http.client
import json
import os
import re
import secrets
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import remembered_keys
from .credentials import account
from .remembered_keys import Secret


_DEFAULT = 'gpt-realtime-mini'
_LIMIT = 128 * 1024
_STALE = '语音设置已变更，请重新打开语音面板。'
_LOCK = threading.Lock()
_SESSIONS = {}


@dataclass(frozen=True)
class _Session:
    model: str
    key: Secret
    raw: Optional[bytes] = field(repr=False)
    disable_env: bool = False
    revision: str = field(default_factory=lambda: secrets.token_hex(16))

    def public(self, data):
        result = dict(model=self.model, revision=self.revision, hasKey=bool(self.key.value))
        if data.get('includeStorage') is True:
            result.update(self.key.storage())
        return result


def _model(value):
    if (not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', value)
            or value.lower().startswith('sk-')):
        raise ValueError('请填写有效的实时语音模型 ID。')
    return value


def _load(path, *, retry=False):
    previous = _SESSIONS.get(path)
    try:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise ValueError
        raw = None
        if path.exists():
            with path.open('rb') as src:
                raw = src.read(1025)
            if len(raw) > 1024:
                raise ValueError
        if previous and previous.raw == raw and not (retry and previous.key.error):
            return previous
        doc = json.loads(raw) if raw is not None else {'model': _DEFAULT}
        model = _model(doc['model'])
        saved, disable_env = doc.get('remembered', False), doc.get('disableEnvironment', False)
        if not isinstance(saved, bool) or not isinstance(disable_env, bool):
            raise ValueError
        # The destination is fixed. Never borrow a text provider's credential.
        if saved:
            key = Secret.restore(account(path.parent, 'openai-realtime'))
            if key.error and previous and previous.raw == raw:
                return previous
        elif disable_env or previous:
            key = Secret()
        else:
            key = Secret.environment(os.environ.get('OPENCOCONUT_AI_VOICE_KEY', ''))
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        raise ValueError('无法读取语音设置，请检查本机配置和语音环境密钥。') from None
    current = _Session(model, key, raw, disable_env)
    _SESSIONS[path] = current
    return current


def settings(state_dir, data):
    path = state_dir / 'voice-model.json'
    with _LOCK:
        current = _load(path, retry=data.get('command') == 'get')
        if data.get('command') == 'get':
            return current.public(data)
        if data.get('command') != 'save':
            raise ValueError('未知语音设置操作。')
        if 'revision' in data and data['revision'] != current.revision:
            raise ValueError(_STALE)
        model = _model(data.get('model', current.model))
        key, secret_change = current.key.edit(data)
        disable_env = current.disable_env or data.get('apiKey') == ''
        raw = current.raw
        if model != current.model or secret_change is not None or disable_env != current.disable_env:
            doc = dict(model=model)
            if key.remembered:
                # Rotate the marker even if only the secret has changed.
                doc.update(remembered=True, change=secrets.token_hex(16))
            if disable_env:
                doc['disableEnvironment'] = True
            raw = json.dumps(doc).encode()
            slot = account(path.parent, 'openai-realtime')
            try:
                remembered_keys.write(path, raw, slot, secret_change)
            except OSError:
                raise ValueError('无法保存语音模型设置，请检查本机数据目录。') from None
        session = _Session(model, key, raw, disable_env)
        _SESSIONS[path] = session
        return session.public(data)


def _valid_sdp(value):
    if (not isinstance(value, str) or not 0 < len(value) <= _LIMIT
            or not re.fullmatch(r'v=0\r?\n[\t\r\n -~]+', value)):
        return False
    # This feature requires an audio track and a control channel only.
    media = [line.partition(' ')[0] for line in value.splitlines() if line.startswith('m=')]
    return sorted(media) == ['m=application', 'm=audio']


def _exchange(session, offer):
    config = dict(type='realtime', model=session.model, audio={
        'input': {'turn_detection': dict(type='server_vad', create_response=True,
                                         interrupt_response=True)},
        'output': {'voice': 'marin'}
    })
    boundary = secrets.token_hex(24)
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="sdp"\r\n'
        f'Content-Type: application/sdp\r\n\r\n{offer}\r\n'
        f'--{boundary}\r\nContent-Disposition: form-data; name="session"\r\n'
        f'Content-Type: application/json\r\n\r\n{json.dumps(config)}\r\n'
        f'--{boundary}--\r\n'
    ).encode('ascii')
    headers = {'Authorization': 'Bearer ' + session.key.value, 'Accept': 'application/sdp',
               'Content-Type': 'multipart/form-data; boundary=' + boundary}
    # HTTPConnection does not forward credentials on redirects. Discard all
    # error bodies, which may quote request details or carry sensitive SDP.
    conn = http.client.HTTPSConnection('api.openai.com', timeout=20)
    conn.set_debuglevel(0)
    try:
        conn.request('POST', '/v1/realtime/calls', body=body, headers=headers)
        response = conn.getresponse()
        return response.status, response.read(_LIMIT + 1) if response.status in (200, 201) else b''
    finally:
        conn.close()


def connect(state_dir, data):
    path = state_dir / 'voice-model.json'
    with _LOCK:
        session = _load(path)
        if data.get('revision') != session.revision:
            raise ValueError(_STALE)
    if session.key.error:
        raise ValueError(session.key.error)
    if not session.key.value:
        raise ValueError('请先设置 OpenAI 实时语音 API 密钥。')
    offer = data.get('sdp')
    if not _valid_sdp(offer):
        raise ValueError('浏览器生成的语音连接请求无效，请重新连接。')
    try:
        status, raw = _exchange(session, offer)
        answer = raw.decode('ascii')
    except Exception:
        raise ValueError('无法连接 OpenAI 语音服务，请检查网络和证书。') from None
    if status in (401, 403):
        raise ValueError('语音服务拒绝访问，请核对密钥与模型权限。')
    if status == 429:
        raise ValueError('语音服务已限流，请检查额度或稍后重试。')
    if status not in (200, 201) or not _valid_sdp(answer):
        raise ValueError('语音连接失败，请核对实时模型 ID 与服务状态。')
    with _LOCK:
        if _load(path) is not session:
            raise ValueError(_STALE)
    return dict(sdp=answer)
