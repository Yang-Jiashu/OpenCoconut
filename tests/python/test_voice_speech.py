"""Local speech tests with a mocked renderer. No audio is played."""
import base64
import io
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import wave

from backend import server, voice_speech


def _wav():
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(b'\x05\0' * 100)
    return output.getvalue()


class VoiceSpeechTests(unittest.TestCase):
    def setUp(self):
        platform = patch.object(voice_speech.sys, 'platform', 'darwin')
        platform.start()
        self.addCleanup(platform.stop)
        proc = patch.object(voice_speech.subprocess, 'run')
        self.run = proc.start()
        self.addCleanup(proc.stop)
        self.raw = _wav()
        self.run.side_effect = self.synthesize

    def synthesize(self, args, **kwargs):
        (Path(kwargs['cwd']) / 'speech.wav').write_bytes(self.raw)

    def test_stdin_only_fixed_mac_voices_and_cleanup(self):
        for lang, voice in (('zh', 'Tingting'), ('en', 'Samantha')):
            text = '测试' if lang == 'zh' else 'a' * 1400
            with patch.dict(os.environ, {'OPENCOCONUT_AI_VOICE_KEY': 'private'}):
                result = server.action(dict(op='voiceSpeak', text=text, lang=lang,
                                            voice='private', output='private', url='https://invalid.example'))
            self.assertEqual(base64.b64decode(result['wav'], validate=True), self.raw)
            (args,), options = self.run.call_args
            self.assertEqual(args, ['/usr/bin/say', '-v', voice, '--data-format=LEI16@16000',
                                    '-o', 'speech.wav', '-f', '-'])
            self.assertEqual(options['input'], text.encode('utf8'))
            self.assertEqual(options['env'], {})
            self.assertTrue(options['check'])
            self.assertFalse(options.get('shell'))
            self.assertEqual(options['stderr'], subprocess.DEVNULL)
            self.assertEqual(options['stdout'], subprocess.DEVNULL)
            self.assertLessEqual(options['timeout'], 20)
            self.assertFalse(Path(options['cwd']).exists())

    def test_rejects_commands_controls_bad_language_and_oversized_input(self):
        for data in (None, {}, dict(lang='en', text=[]), dict(lang='fake', text='one'),
                     *(dict(lang='zh', text=t) for t in ('', '  ', 'x'*1401, 'a[[rate 100]]',
                                                         'a[[', 'a\x01', 'a\0b', '\ud800'))):
            with self.assertRaises(ValueError):
                voice_speech.render(data)
        self.run.assert_not_called()

    def test_errors_release_slots_delete_files_and_hide_output(self):
        data = dict(lang='en', text='sample')
        for error in (OSError('private'), subprocess.TimeoutExpired('private', 20),
                      subprocess.CalledProcessError(1, 'private')):
            self.run.side_effect = error
            with self.assertRaises(ValueError) as exc:
                voice_speech.render(data)
            self.assertNotIn('private', str(exc.exception))
            self.assertFalse(Path(self.run.call_args.kwargs['cwd']).exists())
        self.run.side_effect = self.synthesize
        with patch.object(voice_speech, '_LIMIT', 256):
            for self.raw in (b'bad data', _wav()[:-1], _wav() + bytes(13)):
                with self.assertRaises(ValueError):
                    voice_speech.render(data)
                self.assertFalse(Path(self.run.call_args.kwargs['cwd']).exists())
        with voice_speech._SLOTS, voice_speech._SLOTS, self.assertRaisesRegex(ValueError, '正在生成'):
            voice_speech.render(data)
        self.raw = _wav()
        self.assertTrue(voice_speech.render(data)['wav'])

    def test_optional_linux_and_windows_backends_render_to_file(self):
        with patch.object(voice_speech.sys, 'platform', 'linux'), patch.object(Path, 'is_file') as exists:
            exists.side_effect = [True, False, True, False, False]
            for app, voice in (('espeak-ng', 'cmn'), ('espeak', 'zh')):
                args, env = voice_speech._command('zh', '.')
                self.assertEqual(args, [str(Path('/usr/bin') / app), '-v', voice, '-b', '1',
                                        '-w', 'speech.wav', '--stdin'])
                self.assertEqual(env, {})
            with self.assertRaises(ValueError):
                voice_speech._command('en', '.')
        with patch.object(voice_speech.sys, 'platform', 'win32'), patch.dict(os.environ, {
                'SystemRoot': str(Path.cwd()), 'OPENCOCONUT_AI_VOICE_KEY': 'private-key'}):
            voice_speech.render(dict(text='sample input', lang='en'))
            (args,), options = self.run.call_args
            self.assertIn('-NoProfile', args)
            self.assertIn('SetOutputToWaveFile', args[-1])
            self.assertNotIn('sample input', repr(args))
            self.assertEqual(options['input'], b'sample input')
            self.assertNotIn('private-key', repr(options['env']))
            self.assertEqual(options['env']['VOICE_LANG'], 'en')
