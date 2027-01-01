"""Optional local whisper.cpp transcription for guarded reading, via pipes only."""
import base64
import io
import os
from pathlib import Path
import subprocess
import threading
import wave

from .paths import VENDOR


_DIR = VENDOR / 'voice-asr'
_CLI = 'whisper-cli.exe' if os.name == 'nt' else 'whisper-cli'
_RATE = 16000
_MAX_BYTES = 25 * _RATE * 2
_SLOT = threading.Lock()
_INVALID = '请提供不超过 25 秒的 16 kHz 单声道 PCM16 录音。'
_FAILED = '本地语音识别失败，请检查 whisper.cpp 和模型。'


def _runtime():
    # Never search the open project, PATH or a URL supplied by the browser.
    cli = Path(os.environ.get('OPENCOCONUT_WHISPER_CLI', _DIR / _CLI))
    model = Path(os.environ.get('OPENCOCONUT_WHISPER_MODEL', _DIR / 'ggml-base.bin'))
    try:
        for path in (cli, model):
            if not path.is_absolute() or path.as_posix().startswith('//') or not path.is_file():
                return None
        if cli.name != _CLI or not os.access(cli, os.X_OK):
            return None
        with model.open('rb') as stream:
            if stream.read(4) != b'lmgg':  # GGML magic, little-endian
                return None
        return cli, model
    except (OSError, ValueError):
        return None


def status():
    return dict(available=_runtime() is not None, engine='whisper.cpp')


def _decode(data):
    encoded = data.get('audio') if isinstance(data, dict) else None
    if not isinstance(encoded, str) or not 0 < len(encoded) <= 4 * ((_MAX_BYTES + 2) // 3):
        raise ValueError(_INVALID)
    try:
        pcm = base64.b64decode(encoded, validate=True)
    except ValueError:
        raise ValueError(_INVALID) from None
    if not pcm or len(pcm) > _MAX_BYTES or len(pcm) % 2:
        raise ValueError(_INVALID)
    return pcm


def _wav(pcm):
    stream = io.BytesIO()
    with wave.open(stream, 'wb') as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(_RATE)
        out.writeframes(pcm)
    return stream.getvalue()


def transcribe(data):
    pcm = _decode(data)
    runtime = _runtime()
    if not runtime:
        raise ValueError('本地语音识别未就绪，请先安装 whisper.cpp 和多语言模型。')
    # Whisper can invent speech on near-silent input. Ignore clips whose
    # peak stays below roughly -60 dBFS.
    if not any(abs(sample) > 32 for sample in memoryview(pcm).cast('h')):
        return dict(text='')
    if not _SLOT.acquire(blocking=False):
        raise ValueError('本地语音识别正在运行，请稍后再试。')
    try:
        cli, model = runtime
        # A non-"-" output basename keeps the CLI's console callback enabled
        # with stdin input. No file output formats are selected.
        args = [str(cli), '-m', str(model), '-l', 'auto', '-np', '-nt', '-sns',
                '--prompt', '简体中文。论文编辑，润色摘要，修改标题，公式里的平方和立方。PDF，页码，页面，截图，图标。',
                '-of', 'unused', '-f', '-']
        env = {k: os.environ[k] for k in ('SYSTEMROOT', 'WINDIR') if k in os.environ}
        result = subprocess.run(args, cwd=cli.parent, env=env, input=_wav(pcm),
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=30, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode or len(result.stdout) > 16384 or b'\0' in result.stdout:
            raise ValueError(_FAILED)
        return dict(text=' '.join(result.stdout.decode('utf8').split()))
    except subprocess.TimeoutExpired:
        raise ValueError('本地语音识别超时，请缩短录音后重试。') from None
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise ValueError(_FAILED) from None
    finally:
        _SLOT.release()
