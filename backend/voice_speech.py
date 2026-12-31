"""Render a short answer to an in-memory WAV response. Never play on the host."""
import base64
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import wave


_SLOTS = threading.BoundedSemaphore(2)  # Allow a new turn while an interrupted render ends.
_LIMIT = 24 * 1024 * 1024
_FAILED = '本机朗读不可用，请检查已安装的系统语音。'
_WINDOWS_SPEECH = r"""
$ErrorActionPreference = 'Stop'
[Console]::InputEncoding = [Text.UTF8Encoding]::new($false)
$text = [Console]::In.ReadToEnd()
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice = $s.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Name.StartsWith('Microsoft ') -and
        $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq $env:VOICE_LANG
    } | Select-Object -First 1
    if (!$voice) { throw 'Missing local voice' }
    $s.SelectVoice($voice.VoiceInfo.Name)
    $s.SetOutputToWaveFile([IO.Path]::Combine([Environment]::CurrentDirectory, 'speech.wav'))
    $s.Speak($text)
} finally { $s.Dispose() }
"""


def _command(lang, folder):
    if sys.platform == 'darwin':
        voice = 'Tingting' if lang == 'zh' else 'Samantha'
        return ['/usr/bin/say', '-v', voice, '--data-format=LEI16@16000',
                '-o', 'speech.wav', '-f', '-'], {}
    if sys.platform == 'linux':
        for name, chinese in (('espeak-ng', 'cmn'), ('espeak', 'zh')):
            path = Path('/usr/bin') / name
            if path.is_file():
                voice = chinese if lang == 'zh' else 'en-us'
                return [str(path), '-v', voice, '-b', '1', '-w', 'speech.wav', '--stdin'], {}
    if sys.platform == 'win32':
        root = Path(os.environ.get('SystemRoot', r'C:\Windows'))
        if root.is_absolute() and not root.as_posix().startswith('//'):
            shell = root / 'System32/WindowsPowerShell/v1.0/powershell.exe'
            env = dict(SystemRoot=str(root), WINDIR=str(root), TEMP=folder, TMP=folder, VOICE_LANG=lang)
            return [str(shell), '-NoProfile', '-NonInteractive', '-Command', _WINDOWS_SPEECH], env
    raise ValueError(_FAILED)


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(_FAILED)
    with path.open('rb') as stream:
        raw = stream.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ValueError(_FAILED)
    with wave.open(io.BytesIO(raw), 'rb') as wav:
        if (wav.getnchannels() != 1 or wav.getsampwidth() != 2 or not wav.getnframes()
                or not 8000 <= wav.getframerate() <= 48000):
            raise ValueError(_FAILED)
        wav.setpos(wav.getnframes() - 1)
        if len(wav.readframes(1)) != 2:
            raise ValueError(_FAILED)
    return dict(wav=base64.b64encode(raw).decode('ascii'))


def render(data):
    text = data.get('text') if isinstance(data, dict) else None
    lang = data.get('lang') if isinstance(data, dict) else None
    # Both say and eSpeak understand embedded commands. Accept plain text only.
    if (lang not in ('zh', 'en') or not isinstance(text, str) or not 0 < len(text) <= 1400
            or not text.strip() or '[[' in text or ']]' in text
            or any(not ch.isprintable() and not ch.isspace() for ch in text)):
        raise ValueError('请提供 1400 字以内的中英文朗读文本。')
    if not _SLOTS.acquire(blocking=False):
        raise ValueError('本机正在生成朗读，请稍后再试。')
    try:
        with tempfile.TemporaryDirectory() as folder:
            args, env = _command(lang, folder)
            subprocess.run(args, cwd=folder, env=env, input=' '.join(text.split()).encode('utf8'),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True,
                           timeout=20, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return _read(Path(folder) / 'speech.wav')
    except (OSError, EOFError, UnicodeError, wave.Error, subprocess.SubprocessError):
        raise ValueError(_FAILED) from None
    finally:
        _SLOTS.release()
