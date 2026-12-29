"""Package the tracked application and a self-contained VS Code extension."""
import argparse
import hashlib
import json
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = ('__init__', 'paths', 'bootstrap', 'compiler', 'build_cache', 'build_graph', 'hardware',
           'jobs', 'pdf_speed', 'png_accelerate', 'preamble', 'raster', 'stage_plan',
           'synctex', 'tex_compat', 'workspace')


def package(dest, vsce, tag=None):
    version = (ROOT / 'VERSION').read_text('ascii').strip()
    if tag and tag != 'v'+version:
        raise ValueError('Tag must match VERSION')
    manifest = json.loads((ROOT / 'vscode/package.json').read_text('utf8'))
    if manifest['version'] != version:
        raise ValueError('VS Code version must match VERSION')
    dest = dest.resolve()
    dest.mkdir(parents=True, exist_ok=True)
    name = 'OpenCoconut-' + version
    archive = dest / (name + '.zip')
    vsix = dest / ('opencoconut-' + version + '.vsix')
    files = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            if not rel:
                continue
            path = ROOT / rel
            if path.is_symlink() or not path.is_file():
                raise ValueError('Unexpected release entry: ' + rel)
            entry = zipfile.ZipInfo(name+'/'+rel)
            entry.create_system = 3
            mode = 0o755 if rel.endswith(('.command','.sh')) else 0o644
            entry.external_attr = (stat.S_IFREG | mode) << 16
            z.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    with tempfile.TemporaryDirectory() as work:
        staging = Path(work)
        for file in ('package.json','README.md','common.js','extension.js','preview.js','update.js','worker.py'):
            shutil.copyfile(ROOT/'vscode'/file, staging/file)
        shutil.copyfile(ROOT/'LICENSE', staging/'LICENSE')
        target = staging / 'runtime/backend'
        target.mkdir(parents=True)
        for module in MODULES:
            file = module+'.py'
            shutil.copyfile(ROOT/'backend'/file, target/file)
        subprocess.run([vsce, 'package', '--no-dependencies', '--out', str(vsix)], cwd=staging, check=True)
    hashes = [hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name for f in (archive,vsix)]
    (dest/'SHA256SUMS').write_text('\n'.join(hashes)+'\n',encoding='ascii')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--out',type=Path,default=ROOT/'dist')
    args.add_argument('--vsce',default='vsce')
    args.add_argument('--tag')
    options = args.parse_args()
    package(options.out,options.vsce,options.tag)
