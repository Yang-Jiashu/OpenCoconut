"""Offline transcription tests use dummy files and never record or contact a service."""
import base64
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import wave

from backend import server, voice_asr


def _request(pcm=b'\x01\x02' * 16000, **extra):
    return server.action(dict(op='voiceTranscribe', audio=base64.b64encode(pcm).decode(), **extra))


class VoiceAsrTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.cli = self.root / voice_asr._CLI
        self.cli.write_bytes(b'test')
        self.cli.chmod(0o700)
        self.model = self.root / 'ggml-base.bin'
        self.model.write_bytes(b'lmgg' + bytes(32))
        for change in (patch.object(voice_asr, '_DIR', self.root),
                       patch.dict(os.environ, {'OPENCOCONUT_AI_VOICE_KEY': 'private-key',
                                               'PATH': str(self.root)}, clear=True)):
            change.start()
            self.addCleanup(change.stop)
        run = patch.object(voice_asr.subprocess, 'run')
        self.run = run.start()
        self.addCleanup(run.stop)
        self.run.return_value = subprocess.CompletedProcess([], 0, ' 测试\n phrase.\n'.encode())

    def test_status_and_configuration_are_local_and_optional(self):
        self.assertEqual(server.action(dict(op='voiceAsrStatus')),
                         dict(available=True, engine='whisper.cpp'))
        for key, invalid in [('CLI', voice_asr._CLI), ('MODEL', str(self.root)),
                             ('MODEL', 'https://invalid.example/model.bin')]:
            with self.subTest(key=key), patch.dict(os.environ, {'OPENCOCONUT_WHISPER_'+key: invalid}):
                self.assertFalse(voice_asr.status()['available'])
                with self.assertRaises(ValueError):
                    _request(cli=str(self.cli), model=str(self.model))
        self.model.write_bytes(b'not a GGML model')
        self.assertFalse(voice_asr.status()['available'])
        self.model.unlink()
        self.assertFalse(voice_asr.status()['available'])
        self.run.assert_not_called()

    def test_bound_audio_passes_only_through_stdin_to_fixed_command(self):
        pcm = b'\x34\x12' * (25 * 16000)
        reply = _request(pcm, cli='private-path', model='https://invalid.example', prompt='private-text')
        self.assertEqual(reply, dict(text='测试 phrase.'))
        (args,), kwargs = self.run.call_args
        self.assertEqual(args[0], str(self.cli))
        self.assertEqual(args[args.index('-m') + 1], str(self.model))
        self.assertEqual(args[args.index('-f') + 1], '-')
        self.assertNotIn('private', repr(args))
        self.assertNotIn('https:', repr(args))
        self.assertNotIn('private', repr(kwargs['env']))
        self.assertNotIn('PATH', kwargs['env'])
        self.assertEqual(kwargs['cwd'], self.root)
        self.assertFalse(kwargs.get('shell'))
        self.assertEqual(kwargs['stderr'], subprocess.DEVNULL)
        self.assertEqual(kwargs['stdout'], subprocess.PIPE)
        self.assertLessEqual(kwargs['timeout'], 30)
        with wave.open(io.BytesIO(kwargs['input']), 'rb') as clip:
            self.assertEqual(clip.getparams()[:4], (1, 2, 16000, 25 * 16000))
            self.assertEqual(clip.readframes(clip.getnframes()), pcm)
        self.assertEqual(set(self.root.iterdir()), {self.cli, self.model})

    def test_short_vocabulary_ignores_padding_but_counts_mid_sentence_pause(self):
        voice = b'\x34\x12' * 16000
        pause = bytes(32000)
        self.assertTrue(voice_asr._short_clip(pause + voice + pause))
        self.assertFalse(voice_asr._short_clip(voice + pause + voice))

    def test_prompt_accepts_only_bounded_brand_tokens(self):
        def prompt(terms, seconds=1):
            _request(b'\x34\x12' * (seconds * 16000), logoTerms=terms)
            args = self.run.call_args.args[0]
            return args[args.index('--prompt')+1]

        default = prompt(None)
        for invalid in ('Demo', ['path/Demo'], ['A' * 21], ['Demo', 'a b'], [1], ['Demo'] * 4):
            self.assertEqual(prompt(invalid), default)
        for seconds in (1, 4):
            self.assertIn('Demo 标志', prompt(['Demo'], seconds))

    def test_chinese_mark_followup_keeps_internal_pauses_without_prompting_consent(self):
        padding = bytes(32000)
        voice = b'\x34\x12' * 16000
        pcm = padding + voice + padding + voice + padding
        _request(pcm, logoTerms=['Demo'], markContext=True)
        args = self.run.call_args.args[0]
        self.assertEqual(args[args.index('-l')+1], 'zh')
        prompt = args[args.index('--prompt')+1]
        self.assertIn('Demo', prompt)
        self.assertIn('-nf', args)
        self.assertIn('保留', prompt)
        self.assertNotRegex(prompt, '确认|删掉|去掉|放弃|同意|执行')
        with wave.open(io.BytesIO(self.run.call_args.kwargs['input']), 'rb') as clip:
            self.assertEqual(clip.readframes(clip.getnframes()), bytes(9600)+voice+padding+voice+bytes(9600))
        _request(pcm, logoTerms=['Demo'], markContext='yes')
        args = self.run.call_args.args[0]
        self.assertEqual(args[args.index('-l')+1], 'auto')
        self.assertEqual(self.run.call_args.kwargs['input'], voice_asr._wav(pcm))
        self.assertEqual(voice_asr._trim_padding(padding), padding)

    def test_explicit_absolute_paths_override_defaults(self):
        other = self.root / 'local model.bin'
        self.model.rename(other)
        with patch.object(voice_asr, '_DIR', self.root/'empty'), patch.dict(os.environ, {
                'OPENCOCONUT_WHISPER_CLI': str(self.cli), 'OPENCOCONUT_WHISPER_MODEL': str(other)}):
            self.assertTrue(voice_asr.status()['available'])
            _request()
            self.assertIn(str(other), self.run.call_args.args[0])

    def test_silence_malformed_and_oversized_audio_do_not_start_a_process(self):
        self.assertEqual(_request(bytes(32000)), dict(text=''))
        self.assertEqual(_request(b'\x05\0\xfb\xff' * 8000), dict(text=''))
        for data in (None, [], {}, dict(audio=12), dict(audio=''), dict(audio='\nAAA='),
                     dict(audio='invalid!'), dict(audio='你'), dict(audio='AQ=='),
                     dict(audio='A' * 1066668), dict(audio='A' * 1066672)):
            with self.assertRaises(ValueError):
                voice_asr.transcribe(data)
        self.run.assert_not_called()

    def test_failure_messages_do_not_expose_diagnostics_and_always_release_lock(self):
        for error in (OSError('secret'), subprocess.TimeoutExpired('secret', 30, output=b'secret')):
            self.run.side_effect = error
            with self.assertRaises(ValueError) as exc:
                _request()
            self.assertNotIn('secret', str(exc.exception))
        self.run.side_effect = None
        for code, raw in ((1, b'secret'), (0, b'secret\xff'), (0, b'secret\0'), (0, b'secret' * 4096)):
            self.run.return_value = subprocess.CompletedProcess([], code, raw)
            with self.assertRaises(ValueError) as exc:
                _request()
            self.assertNotIn('secret', str(exc.exception))
        with voice_asr._SLOT, self.assertRaisesRegex(ValueError, '正在运行'):
            _request()
        self.run.return_value = subprocess.CompletedProcess([], 0, b'\n')
        self.assertEqual(_request(), dict(text=''))
