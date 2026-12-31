"""OS-backed API keys. Only the service name and an opaque account ID are public."""
from contextlib import ExitStack
import ctypes as c
import os
import re
import subprocess
import sys


_SERVICE = 'io.github.yang-jiashu.opencoconut'
_SECURITY = '/System/Library/Frameworks/Security.framework/Security'
_CORE = '/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation'
_SECRET_TOOL = '/usr/bin/secret-tool'
_ERROR = '无法访问系统密钥库。请检查密钥库是否已解锁，或取消记住密钥后重试。'
_PTR, _DWORD = c.c_void_p, c.c_uint32


def available() -> bool:
    """Check for a backend without querying accounts or prompting for access."""
    try:
        if sys.platform == 'darwin':
            return bool(c.CDLL(_SECURITY).SecItemCopyMatching)
        if sys.platform == 'win32':
            return bool(c.WinDLL('advapi32').CredReadW)
        return (sys.platform == 'linux' and os.access(_SECRET_TOOL, os.X_OK)
                and bool(os.environ.get('DBUS_SESSION_BUS_ADDRESS') or os.environ.get('XDG_RUNTIME_DIR')))
    except (AttributeError, OSError):
        return False


def _bind(lib, name, result, *args):
    func = getattr(lib, name)
    func.argtypes, func.restype = args, result
    return func


def _constant(lib, name):
    return _PTR.in_dll(lib, name).value


def _mac(action, account, data):
    sec, cf = c.CDLL(_SECURITY), c.CDLL(_CORE)
    release = _bind(cf, 'CFRelease', None, _PTR)
    create_string = _bind(cf, 'CFStringCreateWithCString', _PTR, _PTR, c.c_char_p, _DWORD)
    create_dict = _bind(cf, 'CFDictionaryCreate', _PTR, _PTR, c.POINTER(_PTR),
                        c.POINTER(_PTR), c.c_long, _PTR, _PTR)
    missing = -25300  # errSecItemNotFound

    with ExitStack() as cleanup:
        def owned(obj):
            if not obj:
                raise ValueError
            cleanup.callback(release, obj)
            return obj

        def attributes(fields):
            pointers = _PTR * len(fields)
            keys = pointers(*(_constant(sec, name) for name in fields))
            values = pointers(*fields.values())
            # The query only borrows the objects, all owned by this stack or the OS.
            return owned(create_dict(None, keys, values, len(fields), None, None))

        query = dict(kSecClass=_constant(sec, 'kSecClassGenericPassword'),
                     kSecAttrService=owned(create_string(None, _SERVICE.encode(), 0x08000100)),
                     kSecAttrAccount=owned(create_string(None, account.encode(), 0x08000100)),
                     kSecUseAuthenticationUI=_constant(sec, 'kSecUseAuthenticationUIFail'))
        if action == 'get':
            result = _PTR()
            query['kSecReturnData'] = _constant(cf, 'kCFBooleanTrue')
            find = _bind(sec, 'SecItemCopyMatching', c.c_int32, _PTR, c.POINTER(_PTR))
            status = find(attributes(query), c.byref(result))
            if status == missing:
                return b''
            if status:
                raise ValueError
            ref = owned(result.value)
            size = _bind(cf, 'CFDataGetLength', c.c_long, _PTR)(ref)
            ptr = _bind(cf, 'CFDataGetBytePtr', _PTR, _PTR)(ref)
            if not ptr or not 0 < size <= 8192:
                raise ValueError
            return c.string_at(ptr, size)
        if action == 'delete':
            status = _bind(sec, 'SecItemDelete', c.c_int32, _PTR)(attributes(query))
            if status not in (0, missing):
                raise ValueError
        else:
            blob = _bind(cf, 'CFDataCreate', _PTR, _PTR, c.c_char_p, c.c_long)
            change = dict(kSecValueData=owned(blob(None, data, len(data))))
            update = _bind(sec, 'SecItemUpdate', c.c_int32, _PTR, _PTR)
            status = update(attributes(query), attributes(change))
            if status == missing:
                add = _bind(sec, 'SecItemAdd', c.c_int32, _PTR, _PTR)
                status = add(attributes({**query, **change}), None)
            if status:
                raise ValueError


class _Credential(c.Structure):
    # wincred.h CREDENTIALW. Generic credentials store an opaque byte blob.
    _fields_ = [('Flags', _DWORD), ('Type', _DWORD), ('TargetName', c.c_wchar_p),
                ('Comment', c.c_wchar_p), ('LastWritten', _DWORD * 2),
                ('CredentialBlobSize', _DWORD), ('CredentialBlob', _PTR),
                ('Persist', _DWORD), ('AttributeCount', _DWORD), ('Attributes', _PTR),
                ('TargetAlias', c.c_wchar_p), ('UserName', c.c_wchar_p)]


def _windows(action, account, data):
    api = c.WinDLL('advapi32', use_last_error=True)
    target, generic, missing = _SERVICE + ':' + account, 1, 1168
    if action == 'get':
        result = c.POINTER(_Credential)()
        read = _bind(api, 'CredReadW', c.c_int, c.c_wchar_p, _DWORD, _DWORD, c.POINTER(type(result)))
        if not read(target, generic, 0, c.byref(result)):
            if c.get_last_error() == missing:
                return b''
            raise ValueError
        try:
            record = result.contents
            if not record.CredentialBlob or not 0 < record.CredentialBlobSize <= 2560:
                raise ValueError
            return c.string_at(record.CredentialBlob, record.CredentialBlobSize)
        finally:
            _bind(api, 'CredFree', None, _PTR)(result)
    if action == 'delete':
        remove = _bind(api, 'CredDeleteW', c.c_int, c.c_wchar_p, _DWORD, _DWORD)
        if not remove(target, generic, 0) and c.get_last_error() != missing:
            raise ValueError
    else:
        if len(data) > 2560:
            raise ValueError
        buf = c.create_string_buffer(data)
        record = _Credential(Type=generic, TargetName=target, UserName=account,
                             CredentialBlobSize=len(data), CredentialBlob=c.addressof(buf),
                             Persist=2)  # CRED_PERSIST_LOCAL_MACHINE (current user only)
        write = _bind(api, 'CredWriteW', c.c_int, c.POINTER(_Credential), _DWORD)
        if not write(c.byref(record), 0):
            raise ValueError


def _linux(action, account, data):
    args = {'put': ['store', '--label=OpenCoconut'], 'get': ['lookup'], 'delete': ['clear']}
    # Never use the project PATH. Pass the API key over a pipe, never argv.
    command = [_SECRET_TOOL, *args[action], 'service', _SERVICE, 'account', account]
    env = {k: os.environ[k] for k in ('HOME', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR')
           if k in os.environ}
    result = subprocess.run(command, input=data, capture_output=True, timeout=8, env=env)
    if result.returncode:
        if action != 'put' and result.returncode == 1 and not result.stderr and not result.stdout:
            return b'' if action == 'get' else None
        raise ValueError
    if action == 'get':
        return result.stdout.rstrip(b'\r\n')


def _access(action, account, value=''):
    try:
        if not isinstance(account, str) or not re.fullmatch('[a-fA-F0-9]{1,128}', account):
            raise ValueError
        if action == 'put' and (not isinstance(value, str) or not re.fullmatch(r'[!-~]{1,8192}', value)):
            raise ValueError
        handler = {'darwin': _mac, 'win32': _windows, 'linux': _linux}.get(sys.platform)
        if not handler:
            raise ValueError
        result = handler(action, account, value.encode('ascii'))
        if action == 'get':
            if not re.fullmatch(rb'[!-~]{0,8192}', result):
                raise ValueError
            return result.decode('ascii')
    except (ValueError, OSError, AttributeError, TypeError, c.ArgumentError, subprocess.SubprocessError):
        raise ValueError(_ERROR) from None


def get(account: str) -> str:
    """Return an empty string for an absent item. Never mask vault errors as misses."""
    return _access('get', account)


def put(account: str, value: str) -> None:
    _access('put', account, value)


def delete(account: str) -> None:
    _access('delete', account)
