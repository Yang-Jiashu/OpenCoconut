"""Real loopback editor and WebSocket frames. The remote peer is a socket pair."""
import asyncio
from contextlib import ExitStack, contextmanager
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch

from backend import credential_store, modelbest, server, voice_relay
from tools.benchmark_ui import local_editor


# RFC 6455 example challenge and response, independent of the relay implementation.
NONCE = 'dGhlIHNhbXBsZSBub25jZQ=='
ACCEPT = b's3pPLMBiTxaQ9kYGzzhZRbK+xOo='
OK = (b'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
      b'Sec-WebSocket-Accept: ' + ACCEPT + b'\r\nSec-WebSocket-Protocol: map.realtime\r\n')
DUMMY = 'only-for-this-relay-test'


def headers(stream):
    data = b''
    while True:
        line = stream.readline()
        if not line:
            raise AssertionError('WebSocket handshake truncated')
        data += line
        if line == b'\r\n':
            return data


class RelayTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.connect = stack.enter_context(patch.object(voice_relay, '_connect', side_effect=OSError))
        stack.enter_context(patch.dict(modelbest._TICKETS, clear=True))
        self.root, self.vault = root, {}
        vault = self.vault
        stack.enter_context(patch.object(credential_store, 'available', return_value=True))
        stack.enter_context(patch.object(credential_store, 'get', side_effect=lambda slot: vault.get(slot, '')))
        stack.enter_context(patch.object(credential_store, 'put', side_effect=vault.__setitem__))
        stack.enter_context(patch.object(credential_store, 'delete', side_effect=vault.pop))
        self.origin = stack.enter_context(local_editor(root))

    def ticket(self, provider='modelbest', omni=False):
        options = dict(op='modelbest', provider=provider)
        config = server.action(dict(options, command='get'))
        stored = server.action(dict(options, command='save', apiKey=DUMMY, revision=config['revision']))
        return server.action(dict(options, command='ticket', revision=stored['revision'], omni=omni))['ticket']

    def test_replace_switch_and_forget_preserve_site_isolation(self):
        def request(config, site='modelbest', command='save', **params):
            result = modelbest.settings(server.STATE, dict(command=command, revision=config['revision'],
                                                          provider=site, **params))
            self.assertNotIn(DUMMY, repr(result))
            self.assertNotIn(DUMMY, (server.STATE/'modelbest.json').read_text())
            return result

        old_ticket = self.ticket()
        cn = modelbest.settings(server.STATE, {'command':'get'})
        with self.assertRaises(ValueError):
            request(cn, 'modelbest-ai', 'ticket')
        ai = request(cn, 'modelbest-ai', apiKey=DUMMY+'-global')
        with self.assertRaises(ValueError):
            modelbest.redeem(server.STATE, old_ticket)
        with self.assertRaises(ValueError):
            request(cn, apiKey='')  # stale settings
        inactive = request(ai, '')
        self.assertFalse(inactive['active'])
        self.assertEqual(len(inactive['saved']), 2)
        updated = request(inactive, apiKey=DUMMY+'-replacement')
        token = request(updated, command='ticket')['ticket']
        self.assertEqual(modelbest.redeem(server.STATE, token), ('api.modelbest.cn', 'audio', DUMMY+'-replacement'))
        forgotten = request(updated, apiKey='')
        self.assertEqual(forgotten['saved'], ['modelbest-ai'])
        self.assertEqual(list(self.vault.values()), [DUMMY+'-global'])
        with self.assertRaises(ValueError):
            request(forgotten)  # cannot silently reuse the other key

    def test_expiration_wrong_profile_and_deleted_entries(self):
        token = self.ticket()
        with patch.object(modelbest.time, 'monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            modelbest.redeem(server.STATE, token)
        with self.assertRaises(ValueError):
            modelbest.redeem(self.root/'other', self.ticket())
        token = self.ticket()
        self.vault.clear()
        with self.assertRaises(ValueError):
            modelbest.redeem(server.STATE, token)

    def test_no_plaintext_fallback_or_untrusted_site(self):
        with patch.object(credential_store, 'available', return_value=False), self.assertRaises(ValueError):
            self.ticket()
        for site, key in [('cpmo', DUMMY), ('api.example.org', DUMMY), ('', DUMMY),
                          ('modelbest', 'invalid\nheader'), ('modelbest', None)]:
            with self.assertRaises(ValueError):
                modelbest.settings(server.STATE, dict(command='save', revision='initial',
                                                      provider=site, apiKey=key))
        self.assertFalse(self.vault)
        self.assertFalse((server.STATE/'modelbest.json').exists())

    def request(self, ticket):
        return (f'GET /modelbest HTTP/1.1\r\nHost: {server.host}\r\nOrigin: {self.origin}\r\n'
                f'Upgrade: websocket\r\nConnection: keep-alive, Upgrade\r\n'
                f'Sec-WebSocket-Key: {NONCE}\r\nSec-WebSocket-Version: 13\r\n'
                f'Sec-WebSocket-Protocol: map.realtime, oc-ticket.{ticket}\r\n')

    @contextmanager
    def browser(self, request):
        addr = ('127.0.0.1', int(server.host.split(':')[1]))
        with socket.create_connection(addr, timeout=5) as client, client.makefile('rb') as stream:
            client.sendall((request + '\r\n').encode('ascii'))
            yield client, stream

    @contextmanager
    def upstream(self, response):
        peer, local = socket.socketpair()
        with peer, local:
            peer.settimeout(5)
            peer.sendall(response)

            async def accept(host):
                return await asyncio.open_connection(sock=local.dup())

            self.connect.side_effect = accept
            with peer.makefile('rb') as stream:
                yield stream

    def test_authenticated_upgrade_and_bidirectional_frames(self):
        for provider, site, mode in [('modelbest','api.modelbest.cn','audio'),
                                     ('modelbest-ai','api.modelbest.ai','omni')]:
            ticket = self.ticket(provider, mode == 'omni')
            request = self.request(ticket) + ('Cookie: private-cookie\r\nAuthorization: private-header\r\n'
                                              'Sec-WebSocket-Extensions: permessage-deflate\r\n')
            frame = b'\x82\x03\x00\xff\x7f'
            reply = OK + b'Set-Cookie: ' + DUMMY.encode() + b'\r\nX-Private: upstream\r\n\r\n' + frame
            with self.upstream(reply) as remote, self.browser(request) as (client, browser):
                response = headers(browser)
                self.assertTrue(response.startswith(b'HTTP/1.1 101 '))
                self.assertIn(b'Sec-WebSocket-Protocol: map.realtime\r\n', response)
                self.assertIn(b'Sec-WebSocket-Accept: ' + ACCEPT + b'\r\n', response)
                for value in (DUMMY.encode(), ticket.encode(), b'Set-Cookie', b'X-Private'):
                    self.assertNotIn(value, response)
                self.connect.assert_awaited_once_with(site)
                self.connect.reset_mock()
                sent = headers(remote).decode('ascii')
                self.assertTrue(sent.startswith('GET /v1/realtime?model=MiniCPM-o-5.5&mode=' + mode
                                                + '&ref_audio_lang=zh HTTP/1.1\r\n'))
                self.assertIn(f'Host: {site}\r\n', sent)
                self.assertIn(f'Sec-WebSocket-Protocol: map.realtime, map-api-key.{DUMMY}\r\n', sent)
                for value in (ticket, 'oc-ticket', 'Cookie:', 'Authorization:', 'permessage-deflate'):
                    self.assertNotIn(value, sent)
                self.assertEqual(browser.read(len(frame)), frame)
                # The masked "Hello" frame from RFC 6455 must arrive byte-for-byte.
                masked = bytes.fromhex('818537fa213d7f9f4d5158')
                client.sendall(masked)
                self.assertEqual(remote.read(len(masked)), masked)
            with self.browser(request) as (_, stream):
                self.assertIn(b' 403 ', headers(stream))
            self.connect.assert_not_awaited()

    def test_invalid_requests_rejected_before_ticket_redemption(self):
        ticket = self.ticket()
        request = self.request(ticket)
        for raw in (request.replace(self.origin, 'https://example.invalid'),
                    request + 'Origin: ' + self.origin + '\r\n',
                    request.replace('Version: 13', 'Version: 12'),
                    request.replace(NONCE, 'invalid'),
                    request.replace('keep-alive, Upgrade', 'keep-alive'),
                    request.replace('map.realtime', 'other'),
                    request.replace(ticket, 'short'),
                    request + 'Content-Length: 0\r\n'):
            with self.browser(raw) as (_, stream):
                self.assertIn(b' 403 ', headers(stream))
        self.assertIn(ticket, modelbest._TICKETS)
        self.connect.assert_not_awaited()

    def test_invalid_upstream_handshake_does_not_leak_error_or_headers(self):
        for first in (b'HTTP/1.1 401 Unauthorized\r\n', b'HTTP/1.1 302 Redirect\r\n',
                      OK.replace(ACCEPT, b'wrong'), OK.replace(b'map.realtime', b'other'),
                      OK + b'Sec-WebSocket-Extensions: permessage-deflate\r\n',
                      OK.replace(b'Upgrade: websocket\r\n', b'')):
            ticket = self.ticket()
            reply = first + b'X-Private: private-value\r\n\r\n' + DUMMY.encode()
            with self.upstream(reply), self.browser(self.request(ticket)) as (_, stream):
                body = stream.read()
                self.assertIn(b' 502 ', body)
                for value in (ticket.encode(), DUMMY.encode(), b'private-value'):
                    self.assertNotIn(value, body)


class UpstreamTests(unittest.TestCase):
    def test_uses_tls_and_checks_the_selected_server_name(self):
        host = 'api.modelbest.cn'
        with patch.object(voice_relay.ssl, 'create_default_context') as context, \
                patch.object(asyncio, 'open_connection') as connect:
            asyncio.run(voice_relay._connect(host))
            context.assert_called_once_with()
            self.assertEqual(connect.await_args.args, (host, 443))
            self.assertIs(connect.await_args.kwargs['ssl'], context.return_value)
            self.assertEqual(connect.await_args.kwargs['server_hostname'], host)
