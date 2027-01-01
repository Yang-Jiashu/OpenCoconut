"""Package the tracked application, importable examples and VS Code extension."""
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


def package(dest, vsce, tag=None, *, marketplace=False):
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
    if marketplace:
        # VS Code handles installation and updates for Marketplace users.
        features = manifest['contributes']
        features['commands'] = [c for c in features['commands'] if c['command'] != 'opencoconut.update']
        del features['configuration']['properties']['opencoconut.checkUpdates']
        build_vsix(vsix, vsce, manifest, marketplace=True)
        return
    files = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    build_zip(archive, ROOT, files, name + '/')
    reviewer = dest / 'Reviewer.zip'
    build_zip(reviewer, ROOT / 'tools/demo/reviewer', ('main.tex', 'latency.sty', 'samples.tex'))
    plan = dest / 'VoicePlan.zip'
    build_zip(plan, ROOT / 'tools/demo/plan', ('main.tex', 'equations.tex'))
    build_vsix(vsix, vsce, manifest)
    hashes = [hashlib.sha256(f.read_bytes()).hexdigest()+'  '+f.name for f in (archive, vsix, reviewer, plan)]
    (dest/'SHA256SUMS').write_text('\n'.join(hashes)+'\n', encoding='ascii')


def build_zip(archive, source, files, prefix=''):
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            if not rel:
                continue
            path = source / rel
            if path.is_symlink() or not path.is_file():
                raise ValueError('Unexpected release entry: ' + rel)
            entry = zipfile.ZipInfo(prefix + rel)
            entry.create_system = 3
            mode = 0o755 if rel.endswith(('.command','.sh')) else 0o644
            entry.external_attr = (stat.S_IFREG | mode) << 16
            z.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)


def build_vsix(vsix, vsce, manifest, *, marketplace=False):
    with tempfile.TemporaryDirectory() as work:
        staging = Path(work)
        (staging/'package.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
        for file in ('README.md', 'icon.png', 'common.js', 'extension.js', 'preview.js', 'worker.py'):
            shutil.copyfile(ROOT/'vscode'/file, staging/file)
        if not marketplace:
            shutil.copyfile(ROOT/'vscode/update.js', staging/'update.js')
        shutil.copyfile(ROOT/'LICENSE', staging/'LICENSE.txt')
        target = staging / 'runtime/backend'
        target.mkdir(parents=True)
        for module in MODULES:
            file = module+'.py'
            shutil.copyfile(ROOT/'backend'/file, target/file)
        images = 'https://raw.githubusercontent.com/Yang-Jiashu/OpenCoconut/main/vscode/'
        subprocess.run([vsce, 'package', '--no-dependencies', '--baseImagesUrl', images,
                        '--out', str(vsix)], cwd=staging, check=True)


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--out', type=Path)
    args.add_argument('--marketplace', action='store_true', help='Build only a Marketplace VSIX with VS Code managed updates')
    args.add_argument('--vsce',default='vsce')
    args.add_argument('--tag')
    options = args.parse_args()
    default = ROOT/'dist/marketplace' if options.marketplace else ROOT/'dist'
    package(options.out or default, options.vsce, options.tag, marketplace=options.marketplace)
