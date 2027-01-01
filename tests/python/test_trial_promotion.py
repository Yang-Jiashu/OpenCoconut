"""Only the saved, verified edit may reuse an isolated voice trial."""
import base64
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import compiler, jobs, voice_check


OLD = b'Alpha.\r\n\r\n'  # Finish the paragraph inside the input file for SyncTeX.
NEW = b'Bravo.\r\n\r\n'


@unittest.skipUnless(compiler._ENGINE.is_file(), 'Local Tectonic required')
class TrialPromotionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.main = self.root / 'paper.tex'
        self.main.write_bytes(br'\documentclass{article}\begin{document}\input{parts/body}\end{document}')
        self.part = self.root / 'parts' / 'body.tex'
        self.part.parent.mkdir()
        self.part.write_bytes(OLD)
        self.request = dict(client='editor', trial='review-1', file='parts/body.tex',
                            old='Alpha.\n\n', text='Bravo.\n\n')
        for name in ('_cache', '_checked'):
            cache = compiler.BuildCache(max_projects=1 if name == '_checked' else 4)
            change = patch.object(compiler, name, cache)
            change.start()
            self.addCleanup(change.stop)
            self.addCleanup(cache.clear)
        clock = patch.object(compiler.time, 'time', return_value=500)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def build(self, client='editor', **options):
        with jobs.register(self.main, client) as job:
            result = compiler.build(self.main, job=job, **options)
        if result.path:
            self.addCleanup(result.path.unlink, missing_ok=True)
        return result

    def prepare(self):
        original = self.build(client=None)
        self.assertEqual(voice_check.check(self.main, self.request), {'ok': True})
        self.assertIsNotNone(compiler._checked.lookup(self.main))
        return original

    @unittest.skipUnless(os.name == 'posix' and Path('/dev/fd').is_dir(), 'Needs POSIX pipes')
    def test_isolated_chapter_reads_current_bytes_for_trial_and_manual_edit(self):
        self.main.write_bytes(
            b'\\documentclass{article}\n\\begin{document}\n\\input{parts/body}\n\\end{document}\n'
            + b'% padding\n' * 1700)
        self.addCleanup(compiler.preamble.clear)
        with patch.object(compiler.hardware, 'profile', return_value=dict(
                standby=True, parallel=False, proof=True, prefixBytes=256*1024)):
            full = self.build(client=None)
            def prepare_focus(token):
                with jobs.register(self.main) as job:
                    return compiler.prepare_edit(self.main, 'parts/body.tex', token, job)
            self.assertFalse(prepare_focus('stale'))
            self.assertTrue(prepare_focus(full.sync))
            worker = compiler.preamble._idle
            self.assertTrue(worker.isolated)
            self.assertFalse((worker.cwd/'parts/body.tex').is_symlink())
            self.assertTrue(prepare_focus(full.sync))
            self.assertIs(compiler.preamble._idle, worker)
            with patch.object(jobs.Job, 'run', side_effect=AssertionError('unexpected cold pass')):
                self.assertTrue(voice_check.check(self.main, self.request)['ok'])
                self.assertEqual(self.part.read_bytes(), OLD)
                self.assertEqual(compiler._cache.lookup(self.main).etag, full.etag)
                self.part.write_bytes(NEW)
                saved = self.build()
                self.assertEqual(saved.replay, 'trial')
                self.assertNotEqual(saved.etag, full.etag)
                self.assertIn('parts/body.tex', compiler.sync_map(self.main, saved.sync))
                self.assertTrue(prepare_focus(saved.sync))
                self.part.write_bytes(b'Charlie.\n\n')
                edited = self.build()
                self.assertNotEqual(edited.etag, saved.etag)
                self.assertFalse(edited.reused)
                self.assertIn('parts/body.tex', compiler.sync_map(self.main, edited.sync))
            self.assertFalse(prepare_focus(full.sync))
            self.assertTrue(prepare_focus(edited.sync))
            broken = dict(self.request, old='Charlie.\n\n', text='\\UndefinedTrialCommand\n\n')
            self.assertFalse(voice_check.check(self.main, broken)['ok'])
            self.assertEqual(self.part.read_bytes(), b'Charlie.\n\n')
            self.assertEqual(compiler._cache.lookup(self.main).etag, edited.etag)

    def test_proof_and_saved_crlf_edit_reuse_real_pdf_and_index(self):
        initial = self.prepare()
        self.assertEqual(self.part.read_bytes(), OLD)
        self.assertIn('parts/body.tex', compiler.sync_map(self.main, initial.sync))
        self.assertEqual(compiler._cache.lookup(self.main).etag, initial.etag)
        self.assertFalse(compiler._cache.variants(self.main))
        with patch.object(jobs.Job, 'run', side_effect=AssertionError('unexpected engine pass')):
            self.assertIsNone(self.build(displayed=initial.etag).path)
            self.part.write_bytes(NEW)
            with jobs.register(self.main, 'editor.proof') as job:
                self.assertIsNone(compiler.proof(self.main, 1, job=job))
            edited = self.build(displayed=initial.etag)
            self.assertTrue(edited.reused)
            self.assertEqual(edited.replay, 'trial')
            self.assertNotEqual(edited.etag, initial.etag)
            self.assertTrue(compiler._complete(edited.path))
            self.assertFalse(compiler.sync_map(self.main, initial.sync))
            self.assertIn('parts/body.tex', compiler.sync_map(self.main, edited.sync))
            self.assertIsNone(compiler._checked.lookup(self.main))
            self.assertIsNone(self.build(displayed=edited.etag).path)

    def test_logo_pdf_is_private_until_save_and_undo_recovers_the_original(self):
        self.main.write_bytes(br'\documentclass{local}\begin{document}\badge Report\end{document}')
        style = self.root / 'local.cls'
        style.write_bytes(br'\LoadClass{article}\RequirePackage{graphicx}'
                          br'\newcommand{\badge}{\includegraphics[width=1cm]{badge-logo.png}}')
        (self.root / 'badge-logo.png').write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
        original = self.build(client=None)
        index = voice_check.logo_candidates(self.main)
        hit, = index['candidates']
        old = style.read_text(encoding='utf8')
        new = old.replace(hit['original'], hit['replacement'])
        trial = voice_check.check(self.main, dict(self.request, file=hit['path'], old=old,
                                  text=new, stamp=index['stamp']), logo=True)
        self.assertEqual(style.read_bytes(), old.encode())
        self.assertNotEqual(original.path.read_bytes(), trial)
        self.assertEqual(compiler._cache.lookup(self.main).etag, original.etag)
        with patch.object(compiler, '_compile', side_effect=AssertionError('unexpected typesetting')):
            style.write_bytes(new.encode())
            saved = self.build()
            self.assertEqual(saved.replay, 'trial')
            self.assertEqual(saved.path.read_bytes(), trial)
            self.assertTrue(compiler.sync_map(self.main, saved.sync))
            style.write_bytes(old.encode())
            restored = self.build()
            self.assertEqual(restored.replay, 'revision')
            self.assertEqual(restored.path.read_bytes(), original.path.read_bytes())
            self.assertEqual(restored.sync, original.sync)

    def test_undo_across_minute_only_gets_a_marked_proof_until_fresh_build(self):
        original = self.build(client=None)
        self.clock.return_value += 60
        self.assertTrue(voice_check.check(self.main, self.request)['ok'])
        self.part.write_bytes(NEW)
        saved = self.build()
        self.assertEqual(saved.replay, 'trial')
        self.part.write_bytes(OLD)
        with patch.object(compiler.hardware, 'profile', return_value={'proof': True}), \
                patch.object(jobs.Job, 'run', side_effect=AssertionError('unexpected proof pass')), \
                jobs.register(self.main, 'editor.proof') as job:
            proof = compiler.proof(self.main, 1, job=job)
        self.addCleanup(proof.path.unlink, missing_ok=True)
        self.assertEqual(proof.replay, 'earlier')
        self.assertIsNone(proof.etag)
        self.assertIsNone(proof.sync)
        self.assertEqual(proof.path.read_bytes(), original.path.read_bytes())
        self.assertEqual(compiler._cache.lookup(self.main).etag, saved.etag)
        self.assertFalse(self.build().reused)

    def test_wrong_client_modified_candidate_changed_project_and_expiry_rebuild(self):
        original = self.prepare()

        def expect_rebuild(**options):
            with patch.object(compiler, '_compile', side_effect=ValueError('needs full build')):
                with self.assertRaisesRegex(ValueError, 'needs full build'):
                    self.build(**options)
            self.assertEqual(compiler._cache.lookup(self.main).etag, original.etag)

        self.part.write_bytes(NEW)
        expect_rebuild(client='another-tab')
        expect_rebuild(client=None)
        expect_rebuild(force=True)
        expect_rebuild(strict=True)
        self.part.write_bytes(self.request['text'].encode())
        expect_rebuild()
        self.part.write_bytes(NEW.replace(b'Bravo', b'Other'))
        expect_rebuild()
        self.part.write_bytes(NEW)
        extra = self.root / 'new.tex'
        extra.write_bytes(b'new')
        expect_rebuild()
        extra.unlink()
        self.assertIsNotNone(compiler._checked.lookup(self.main))
        self.clock.return_value += 60
        expect_rebuild()
        self.assertIsNone(compiler._checked.lookup(self.main))

    def test_sibling_modified_after_review_forces_new_build(self):
        original = self.prepare()
        self.part.write_bytes(NEW)
        self.main.write_bytes(self.main.read_bytes().replace(br'\input', br'Updated: \input'))
        actual = self.build(client='editor')
        self.assertFalse(actual.reused)
        self.assertNotEqual(actual.etag, original.etag)
        self.assertTrue(compiler.sync_map(self.main, actual.sync))

    def test_hidden_inputs_prevent_reuse_even_if_the_trial_succeeds(self):
        (self.root / '.private.tex').write_bytes(b'Not copied')
        original = self.build(client=None)
        self.assertEqual(voice_check.check(self.main, self.request), {'ok': True})
        self.assertIsNone(compiler._checked.lookup(self.main))
        self.assertEqual(compiler._cache.lookup(self.main).etag, original.etag)

    def test_change_during_promotion_keeps_active_pdf_untouched(self):
        original = self.prepare()
        self.part.write_bytes(NEW)
        stamp = compiler._stamp(self.root)
        with patch.object(compiler, '_stamp', side_effect=[stamp, {}]):
            with self.assertRaisesRegex(ValueError, '发生变化'):
                self.build()
        self.assertEqual(compiler._cache.lookup(self.main).etag, original.etag)
        self.assertFalse(compiler._cache.variants(self.main))
