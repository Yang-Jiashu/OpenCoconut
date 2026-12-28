import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import workspace

from backend.figures import MAX_FIGURE_BYTES, import_figure, list_figures, resolve_figure


PDF = b'%PDF-1.6\n' + b'x' * 650000 + b'\n%%EOF\n'


class FigureTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.main = self.root / 'main.tex'
        self.main.touch()

    def test_exact_bytes_and_bounded_reads(self):
        class Stream(BytesIO):
            def read(self, n=-1):
                if not 0 < n <= 256 * 1024:
                    raise AssertionError('unbounded read')
                return super().read(min(n, 1019))

        source = Stream(PDF + b'next message')
        name = import_figure(self.main, '图_2 (café) #1.PDF', source, len(PDF))
        self.assertEqual(name, 'figures/2-cafe-1.pdf')
        self.assertEqual(resolve_figure(self.main, name).read_bytes(), PDF)
        self.assertEqual(source.tell(), len(PDF))

    def test_no_overwrites_on_concurrent_uploads(self):
        (self.root / 'figures').mkdir()
        existing = self.root / 'figures/figure.pdf'
        existing.write_bytes(b'old')
        def upload(_):
            return import_figure(self.main, '折线图.pdf', BytesIO(PDF), len(PDF))

        with ThreadPoolExecutor(4) as pool:
            names = list(pool.map(upload, range(4)))
        self.assertEqual(set(names), {f'figures/figure-{i}.pdf' for i in range(2, 6)})
        self.assertEqual(existing.read_bytes(), b'old')
        self.assertEqual(len(list_figures(self.main)), 5)

    def test_truncated_oversize_or_invalid_files(self):
        for name, size in [('a.pdf', len(PDF)+1), ('a.jpg', len(PDF)),
                           ('a.pdf', MAX_FIGURE_BYTES+1), ('a.exe', 9), ('../a.pdf', 9)]:
            with self.assertRaises(ValueError):
                import_figure(self.main, name, BytesIO(PDF), size)
        self.assertEqual(list((self.root/'figures').iterdir()), [])

    def test_hidden_and_linked_paths(self):
        (self.root / 'images').mkdir()
        (self.root / 'images/real.png').touch()
        (self.root / 'main.pdf').touch()
        (self.root / '.hidden.pdf').touch()
        try:
            (self.root / 'images/link.jpg').symlink_to(self.root/'images/real.png')
            (self.root / 'figures').symlink_to(self.root/'images', target_is_directory=True)
        except OSError:
            if os.name == 'nt':
                self.skipTest('Windows symlink privilege unavailable')
            raise
        self.assertEqual(list_figures(self.main), ['images/real.png'])
        for bad in ['../bad.pdf', 'main.pdf', '.hidden.pdf', 'images/link.jpg',
                    'figures/real.png', str(self.root / 'images/real.png')]:
            with self.assertRaises(ValueError):
                resolve_figure(self.main, bad)
        with self.assertRaises(ValueError):
            import_figure(self.main, 'file.pdf', BytesIO(PDF), len(PDF))

    @patch.object(workspace, '_DIR_FD', False)
    def test_without_directory_descriptors(self):
        for expected in ['figures/figure-CON.pdf', 'figures/figure-CON-2.pdf']:
            name = import_figure(self.main, 'CON.pdf', BytesIO(PDF), len(PDF))
            self.assertEqual(name, expected)
            self.assertEqual(resolve_figure(self.main, name).read_bytes(), PDF)
        with self.assertRaises(ValueError):
            import_figure(self.main, 'bad.pdf', BytesIO(b'broken'), 6)
        self.assertEqual(len(list((self.root/'figures').iterdir())), 2)

    def test_reject_non_project_previews(self):
        for name in ['D:/work/paper.pdf', 'file.pdf:ads.pdf', 'foo\\test.pdf', '.private.pdf']:
            with self.assertRaises(ValueError):
                resolve_figure(self.main, name)
