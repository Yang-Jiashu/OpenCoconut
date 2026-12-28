"""Archive round trips and rejection cases using only synthetic projects."""

import gzip
import os
import tarfile
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from backend import package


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


def tar_bundle(entries):
    data = BytesIO()
    with tarfile.open(fileobj=data, mode='w:gz') as archive:
        for name, value in entries:
            info = name if isinstance(name, tarfile.TarInfo) else tarfile.TarInfo(name)
            if info.name.endswith('/'):
                info.type = tarfile.DIRTYPE
            info.size = len(value)
            archive.addfile(info, BytesIO(value))
    return data.getvalue()


def unpack_tar(data, filename='source.tar.gz'):
    return package.import_zip(filename, BytesIO(data), len(data))


class ArchiveTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.projects = self.home / 'OpenCoconut Projects'
        for patch in [mock.patch.object(Path, 'home', return_value=self.home),
                      mock.patch.dict(package._import_roots, clear=True)]:
            patch.start()
            self.addCleanup(patch.stop)

    def test_tar_project_and_export(self):
        script = tarfile.TarInfo('paper/scripts/convert.sh')
        script.mode = 0o755
        entries = [('./', b''), ('paper/', b''), ('paper/empty/', b''),
                   ('paper/main.tex', b'% no document'), ('paper/src/article.tex', TEX),
                   ('paper/.git/config', b'ignored'), ('paper/fig/图.pdf', b'%PDF'),
                   (script, b'test'), ('paper/'+ 'long-'*22 + '.bib', b'refs')]
        body = tar_bundle(entries)
        main = unpack_tar(body)
        self.assertEqual(main, self.projects/'source/src/article.tex')
        self.assertEqual(main.read_bytes(), TEX)
        self.assertEqual(unpack_tar(body, 'source.TGZ'), self.projects/'source (2)/src/article.tex')
        self.assertFalse((self.projects/'source/.git').exists())
        if os.name != 'nt':
            self.assertFalse((self.projects/'source/scripts/convert.sh').stat().st_mode & 0o111)
        out = package.export_zip(main)
        self.addCleanup(out.unlink)
        with ZipFile(out) as z:
            self.assertIn('empty/', z.namelist())
            self.assertEqual(z.read('fig/图.pdf'), b'%PDF')
            self.assertEqual(z.read('long-'*22 + '.bib'), b'refs')

    def test_tar_rejects_special_entries_and_traversal(self):
        bad = ['/absolute', '../other.tex', 'dir/../../sibling', '..\\other.tex', 'C:/file.tex',
               '.hidden/../hidden', 'main.tex', 'main.tex/child', 'x/'*65 + 'part.tex']
        for kind in [tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.FIFOTYPE, tarfile.CHRTYPE,
                     tarfile.BLKTYPE, tarfile.GNUTYPE_SPARSE]:
            special = tarfile.TarInfo('.hidden/link')
            special.type = kind
            special.linkname = 'main.tex'
            bad.append(special)
        for name in bad:
            with self.subTest(name=name), self.assertRaises(ValueError):
                unpack_tar(tar_bundle([('main.tex', TEX), (name, b'')]))
        self.assertFalse(self.projects.exists() and list(self.projects.iterdir()))

    def test_tar_limits_truncation_and_cleanup(self):
        body = tar_bundle([('main.tex', TEX), ('.hidden', b'abcdef')])
        for attr, limit in [('MAX_ENTRIES', 1), ('MAX_ZIP_BYTES', 2),
                            ('MAX_EXPANDED_BYTES', len(TEX)), ('MAX_TEXT', 1)]:
            with mock.patch.object(package, attr, limit), self.assertRaises(ValueError):
                unpack_tar(body)
        with mock.patch.object(package, '_MAX_TAR_OVERHEAD', 512), \
                mock.patch.object(package, 'MAX_EXPANDED_BYTES', 512), self.assertRaises(ValueError):
            unpack_tar(body)
        huge = tarfile.TarInfo('main.tex')
        huge.pax_headers = {'comment':'X'*70000}
        for item in [body[:-1], body + body, gzip.compress(gzip.decompress(body)[:1024]),
                     tar_bundle([(huge, TEX)]), tar_bundle([('readme.txt', b'no tex')]),
                     b'invalid', bundle({'main.tex': TEX})]:
            with self.assertRaises(ValueError):
                unpack_tar(item)
        with self.assertRaises(ValueError):
            unpack_tar(body, '../foo.tar.gz')
        self.assertFalse(self.projects.exists() and list(self.projects.iterdir()))

    def test_tar_chunked_upload_and_binary_integrity(self):
        class BoundedStream(BytesIO):
            def read(self, size=-1):
                if size < 0 or size > package._CHUNK:
                    raise AssertionError('Expected a bounded request read')
                return super().read(size)

        image = os.urandom(package._CHUNK + 1)
        body = tar_bundle([('main.tex', TEX), ('fig/chart.pdf', image)])
        main = package.import_zip('example.tgz', BoundedStream(body), len(body))
        self.assertEqual((main.parent/'fig/chart.pdf').read_bytes(), image)
        with self.assertRaises(ValueError):
            package.import_zip('example.tgz', BoundedStream(body), len(body) + 1)

    def test_tar_not_accepted_as_zip_dependency(self):
        main = unpack({'main.tex': TEX})
        body = tar_bundle([('extra.sty', b'example')])
        with self.assertRaises(ValueError):
            package.add_bundle(main, '', 'extra.tgz', BytesIO(body), len(body))
        self.assertEqual(list(main.parent.iterdir()), [main])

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
