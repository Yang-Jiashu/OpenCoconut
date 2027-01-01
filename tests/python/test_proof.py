"""Prefix previews must never replace a project's last complete build."""
import re
import subprocess
import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import compiler
from backend import jobs
from backend import server

PAPER = br"""\documentclass{article}
\begin{document}
See page~\pageref{end}.\newpage
Second\newpage
Third\newpage
Fourth\label{end}
\end{document}
"""


def pages(pdf):
    # Tectonic can put the page dictionaries in a Flate-compressed object stream.
    data = pdf.read_bytes()
    for stream in re.findall(rb'\bstream\r?\n(.*?)endstream', data, re.S):
        try:
            data += zlib.decompress(stream)
        except zlib.error:
            pass
    return len(re.findall(rb'/Type\s*/Page\b', data))


class ProofTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name).resolve() / 'main.tex'
        self.main.write_bytes(PAPER)
        self.request = dict(op='proof', id='test', page=2, client='editor-proof')
        self.cache = compiler.BuildCache()
        self.addCleanup(self.cache.clear)
        for change in (patch.dict(server.projects, test=self.main), patch.object(compiler, '_cache', self.cache),
                       patch.object(compiler.hardware, 'profile', return_value=dict(proof=True, standby=False))):
            change.start()
            self.addCleanup(change.stop)

    def seed(self, **changes):
        info = compiler._LastBuild(False, {}, 0, (), False)._replace(**changes)
        self.cache.store(self.main, None, {Path('main.aux'): b''}, info)

    def test_light_title_is_only_a_proof_and_falls_back_when_feature_needed(self):
        self.main.write_bytes(br"""\documentclass{local}
\usepackage{nicematrix}
\begin{document}
\maketitle
\end{document}
""")
        style = self.main.parent / 'local.cls'
        style.write_bytes(b'\\RequirePackage[most]{tcolorbox}\n')
        original = self.main.read_bytes(), style.read_bytes()
        attempts = []
        def execute(args, *, cwd, **kwargs):
            attempts.append(((cwd/self.main.name).read_bytes(), (cwd/style.name).read_bytes()))
            if len(attempts) == 1:
                return subprocess.CompletedProcess(args, 1)
            (Path(args[args.index('-o') + 1]) / 'main.pdf').write_bytes(b'%PDF-1.5\n%%EOF')
            return subprocess.CompletedProcess(args, 0)
        with jobs.register(self.main) as job, patch.object(job, 'run', execute):
            proof = compiler.proof(self.main, 1, job=job, opening=True)
        self.addCleanup(proof.path.unlink, missing_ok=True)
        self.assertEqual(2, len(attempts))
        self.assertNotIn(b'nicematrix', attempts[0][0])
        self.assertIn(b'[skins]', attempts[0][1])
        self.assertIn(b'nicematrix', attempts[1][0])
        self.assertEqual(original[1], attempts[1][1])
        self.assertEqual(original, (self.main.read_bytes(), style.read_bytes()))
        self.assertIsNone(self.cache.lookup(self.main))
        self.assertFalse(proof.replay)

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic or run the launcher first')
    def test_two_pages_survive_later_error_without_publishing(self):
        full = compiler.build(self.main)
        self.addCleanup(full.path.unlink, missing_ok=True)
        self.assertEqual(pages(full.path), 4)
        previous = self.cache.lookup(self.main)
        seed = previous.seed.copy()
        self.assertIn(b'newlabel{end}', seed[Path('main.aux')])
        broken = PAPER.replace(b'Second', b'Edited').replace(b'Third', br'\UndefinedAfterPreview')
        self.main.write_bytes(broken)

        preview = server.action(self.request)
        self.assertIsNotNone(preview)
        self.addCleanup(preview.path.unlink, missing_ok=True)
        self.assertIsNone(preview.etag)
        self.assertEqual(pages(preview.path), 2)
        with self.assertRaisesRegex(ValueError, 'Undefined control sequence'):
            compiler.build(self.main)
        self.assertIs(self.cache.lookup(self.main), previous)
        self.assertEqual(previous.seed, seed)
        copy = previous.export()
        self.addCleanup(copy.unlink, missing_ok=True)
        self.assertEqual(copy.read_bytes(), full.path.read_bytes())
        self.assertEqual(list(self.main.parent.iterdir()), [self.main])
        self.assertEqual(self.main.read_bytes(), broken)

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic or run the launcher first')
    def test_first_open_can_render_one_page_without_seeding_cache(self):
        # Warm the engine packages, as CI may be running offline for this proof.
        first = compiler.build(self.main)
        self.addCleanup(first.path.unlink, missing_ok=True)
        self.cache.clear()
        self.assertIsNone(server.action(dict(self.request, opening=True)))
        preview = server.action(dict(self.request, page=1, opening=True))
        self.assertIsNotNone(preview)
        self.addCleanup(preview.path.unlink, missing_ok=True)
        self.assertEqual(pages(preview.path), 1)
        self.assertIsNone(self.cache.lookup(self.main))
        self.assertEqual(self.main.read_bytes(), PAPER)

    def test_invalid_parameters(self):
        for page in (None, False, True, 0, -1, 13, 2.0, '2', []):
            with self.subTest(page=page), self.assertRaises(ValueError):
                server.action(dict(self.request, page=page))
        with self.assertRaises(ValueError):
            server.action(dict(self.request, client='invalid client'))

    def test_skip_cold_strict_unchanged_or_unsupported(self):
        with patch.object(jobs.Job, 'run') as run:
            self.assertIsNone(server.action(self.request))
            self.seed()
            self.assertIsNone(server.action(dict(self.request, strict=True)))
            self.assertIsNone(server.action(dict(self.request, force=True)))
            self.seed(strict=True)
            self.assertIsNone(server.action(self.request))
            self.seed(stamp=compiler._stamp(self.main.parent))
            self.assertIsNone(server.action(self.request))
            self.main.write_bytes(PAPER + br'% \begin{document}')
            self.assertIsNone(server.action(self.request))
            run.assert_not_called()

    def test_timeout_discards_shadow_and_releases_slot(self):
        self.seed()
        with patch.object(jobs.Job, 'run', side_effect=subprocess.TimeoutExpired('tectonic', 3)) as run:
            for page in (1, 12):
                self.assertIsNone(server.action(dict(self.request, page=page)))
                args, kwargs = run.call_args
                self.assertIn('--only-cached', args[0])
                self.assertIn('--untrusted', args[0])
                self.assertNotIn('--synctex', args[0])
                self.assertLessEqual(kwargs['timeout'], 3)
                self.assertFalse(kwargs['cwd'].exists())
            self.assertEqual(run.call_count, 2)

    def test_busy_slot_skips_new_proof_and_only_supersedes_older_proof(self):
        self.seed()
        with jobs.register(self.main, 'editor') as build, jobs.register(self.main, 'editor-proof') as old:
            with ThreadPoolExecutor(1) as pool, compiler._PROOF_LOCK, patch.object(jobs.Job, 'run') as run:
                self.assertIsNone(pool.submit(server.action, self.request).result(timeout=3))
                run.assert_not_called()
            with self.assertRaises(jobs.Cancelled):
                old.check()
            build.check()
            with self.assertRaises(jobs.Cancelled):
                compiler.proof(self.main, 2, job=old)

    def test_external_edit_during_proof_discards_partial_result(self):
        self.seed()

        def edit(args, **kwargs):
            output = Path(args[args.index('-o') + 1]) / 'main.pdf'
            output.write_bytes(b'%PDF-1.5\n%%EOF')
            self.main.write_bytes(PAPER + b'% edit')
            return subprocess.CompletedProcess(args, 0)

        with patch.object(jobs.Job, 'run', side_effect=edit) as run, patch.object(compiler, '_export') as export:
            self.assertIsNone(server.action(self.request))
            run.assert_called_once()
            export.assert_not_called()

    def test_save_during_export_discards_cancelled_proof(self):
        output = self.main.parent / 'preview.pdf'

        def export(main, page, *, job, opening):
            output.write_bytes(b'old')
            server.action(dict(op='save', id='test', file=main.name, old=PAPER.decode(), text='edited'))
            return compiler.Build(output, None)

        with patch.object(compiler, 'proof', export), self.assertRaises(jobs.Cancelled):
            server.action(self.request)
        self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
