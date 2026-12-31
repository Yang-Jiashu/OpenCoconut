"""Optional OS credentials and their non-secret, per-profile settings."""
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Optional

from . import credential_store


def load(slot: str) -> str:
    if not credential_store.available():
        raise ValueError('系统凭据存储不可用，请先解锁或安装相应组件。')
    return credential_store.get(slot)


def _set(slot, value):
    if value:
        credential_store.put(slot, value)
    else:
        credential_store.delete(slot)


def write(path, raw: bytes, slot: str, value: Optional[str] = None):
    """Stage metadata before changing the OS entry. None leaves it untouched."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(raw)
        old = None if value is None else load(slot)
        if old != value:
            _set(slot, value)
        try:
            os.replace(tmp.name, path)
        except OSError:
            if old != value:
                try:
                    _set(slot, old)
                except ValueError:
                    raise ValueError('保存失败，未能恢复原密钥，请核对系统凭据存储。') from None
            raise
    finally:
        try:
            os.unlink(tmp.name)
        except FileNotFoundError:
            pass


def _validate(value):
    if not isinstance(value, str) or not re.fullmatch(r'[!-~]{0,8192}', value):
        raise ValueError('密钥格式无效，请检查空格或换行。')
    return value


@dataclass(frozen=True)
class Secret:
    value: str = field(default='', repr=False)
    remembered: bool = False
    ambient: bool = False
    error: str = ''

    @classmethod
    def environment(cls, value):
        return cls(_validate(value), ambient=bool(value))

    @classmethod
    def restore(cls, slot):
        # A missing/locked entry must neither select an environment key nor
        # block access to settings for replacing or removing the saved entry.
        try:
            value = _validate(load(slot))
            if value:
                return cls(value, remembered=True)
            error = '系统中未找到已保存的密钥，请重新填写或清除。'
        except ValueError:
            error = '无法读取已保存的密钥，请检查系统凭据存储是否可用。'
        return cls(remembered=True, error=error)

    def storage(self):
        result = dict(remembered=self.remembered, canRemember=credential_store.available())
        if self.error:
            result['storageError'] = self.error
        return result

    def edit(self, data):
        """Return the next session secret and an optional OS store mutation."""
        typed = 'apiKey' in data
        remember = data.get('remember', self.remembered and not typed)
        if not isinstance(remember, bool):
            raise ValueError('无效的密钥保存选项。')
        if not typed and remember == self.remembered:
            return self, None
        if not typed and self.ambient:
            raise ValueError('环境变量中的密钥不会自动保存，请手动填写需要记住的密钥。')
        if not typed and self.error:
            raise ValueError(self.error)
        key = _validate(data['apiKey']) if typed else self.value
        if remember and not key and not typed:
            raise ValueError('请先输入要记住的密钥。')
        if remember and key:
            return Secret(key, remembered=True), key
        return Secret(key), '' if self.remembered else None
