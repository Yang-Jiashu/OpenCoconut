"""Build optional offline speech recognition using CMake, a C++ compiler and curl."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


_DEST = Path(__file__).resolve().parents[1] / 'vendor' / 'voice-asr'
_VERSION = '1.9.6'
_SOURCE = 'https://codeload.github.com/ggml-org/whisper.cpp/zip/refs/tags/v' + _VERSION
_SOURCE_SHA256 = 'b30a7eb598a85356d85ef31e1116b2dd22edeeb45393262cc2ee40ba64745011'
_MODEL = 'ggml-base.bin'
_MODEL_SHA256 = '60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe'
_CLI = 'whisper-cli.exe' if os.name == 'nt' else 'whisper-cli'


def _download(url, target, expected):
    print('Downloading', target.name, flush=True)
    subprocess.run(['curl', '-q', '--fail', '--location', '--proto', '=https',
                    '--max-time', '300', '--max-filesize', '150000000',
                    '--output', str(target), url], check=True)
    digest = hashlib.sha256()
    with target.open('rb') as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b''):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError('Checksum mismatch for ' + target.name)


def install(mirror=False):
    if not shutil.which('cmake') or not shutil.which('curl'):
        raise RuntimeError('Install CMake, a C++ compiler and curl first.')
    host = 'hf-mirror.com' if mirror else 'huggingface.co'
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        archive, build = work / 'whisper.cpp.zip', work / 'build'
        _download(_SOURCE, archive, _SOURCE_SHA256)
        with zipfile.ZipFile(archive) as source:
            source.extractall(work)
        subprocess.run(['cmake', '-S', str(work / ('whisper.cpp-' + _VERSION)), '-B', str(build),
                        '-DCMAKE_BUILD_TYPE=Release', '-DWHISPER_BUILD_TESTS=OFF',
                        '-DWHISPER_BUILD_SERVER=OFF', '-DBUILD_SHARED_LIBS=OFF',
                        '-DGGML_METAL=OFF', '-DGGML_CCACHE=OFF'], check=True)
        subprocess.run(['cmake', '--build', str(build), '--target', 'whisper-cli',
                        '--config', 'Release', '--parallel', '4'], check=True)
        binary = build / 'bin' / _CLI
        if not binary.is_file():
            binary = build / 'bin' / 'Release' / _CLI  # Visual Studio
        _download(f'https://{host}/ggerganov/whisper.cpp/resolve/main/{_MODEL}',
                  work / _MODEL, _MODEL_SHA256)
        _DEST.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=_DEST) as staging:
            for src in (binary, work / _MODEL):
                shutil.copy(src, staging)
            for name in (_MODEL, _CLI):
                os.replace(Path(staging) / name, _DEST / name)
    print('Installed whisper.cpp and the multilingual base model in', _DEST)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mirror', action='store_true',
                        help='Download the same checksum-pinned model via hf-mirror.com')
    try:
        install(parser.parse_args().mirror)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as err:
        parser.exit(1, f'ASR setup failed. {err}\n')
