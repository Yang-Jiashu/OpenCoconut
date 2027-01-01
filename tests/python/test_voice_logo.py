"""Visual edits may only hide a verified, local, literal logo command."""
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import compiler, jobs, server, voice_check, voice_logo


MARK = r'\includegraphics[width=1.5cm]{assets/meta-logo.pdf}'
CLASS = ('% 😀\r\n' + r'\LoadClass{article}' + '\r\n'
         + r'\newcommand{\header}{\node[anchor=north west] {' + MARK + '};}\r\n')


class LogoTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = root = Path(temp.name).resolve()
        self.main = root / 'paper.tex'
        self.main.write_bytes(br'\documentclass[x]{sample}\begin{document}Test\end{document}')
        self.cls = root / 'sample.cls'
        self.cls.write_bytes(CLASS.encode())
        self.asset = root / 'assets' / 'meta-logo.pdf'
        self.asset.parent.mkdir()
        self.asset.write_bytes(b'logo')
        registration = patch.dict(server.projects, example=self.main)
        registration.start()
        self.addCleanup(registration.stop)

    def find(self):
        return server.action(dict(op='voiceLogoCandidates', id='example'))

    def trial(self):
        index = self.find()
        hit, = index['candidates']
        old = (self.root / hit['path']).read_text(encoding='utf8')
        return dict(op='voiceLogoTrial', id='example', file=hit['path'], stamp=index['stamp'],
                    client='editor', trial='logo-test', old=old,
                    text=old.replace(hit['original'], hit['replacement']))

    def test_nested_class_lf_utf16_and_ignored_examples(self):
        (self.root / 'unused.tex').write_text(MARK)
        for example in ('% '+MARK, r'\verb|'+MARK+'|', r'\begin{lstlisting}'+MARK+r'\end{lstlisting}',
                        r'\phantom{{'+MARK+'}}', r'\iffalse '+MARK+r'\fi', r'\endinput '+MARK):
            self.cls.write_bytes((CLASS + example).encode())
            result = self.find()
            self.assertFalse(result['partial'])
            hit, = result['candidates']
            self.assertEqual(hit['line'], 3)
            self.assertEqual(hit['asset'], 'assets/meta-logo.pdf')
            self.assertEqual(hit['path'], 'sample.cls')
            self.assertEqual(hit['original'], MARK)
            self.assertEqual(hit['replacement'], r'\phantom{' + MARK + '}')
            raw = self.cls.read_text(encoding='utf8').encode('utf-16-le')
            self.assertEqual(raw[2*hit['start']:2*hit['end']].decode('utf-16-le'), MARK)

    def test_follow_packages_and_includes_but_no_ambiguous_or_unsafe_asset(self):
        self.cls.write_bytes(br'\RequirePackage[mode]{other,local}')
        (self.root / 'local.sty').write_bytes(br'\input{title}')
        child = self.root / 'title.tex'
        for name in ('../logo.pdf', '/logo.pdf', '.private/logo.pdf', r'\logoPath', 'assets/plot.pdf'):
            child.write_text(r'\includegraphics{' + name + '}')
            self.assertEqual(self.find()['candidates'], [])
        child.write_text(r'\includegraphics*{assets/meta-logo}')
        self.assertEqual(self.find()['candidates'][0]['path'], 'title.tex')
        (self.root / 'assets' / 'meta-logo.png').touch()
        result = self.find()
        self.assertEqual(result['candidates'], [])
        self.assertTrue(result['partial'])

    def test_seen_once_and_capped(self):
        self.cls.write_text(r'\RequirePackage{local,local}')
        (self.root / 'local.sty').write_text(r'\RequirePackage{local}' + MARK)
        self.assertEqual(len(self.find()['candidates']), 1)
        self.assertEqual(self.find()['candidates'][0]['path'], 'local.sty')
        with patch.object(voice_logo, '_MAX_FILES', 1):
            self.assertTrue(self.find()['partial'])
        (self.root / 'local.sty').write_text(MARK * 100)
        result = self.find()
        self.assertEqual(len(result['candidates']), voice_logo._MAX_HITS)
        self.assertTrue(result['partial'])

    def test_no_arbitrary_patch_or_stale_trial(self):
        trial = self.trial()
        with patch.object(jobs.Job, 'run') as run:
            for updates in (dict(file='../sample.cls'), dict(stamp=None), dict(trial=''),
                            dict(text=trial['text']+'unrelated'), dict(old='stale'),
                            dict(op='voiceCheck')):
                with self.assertRaises(ValueError):
                    server.action(dict(trial, **updates))
            self.asset.write_bytes(b'changed asset')
            self.assertNotEqual(self.find()['stamp'], trial['stamp'])
            with self.assertRaisesRegex(ValueError, '变化'):
                server.action(trial)
            run.assert_not_called()

    def test_reject_changes_during_scan_and_trial(self):
        trial = self.trial()
        with patch.object(voice_check, '_trial', side_effect=lambda *a, **kw: self.asset.unlink()):
            with self.assertRaisesRegex(ValueError, '变化'):
                server.action(trial)
        with patch.object(voice_logo, 'find', side_effect=lambda *a: self.cls.unlink()):
            with self.assertRaisesRegex(ValueError, '变化'):
                self.find()

    def test_seed_is_scoped_to_the_same_project_inputs_and_profile(self):
        seed = {Path('paper.aux'): b'auxiliary'}
        metadata = compiler._LastBuild(True, compiler._stamp(self.root), 0, ('fonts',), False)
        with patch.object(compiler, '_cache', compiler.BuildCache()) as cache:
            cache.store(self.main, None, seed, metadata)
            self.assertEqual(compiler.trial_seed(self.main, ('fonts',)), seed)
            self.assertEqual(compiler.trial_seed(self.main, ()), {})
            self.asset.write_bytes(b'new logo')
            self.assertEqual(compiler.trial_seed(self.main, ('fonts',)), {})

    def sample(self):
        self.main.write_bytes(br'\documentclass{article}\usepackage{local}'
                              br'\begin{document}\badge Test\end{document}')
        (self.root/'local.sty').write_bytes(br'\RequirePackage{graphicx}'
            br'\newcommand{\badge}{\includegraphics[width=1cm]{badge-logo.png}}')
        (self.root/'badge-logo.png').write_bytes(base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='))
        return self.trial()

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Local Tectonic required')
    def test_native_retry_or_forced_pdf_keeps_its_drawing_profile(self):
        trial = self.sample()

        def invalid_overlay(main, stamp, overlay, job):
            overlay[Path(main.name)] = br'\invalidcommand'

        for force in (True, False):
            with self.subTest(force=force), patch.object(compiler, '_cache', compiler.BuildCache()), \
                    patch.object(compiler.pdf_speed, 'prepare', side_effect=invalid_overlay) as images:
                build = compiler.build(self.main, force=force)
                self.addCleanup(build.path.unlink, missing_ok=True)
                self.assertEqual(images.call_count, int(not force))
                _, profile = compiler.trial_inputs(self.main, build.notes)
                self.assertFalse(profile.images or profile.tables)
                images.reset_mock()
                with patch.object(compiler, '_render_tables') as render:
                    self.assertTrue(server.action(trial).startswith(b'%PDF-'))
                    images.assert_not_called()
                    render.assert_not_called()

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Local Tectonic required')
    def test_offline_trial_pdf_no_publication_or_source_mutation(self):
        trial = self.sample()
        with patch.object(compiler, '_export') as publish, \
                patch.object(compiler, '_render_tables', wraps=compiler._render_tables) as render:
            pdf = server.action(trial)
            self.assertTrue(pdf.startswith(b'%PDF-') and pdf.rstrip().endswith(b'%%EOF'))
            render.assert_called_once()
            self.assertNotEqual(render.call_args.args[0].parent, self.main.parent)
            publish.assert_not_called()
        self.assertEqual(self.find()['stamp'], trial['stamp'])
        self.assertFalse((self.root / 'paper.pdf').exists())
        self.assertFalse((self.root / '.opencoconut').exists())
