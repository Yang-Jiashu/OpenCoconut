"""Private stdio worker. No localhost server, browser or project catalogue."""
import os
import json
import shutil
import sys
import tempfile
from pathlib import Path


def main():
    if sys.version_info < (3, 9):
        raise SystemExit('Python 3.9+ is required.')
    here = Path(__file__).resolve().parent
    runtime = here / 'runtime'
    sys.path.insert(0, str(runtime if runtime.is_dir() else here.parent))
    from backend import paths
    paths.VENDOR = Path(sys.argv[1]).resolve() / 'vendor'
    paths.VENDOR.parent.mkdir(exist_ok=True, parents=True)
    from backend import bootstrap
    # Also redirect the engine's inherited stdout during --version.
    channel = os.dup(1)
    try:
        os.dup2(2, 1)
        bootstrap.ensure()
    finally:
        os.dup2(channel, 1)
        os.close(channel)
    from backend import compiler, jobs, preamble
    with tempfile.TemporaryDirectory() as work:
        result = Path(work) / 'preview.pdf'
        for line in sys.stdin:
            try:
                request = json.loads(line)
                source = Path(request['main']).resolve(strict=True)
                root = Path(request['root']).resolve(strict=True)
                if (not source.is_relative_to(root) or not source.is_file()
                        or source.suffix.lower() != '.tex' or source.parent == Path(source.anchor)):
                    raise ValueError('Choose a .tex file inside the trusted folder.')
                with jobs.register(source, 'vscode') as job:
                    build = compiler.build(source, job=job, force=request.get('force') is True,
                                           edit_line=request.get('line'))
                try:
                    shutil.copyfile(build.path, result)
                finally:
                    build.path.unlink(missing_ok=True)
                reply = dict(pdf=str(result), cached=build.reused)
            except Exception as error:
                reply = dict(error=str(error)[-12000:])
            print(json.dumps(reply), flush=True)
    preamble.clear()
    compiler._cache.clear()


if __name__ == '__main__':
    main()
