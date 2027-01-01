"""Measure fresh complete PDFs on an isolated archive copy.

Timings exclude the separate setup/idle columns, optional capture and offline
verification. native_cut requires both an incremental result and kernel records.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend import compiler, jobs, package, paths, voice_check, workspace


def elapsed(start):
    return round((time.perf_counter() - start) * 1000)


def run(main, edits, pause, capture=None):
    client = 'benchmark'

    def build(label, line=None):
        start = time.perf_counter()
        with jobs.register(main, client) as job:
            result = compiler.build(main, job=job, edit_line=line)
        try:
            ms = elapsed(start)
            if result.reused or not result.path or not compiler._complete(result.path):
                raise ValueError('Expected a fresh full PDF. Pick a new edit in an active source.')
            if capture:
                shutil.copyfile(result.path, capture / f'{label}.pdf')
            active = compiler._cache.lookup(main)
            index = active and active.metadata.sync
            return result.sync, ms, result.incremental, bool(result.incremental and index and index.boundaries)
        finally:
            if result.path:
                result.path.unlink(missing_ok=True)

    def focus(filename, token):
        start = time.perf_counter()
        with jobs.register(main) as job:
            ready = compiler.prepare_edit(main, filename, token, job)
        prep_ms = elapsed(start)
        time.sleep(pause)
        return dict(standby=ready, setup_ms=prep_ms, idle_ms=round(pause*1000))

    token, first, _, _ = build('initial')
    print(json.dumps(dict(first_full_ms=first)), flush=True)
    for number, (name, match, candidate, typed) in enumerate(edits, 1):
        path = workspace.location(main, name)
        if path.suffix.lower() != '.tex' or not workspace.editable(path):
            raise ValueError('Select an editable .tex file in the imported project.')
        raw = path.read_bytes()
        original = raw.decode('utf-8').replace('\r\n', '\n').replace('\r', '\n')
        if not match or original.count(match) != 1 or len({match, candidate, typed}) != 3:
            raise ValueError('Use one unique source excerpt and two different replacements.')
        line = original.count('\n', 0, original.index(match))
        trial = focus(name, token)
        request = dict(client=client, trial=str(number), file=name, old=original,
                       text=original.replace(match, candidate, 1))
        start = time.perf_counter()
        checked = voice_check.check(main, request)
        trial['validation_ms'] = elapsed(start)
        trial['incremental_page'] = checked.get('incremental', 0)
        trial['native_cut'] = False
        if not checked.get('ok') or path.read_bytes() != raw:
            raise ValueError('Expected a successful trial with unchanged source.')
        if capture or checked.get('incremental'):
            stored = compiler._checked.lookup(main)
            active = compiler._cache.lookup(main)
            expected = request['text']
            if b'\r\n' in raw:
                expected = expected.replace('\n', '\r\n')
            if (not stored or not stored.etag or stored.metadata.target != str(path)
                    or not active or stored.metadata.base is not active.metadata
                    or stored.metadata.client != client
                    or stored.metadata.digest != hashlib.sha256(expected.encode()).digest()):
                raise ValueError('The trial PDF expired or did not match the requested edit.')
            trial['native_cut'] = bool(checked.get('incremental') and stored.metadata.index.boundaries)
            if capture:
                pdf = stored.export()
                if not pdf:
                    raise ValueError('The isolated trial did not retain its PDF.')
                try:
                    shutil.copyfile(pdf, capture / f'{number:03d}-trial.pdf')
                finally:
                    pdf.unlink(missing_ok=True)
        edit = focus(name, token)
        updated = original.replace(match, typed, 1)
        if b'\r\n' in raw:
            updated = updated.replace('\n', '\r\n')
        path.write_bytes(updated.encode('utf-8'))
        token, edit['full_ms'], edit['incremental_page'], edit['native_cut'] = build(
            f'{number:03d}-manual', line if path == main else None)
        print(json.dumps(dict(edit=number, file=name, trial=trial, manual=edit)), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--edit', action='append', required=True, nargs=4,
                        metavar=('FILE', 'ORIGINAL', 'TRIAL', 'MANUAL'))
    parser.add_argument('--pause', type=float, default=2,
                        help='Idle seconds after focusing a file. Set 0 for immediate edits.')
    parser.add_argument('--capture', type=Path, metavar='NEW_DIR',
                        help='After each timer stops, retain the full PDF for verify_edit_pdfs.py.')
    args = parser.parse_args()
    if not 0 <= args.pause <= 60:
        parser.error('Use a pause from 0 to 60 seconds.')
    if args.capture:
        args.capture.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        with patch.object(paths, 'project_dirs', return_value=(root/'papers', root/'legacy')), \
                patch.object(paths, 'state_dirs', return_value=(root/'state', root/'legacy-state')):
            with args.archive.open('rb') as stream:
                source = package.import_zip(args.archive.name, stream, args.archive.stat().st_size)
            try:
                run(source, args.edit, args.pause, args.capture)
            finally:
                compiler.preamble.clear()


if __name__ == '__main__':
    main()
