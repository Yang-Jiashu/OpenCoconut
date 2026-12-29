"""Realtime connection tests. All outbound HTTPS calls use an in-memory stub."""
import json
import os
import tempfile
import unittest
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from backend import server, voice


_OFFER = ('v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\n'
          'm=audio 9 UDP/TLS/RTP/SAVPF 111\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n')
_ANSWER = _OFFER.replace('1 1 IN', '2 2 IN')


class VoiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for change in (patch.object(voice, '_SESSIONS', {}),
                       patch.object(server, 'STATE', self.root),
                       patch.dict(os.environ, {'OPENCOCONUT_AI_KEY': 'text-secret',
                                               'OPENCOCONUT_AI_VOICE_KEY': ''})):
            change.start()
            self.addCleanup(change.stop)
        transport = patch.object(voice.http.client, 'HTTPSConnection')
        self.https = transport.start()
        self.addCleanup(transport.stop)
        self.conn = self.https.return_value
        self.response = self.conn.getresponse.return_value
        self.response.status = 201
        self.response.read.return_value = _ANSWER.encode()

    def get(self):
        return server.action(dict(op='voiceSettings', command='get'))

    def save(self, **args):
        return server.action(dict(op='voiceSettings', command='save', **args))

    def connect(self, config, sdp=_OFFER):
        return server.action(dict(op='voiceConnect', revision=config['revision'], sdp=sdp))

    def test_separate_memory_only_key_and_model_persistence(self):
        initial = self.get()
        self.assertEqual(set(initial), {'model', 'revision', 'hasKey'})
        self.assertEqual(initial['model'], 'gpt-realtime-mini')
        self.assertFalse(initial['hasKey'])
        with self.assertRaises(ValueError):
            self.connect(initial)
        config = self.save(model='gpt-realtime', apiKey='voice-secret', revision=initial['revision'])
        self.assertNotEqual(config['revision'], initial['revision'])
        self.assertTrue(config['hasKey'])
        self.assertNotIn('voice-secret', repr(config))
        self.assertNotIn('voice-secret', repr(voice._SESSIONS))
        self.assertEqual(json.loads((self.root/'voice-model.json').read_bytes()), {'model': 'gpt-realtime'})
        self.assertTrue(self.save(revision=config['revision'])['hasKey'])
        with self.assertRaises(ValueError):
            self.save(revision=config['revision'], apiKey='other')
        voice._SESSIONS.clear()
        self.assertEqual(self.get()['model'], 'gpt-realtime')
        self.assertFalse(self.get()['hasKey'])
        self.https.assert_not_called()

    def test_handshake_has_pinned_destination_and_two_multipart_fields(self):
        os.environ['OPENCOCONUT_AI_VOICE_KEY'] = 'voice-secret'
        config = self.get()
        self.assertTrue(config['hasKey'])
        reply = server.action(dict(op='voiceConnect', revision=config['revision'], sdp=_OFFER,
                                   baseUrl='https://invalid.example/', model='ignored', prompt='private'))
        self.assertEqual(reply, {'sdp': _ANSWER})
        self.https.assert_called_once_with('api.openai.com', timeout=20)
        self.conn.close.assert_called_once()
        self.response.read.assert_called_once_with(voice._LIMIT+1)
        args, kwargs = self.conn.request.call_args
        self.assertEqual(args, ('POST', '/v1/realtime/calls'))
        headers = kwargs['headers']
        self.assertEqual(headers['Authorization'], 'Bearer voice-secret')
        self.assertEqual(headers['Accept'], 'application/sdp')
        body = kwargs['body']
        self.assertNotIn(b'voice-secret', body)
        self.assertNotIn(b'private', body)
        parts = BytesParser().parsebytes(('Content-Type: '+headers['Content-Type']+'\r\n\r\n').encode()+body)
        sdp, session = parts.get_payload()
        self.assertEqual(sdp.get_param('name', header='content-disposition'), 'sdp')
        self.assertEqual(sdp.get_content_type(), 'application/sdp')
        self.assertEqual(sdp.get_payload(decode=True), _OFFER.encode())
        self.assertEqual(session.get_param('name', header='content-disposition'), 'session')
        self.assertEqual(session.get_content_type(), 'application/json')
        config = json.loads(session.get_payload())
        self.assertEqual(config['type'], 'realtime')
        self.assertEqual(config['model'], 'gpt-realtime-mini')
        self.assertEqual(config['audio']['output']['voice'], 'marin')
        self.assertEqual(config['audio']['input']['turn_detection'], {
            'type':'server_vad', 'create_response':True, 'interrupt_response':True})
        self.assertFalse(self.save(apiKey='')['hasKey'])

    def test_invalid_key_model_offer_or_stale_revision_cannot_open_connection(self):
        for args in ({'model':''}, {'model':'a b'}, {'model':'sk-secret'}, {'model':'x'*129},
                     {'apiKey':'a\nb'}, {'apiKey':None}):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.save(**args)
        old = self.save(apiKey='key')
        config = self.save(model='gpt-realtime')
        with self.assertRaises(ValueError):
            self.connect(old)
        with self.assertRaises(ValueError):
            server.action(dict(op='voiceConnect', sdp=_OFFER))
        for offer in ('', None, 'v=0\r\n', _OFFER+'m=video 9\r\n', _OFFER+'\0',
                      _OFFER+'a'*voice._LIMIT):
            with self.assertRaises(ValueError):
                self.connect(config, offer)
        self.https.assert_not_called()

    def test_no_error_echo_redirect_or_unbounded_read(self):
        config = self.save(apiKey='secret')
        for status in (301, 401, 403, 429, 500):
            self.response.status = status
            self.response.read.return_value = b'secret'
            with self.assertRaises(ValueError) as err:
                self.connect(config)
            self.assertNotIn('secret', str(err.exception))
        self.response.read.assert_not_called()
        self.assertEqual(self.https.call_count, 5)
        self.response.status = 200
        for data in (b'not sdp', _ANSWER.encode()+b'x'*voice._LIMIT, b'\xff'):
            self.response.read.return_value = data
            with self.assertRaises(ValueError):
                self.connect(config)
        self.conn.request.side_effect = TimeoutError('secret')
        with self.assertRaises(ValueError) as err:
            self.connect(config)
        self.assertNotIn('secret', str(err.exception))
        self.assertEqual(self.conn.close.call_count, 9)

    def test_settings_change_mid_call_discards_answer(self):
        config = self.save(apiKey='key')
        self.conn.request.side_effect = lambda *a, **k: self.save(apiKey='')
        with self.assertRaisesRegex(ValueError, '已变更'):
            self.connect(config)
