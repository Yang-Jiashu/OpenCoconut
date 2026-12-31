"""Forward an authenticated ModelBest socket without handing its key to a page."""
import asyncio
import base64
import hashlib
import re
import ssl

from . import modelbest


def _request(handler, host):
    headers = handler.headers

    def one(name):
        values = headers.get_all(name, [])
        return values[0] if len(values) == 1 else ''

    protocols = re.fullmatch(r'map\.realtime,\s*oc-ticket\.([A-Za-z0-9_-]{43})',
                             one('Sec-WebSocket-Protocol'))
    nonce = one('Sec-WebSocket-Key')
    if (handler.client_address[0] != '127.0.0.1' or one('Host') != host
            or one('Origin') != 'http://' + host or one('Upgrade').lower() != 'websocket'
            or 'upgrade' not in [t.strip().lower() for t in one('Connection').split(',')]
            or one('Sec-WebSocket-Version') != '13' or not protocols
            or 'Transfer-Encoding' in headers or 'Content-Length' in headers
            or not re.fullmatch(r'[A-Za-z0-9+/]{22}==', nonce)):
        raise ValueError
    return protocols[1], nonce


def _accept(nonce):
    # RFC 6455 §4.2.2. The browser checks this handshake value as well.
    data = (nonce + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode('ascii')
    return base64.b64encode(hashlib.sha1(data).digest())


async def _connect(host):
    return await asyncio.open_connection(host, 443, ssl=ssl.create_default_context(),
                                         server_hostname=host, limit=16384)


async def _handshake(remote, site, mode, key, origin, nonce):
    reader, writer = remote
    # No caller-supplied URL, extension, cookie or downstream ticket is relayed.
    writer.write((
        f'GET /v1/realtime?model=MiniCPM-o-5.5&mode={mode}&ref_audio_lang=zh HTTP/1.1\r\n'
        f'Host: {site}\r\nOrigin: http://{origin}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
        f'Sec-WebSocket-Key: {nonce}\r\nSec-WebSocket-Version: 13\r\n'
        f'Sec-WebSocket-Protocol: map.realtime, map-api-key.{key}\r\n\r\n'
    ).encode('ascii'))
    await writer.drain()
    response = await reader.readuntil(b'\r\n\r\n')
    status, *fields = response[:-4].split(b'\r\n')
    if status.split()[:2] != [b'HTTP/1.1', b'101']:
        raise ValueError
    headers = {}
    for entry in fields:
        name, value = entry.split(b':', 1)
        headers.setdefault(name.lower(), []).append(value.strip())
    if (headers.get(b'sec-websocket-accept') != [_accept(nonce)]
            or headers.get(b'sec-websocket-protocol') != [b'map.realtime']
            or b'sec-websocket-extensions' in headers
            or b'websocket' not in [v.lower() for v in headers.get(b'upgrade', [])]
            or not any(v.strip().lower() == b'upgrade' for line in headers.get(b'connection', [])
                       for v in line.split(b','))):
        raise ValueError


async def _pipe(reader, writer):
    while True:
        block = await reader.read(65536)
        if not block:
            return
        writer.write(block)
        await writer.drain()


async def _relay(handler, host, nonce, site, mode, key):
    remote = local = None
    try:
        try:
            remote = await asyncio.wait_for(_connect(site), 12)
            await asyncio.wait_for(_handshake(remote, site, mode, key, host, nonce), 12)
        except (OSError, asyncio.TimeoutError, asyncio.IncompleteReadError,
                asyncio.LimitOverrunError, ValueError):
            # In particular never forward an upstream error page or redirect.
            handler.send_error(502)
            return
        handler.wfile.write(b'HTTP/1.1 101 Switching Protocols\r\n'
                            b'Upgrade: websocket\r\nConnection: Upgrade\r\n'
                            b'Sec-WebSocket-Protocol: map.realtime\r\n'
                            b'Sec-WebSocket-Accept: ' + _accept(nonce) + b'\r\n\r\n')
        # The browser masks the frames. With extensions disabled on both sides,
        # the relay only copies bytes with backpressure, including close frames.
        local = await asyncio.open_connection(sock=handler.connection.dup())
        tasks = [asyncio.create_task(_pipe(local[0], remote[1])),
                 asyncio.create_task(_pipe(remote[0], local[1]))]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        for pair in (local, remote):
            if pair:
                pair[1].close()


def upgrade(handler, host, state_dir):
    handler.close_connection = True
    try:
        token, nonce = _request(handler, host)
        credentials = modelbest.redeem(state_dir, token)
    except ValueError:
        return handler.send_error(403)
    try:
        asyncio.run(_relay(handler, host, nonce, *credentials))
    except OSError:
        pass  # The user can hang up at any point, even during the upgrade.
