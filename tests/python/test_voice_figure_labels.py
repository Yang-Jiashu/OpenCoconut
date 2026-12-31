"""The voice reader only sees figure records of the current full build."""
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from backend import compiler, server, synctex, voice_figure_labels


_SIMPLE = (br'\@writefile{lof}{\contentsline {figure}{\numberline {7}{\ignorespaces Example}}{ii}{}}' + b'\n'
           br'\newlabel{fig:first}{{7}{ii}}' + b'\n')
_FIRST = dict(number='7', page='ii', caption='Example', label='fig:first')


class FigureAuxTests(unittest.TestCase):
    def parse(self, data, **other):
        seed = {Path('paper.aux'): data, **{Path(name): text for name, text in other.items()}}
        return voice_figure_labels.read(seed, 'paper.aux')

    def test_only_reachable_records_in_printed_order_without_file_access(self):
        root = (br'\@input{parts/one.aux}' + b'\n' + _SIMPLE +
                br'\@writefile{lot}{\contentsline {table}{\numberline {7}Data}{ii}{table.7}}' + b'\n'
                br'\newlabel{tab:private}{{7}{ii}{Data}{table.7}{}}')
        child = r'''\@writefile{lof}{\contentsline {figure}{\numberline {A.1}{\ignorespaces A \textbf {标题} \{foo\}\relax }}{i}{figure.caption.5}\protected@file@percent }
\providecommand*\caption@xref[2]{\@setref\relax\@undefined{#1}}
\newlabel{fig:child}{{A.1}{i}{A}{figure.caption.5}{}}
\newlabel{fig:child@cref}{{[figure][1][]1}{[1][1][]1}}
'''.encode()
        with patch.object(Path, 'open', side_effect=AssertionError('filesystem read')):
            actual = self.parse(root, **{'parts/one.aux': child, 'private.aux': _SIMPLE})
        self.assertEqual(actual, {'figures': [
            dict(number='A.1', page='i', caption=r'A \textbf {标题} \{foo\}', label='fig:child'),
            _FIRST]})

    def test_untyped_labels_need_an_adjacent_match_typed_labels_can_stand_alone(self):
        raw = (_SIMPLE.splitlines(True)[0] +
               br'\@writefile{toc}{\contentsline {section}{\numberline {7}Title}{ii}{}}' + b'\n'
               br'\newlabel{sec:private}{{7}{ii}}' + b'\n'
               br'\newlabel{fig:misleading}{{7}{ii}{Data}{table.7}{}}' + b'\n'
               br'\newlabel{plot}{{8}{iii}{A second figure}{figure.8}{}}')
        self.assertEqual(self.parse(raw), {'figures': [
            dict(_FIRST, label=''), dict(number='8', page='iii', caption='A second figure', label='plot')]})
        self.assertEqual(self.parse(_SIMPLE + _SIMPLE), {'figures': [_FIRST, _FIRST]})

    def test_typed_label_and_delayed_figure_record_are_a_single_result(self):
        row = _SIMPLE.splitlines(True)[0].replace(b'{ii}{}', b'{ii}{figure.7}')
        label = br'\newlabel{fig:first}{{7}{ii}{Different}{figure.7}{}}' + b'\n'
        for sample in (label + row, row + label, _SIMPLE.splitlines(True)[0] + label):
            self.assertEqual(self.parse(sample), {'figures': [_FIRST]})
        conflict = row + label.replace(b'figure.7', b'figure.caption.8')
        self.assertEqual(self.parse(conflict), {'figures': [dict(_FIRST, label='')]})

    def test_subcaption_labels_sharing_the_float_anchor_do_not_change_ordinal(self):
        sub = (br'\newlabel{fig:left}{{7a}{ii}{Training}{figure.caption.1}{}}' + b'\n'
               br'\newlabel{sub@fig:left}{{a}{ii}{Training}{figure.caption.1}{}}' + b'\n')
        parent = (_SIMPLE.splitlines(True)[0].replace(b'{ii}{}', b'{ii}{figure.caption.1}') +
                  br'\newlabel{fig:first}{{7}{ii}{Example}{figure.caption.1}{}}' + b'\n')
        for raw in (sub + parent, parent + sub):
            self.assertEqual(self.parse(raw), {'figures': [_FIRST]})

    def test_malformed_external_or_incomplete_inputs_do_not_produce_partial_results(self):
        for extra in (br'\@input{paper.aux}', br'\@input{missing.aux}', br'\@input{../other.aux}',
                      br'\@input{/external.aux}', br'\@input{.hidden.aux}', br'\newlabel{open}{{7}',
                      br'\@writefile{lof}{' + b'a' * 16500):
            with self.subTest(extra=extra[:30]):
                self.assertEqual(self.parse(_SIMPLE + extra), {})
        with patch.object(voice_figure_labels, '_LIMIT', 1):
            self.assertEqual(self.parse(_SIMPLE + _SIMPLE), {})


class FigureActionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.main = root / 'paper.tex'
        self.main.write_text('Test')
        (root / 'paper.aux').write_bytes(_SIMPLE.replace(b'Example', b'Untrusted'))
        self.cache = compiler.BuildCache()
        self.addCleanup(self.cache.clear)
        for change in (patch.object(compiler, '_cache', self.cache), patch.dict(server.projects, {'p': self.main})):
            change.start()
            self.addCleanup(change.stop)

    def install(self, seed):
        token = 'a' * 32
        info = compiler._LastBuild(False, compiler._stamp(self.main.parent), 1, (), False,
                                   synctex.Index(token, self.main.parent, b''))
        self.cache.store(self.main, None, seed, info)
        return token

    def query(self, token):
        return server.action(dict(op='voiceFigureLabels', token=token, id='p'))

    def test_lazy_scoped_to_an_active_token_and_file_snapshot(self):
        self.assertEqual(self.query(self.install({})), {})
        with patch.object(voice_figure_labels, 'read', wraps=voice_figure_labels.read) as parse:
            token = self.install({Path('paper.aux'): _SIMPLE})
            for invalid in [None, 1, 'b' * 32, '']:
                self.assertEqual(self.query(invalid), {})
            parse.assert_not_called()
            for _ in range(2):
                self.assertEqual(self.query(token), {'figures': [_FIRST]})
            parse.assert_called_once()
            self.main.write_text('External change')
            self.assertEqual(self.query(token), {'stale': True})

    def test_replaced_build_while_parsing(self):
        token = self.install({Path('paper.aux'): _SIMPLE})
        with patch.object(voice_figure_labels, 'read', side_effect=lambda *_: self.install({})):
            self.assertEqual(self.query(token), {'stale': True})

    def test_figure_labels_do_not_wait_for_background_synctex(self):
        token = self.install({Path('paper.aux'): _SIMPLE})
        started, release = threading.Event(), threading.Event()

        def delayed_map(*_):
            started.set()
            release.wait(5)
            return {}

        with patch.object(synctex, 'mapping', delayed_map), ThreadPoolExecutor(max_workers=2) as pool:
            mapping = pool.submit(compiler.sync_map, self.main, token)
            try:
                self.assertTrue(started.wait(2))
                self.assertEqual(pool.submit(self.query, token).result(timeout=2), {'figures': [_FIRST]})
                self.assertFalse(mapping.done())
            finally:
                release.set()

    @unittest.skipUnless(compiler._ENGINE.is_file(), 'Install Tectonic or run the launcher first')
    def test_real_latex_numbering_and_printed_page(self):
        self.main.write_text(r'''\documentclass{article}
\begin{document}
\pagenumbering{roman}
Cover
\setcounter{figure}{6}
\include{child}
\end{document}''')
        (self.main.parent / 'child.tex').write_text(r'''\begin{figure}
\caption[Example]{Long caption}
\label{fig:first}
\end{figure}''')
        result = compiler.build(self.main, strict=True)
        self.addCleanup(result.path.unlink, missing_ok=True)
        self.assertEqual(self.query(result.sync), {'figures': [_FIRST]})


if __name__ == '__main__':
    unittest.main()
