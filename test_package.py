"""ZIP round trips and rejection cases using only synthetic projects."""

import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import package


TEX = b'\\documentclass{article}\n\\begin{document}Hello\\end{document}'


def bundle(entries):
    data = BytesIO()
    with ZipFile(data, 'w', ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return data.getvalue()


def unpack(entries, filename='test.zip'):
    data = bundle(entries)
    return package.import_zip(filename, BytesIO(data), len(data))


class ZipTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.projects = self.home / 'OpenOverleaf Projects'
        for patch in [mock.patch.object(Path, 'home', return_value=self.home),
                      mock.patch.dict(package._import_roots, clear=True)]:
            patch.start()
            self.addCleanup(patch.stop)

    def test_roundtrip_and_dedup(self):
        script = ZipInfo('wrapper/scripts/run.sh')
        script.external_attr = 0o100755 << 16
        entries = {'./': b'', 'wrapper/empty/': b'', 'wrapper/src/paper.tex': TEX, 'wrapper/figures/图.pdf': b'%PDF-1.5',
                   'wrapper/main.tex': b'% \\documentclass{article}\n', script: b'echo test',
                   'wrapper/.git/config': b'ignored', '__MACOSX/ignored': b''}
        main = unpack(entries, '论文.ZIP')
        dest = self.projects / '论文'
        self.assertEqual(main, dest / 'src/paper.tex')
        self.assertEqual(package.project_root(main), dest)
        if os.name != 'nt':
            self.assertFalse((dest / 'scripts/run.sh').stat().st_mode & 0o111)
        self.assertFalse((dest / '.git').exists())
        self.assertEqual(unpack(entries, '论文.ZIP'), self.projects / '论文 (2)/src/paper.tex')
        (dest / '.secret').write_bytes(b'hidden')
        try:
            (dest / 'link').symlink_to(main)
        except OSError:
            if os.name != 'nt':
                raise
        out = package.export_zip(main)
        self.addCleanup(out.unlink)
        with ZipFile(out) as archive:
            self.assertEqual(set(archive.namelist()),
                             {'empty/', 'src/paper.tex', 'main.tex', 'figures/图.pdf', 'scripts/run.sh'})
            self.assertEqual(archive.read('figures/图.pdf'), b'%PDF-1.5')
            self.assertEqual(archive.read('scripts/run.sh'), b'echo test')

    def test_top_level(self):
        main = unpack({'main.tex': TEX, 'inner/chapter.tex': b'chapter'})
        self.assertEqual(main, self.projects / 'test/main.tex')
        self.assertEqual((main.parent / 'inner/chapter.tex').read_bytes(), b'chapter')

    def test_reject_links_traversal_and_conflicts(self):
        link = ZipInfo('symlink')
        link.external_attr = 0o120777 << 16
        for name in [link, '../secret', '/tmp/absolute', 'dir/../../secret', '..\\evil',
                     'c:/bad', 'main.tex/nested']:
            with self.subTest(name=name), self.assertRaises(ValueError):
                unpack({'main.tex': TEX, name: b'x'})
        self.assertFalse(self.projects.exists() and list(self.projects.iterdir()))

    def test_limits_and_cleanup(self):
        for attr, limit in [('MAX_ENTRIES', 1), ('MAX_EXPANDED_BYTES', 1), ('MAX_ZIP_BYTES', 1)]:
            with mock.patch.object(package, attr, limit), self.assertRaises(ValueError):
                unpack({'main.tex': TEX, 'img.png': b'data'})
        with self.assertRaises(ValueError):
            unpack({'a.png': b'data'})
        with self.assertRaises(ValueError):
            package.import_zip('test.zip', BytesIO(b'short'), 32)
        with self.assertRaises(ValueError):
            package.import_zip('test.zip', BytesIO(b'bad'), 3)
        self.assertFalse(self.projects.exists() and list(self.projects.iterdir()))

    def test_bundle_keeps_directories_without_main(self):
        main = unpack({'main.tex': TEX, 'fig/old.pdf': b'old'})
        for folder, entries in [('', {'fig/a.pdf': b'pdf', 'fig/sub/image.jpg': b'jpeg'}),
                                ('templates/pub', {'ref.bst': b'bst', 'style.sty': b'sty', 'pub.cls': b'cls'})]:
            data = bundle({**entries, '__MACOSX/.DS_Store': b'ignored'})
            names = package.add_bundle(main, folder, 'assets.zip', BytesIO(data), len(data))
            self.assertEqual(names, sorted((Path(folder) / n).as_posix() for n in entries))
            for name, value in entries.items():
                self.assertEqual((main.parent / folder / name).read_bytes(), value)
        self.assertEqual((main.parent / 'fig/old.pdf').read_bytes(), b'old')
        self.assertEqual(main.read_bytes(), TEX)

    def test_bundle_rejects_conflicts_and_symlinks(self):
        main = unpack({'main.tex': TEX})
        outside = self.home / 'outside'
        outside.mkdir()
        try:
            (main.parent / 'link').symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name == 'nt':
                self.skipTest('Symlink permission unavailable')
            raise
        for folder, name in [('', 'main.tex'), ('', 'link/x.sty'), ('link', 'x.sty'),
                             ('../bad', 'x.sty'), ('', '../bad.sty')]:
            data = bundle({'new/sub/y.sty': b'sty', name: b'bad'})
            with self.subTest(folder=folder, name=name), self.assertRaises(ValueError):
                package.add_bundle(main, folder, 'style.zip', BytesIO(data), len(data))
        self.assertEqual(main.read_bytes(), TEX)
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(sorted(p.name for p in main.parent.iterdir()), ['link', 'main.tex'])

    def test_bundle_rollback_on_publish_error(self):
        main = unpack({'main.tex': TEX})
        data = bundle({'first.sty': b'sty', 'sub/second.sty': b'sty'})
        real_link = package.os.link

        def collide(source, dest):
            if dest.name == 'second.sty':
                dest.write_bytes(b'other user')
            real_link(source, dest)

        with mock.patch.object(package.os, 'link', collide), self.assertRaises(ValueError):
            package.add_bundle(main, 'target', 'styles.zip', BytesIO(data), len(data))
        self.assertFalse((main.parent / 'target/first.sty').exists())
        self.assertEqual((main.parent / 'target/sub/second.sty').read_bytes(), b'other user')
