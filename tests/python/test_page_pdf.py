"""Validate the full, downloadable PDF assembled from a stopped engine."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import page_pdf


@unittest.skipUnless(page_pdf.available(), 'Optional pikepdf required')
class PagePdfTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base, self.cut, self.dest = (Path(temp.name) / f'{name}.pdf'
                                           for name in ('base', 'cut', 'merged'))
        self.pdf = page_pdf._pdf
        self.write(self.base, ['one', 'two', 'three', 'four'])

    def write(self, path, words, adjust=None):
        pdf = self.pdf
        with pdf.new() as doc:
            doc.docinfo.Title = 'Document'
            doc.docinfo.CreationDate = 'D:20260101' if path == self.base else 'D:20260102'
            doc.Root.Names = pdf.Dictionary()
            names = pdf.NameTree.new(doc)
            doc.Root.Names.Dests = names.obj
            for index, word in enumerate(words):
                p = doc.add_blank_page(page_size=(300, 400))
                p.Contents = doc.make_stream(f'BT /F 12 Tf 10 30 Td ({word}) Tj ET'.encode())
                font = pdf.Dictionary(Type=pdf.Name.Font, Subtype=pdf.Name.Type1,
                                      BaseFont=pdf.Name.Helvetica)
                p.Resources = pdf.Dictionary(Font=pdf.Dictionary(F=font))
                names[f'dest-{index}'] = pdf.Array([p.obj, pdf.Name.XYZ, 5, 390, None])
            # A stopped prefix omits the target of this forward link.
            doc.pages[1].Annots = pdf.Array([pdf.Dictionary(
                Type=pdf.Name.Annot, Subtype=pdf.Name.Link, Rect=[10, 10, 40, 20],
                A=pdf.Dictionary(S=pdf.Name.GoTo, D='dest-3'))])
            if adjust:
                adjust(doc, names)
            doc.save(path)

    def merge(self):
        return page_pdf.merge(self.base, self.cut, self.dest, 2, 4)

    def test_changed_page_preserves_forward_links_and_original_pages(self):
        def subset(doc, names):
            doc.pages[1].Resources.Font.F.BaseFont = self.pdf.Name('/ABCDEF+Helvetica')
        self.write(self.cut, ['one', 'new', 'three'], subset)
        self.assertTrue(self.merge())
        with self.pdf.open(self.dest) as result:
            self.assertEqual(len(result.pages), 4)
            for page, word in zip(result.pages, [b'one', b'new', b'three', b'four']):
                self.assertIn(word, page.Contents.read_bytes())
            self.assertEqual(str(result.pages[1].Resources.Font.F.BaseFont), '/ABCDEF+Helvetica')
            names = self.pdf.NameTree(result.Root.Names.Dests)
            link = str(result.pages[1].Annots[0].A.D)
            self.assertEqual(names[link][0].objgen, result.pages[3].objgen)
        with self.pdf.open(self.base) as original:
            self.assertIn(b'two', original.pages[1].Contents.read_bytes())

    def test_requires_exactly_one_changed_page_and_one_witness(self):
        for words in (['one', 'two', 'three'], ['different', 'new', 'three'],
                      ['one', 'new', 'different'], ['one', 'new'],
                      ['one', 'new', 'three', 'four']):
            with self.subTest(words=words):
                self.write(self.cut, words)
                self.assertFalse(self.merge())
                self.assertFalse(self.dest.exists())
        self.write(self.cut, ['one', 'new', 'three'])
        self.assertFalse(page_pdf.merge(self.base, self.cut, self.dest, 2, 5))
        self.assertFalse(page_pdf.merge(self.base, self.cut, self.base, 2, 4))

    def test_moved_link_in_reflowed_text_keeps_forward_action(self):
        def move(doc, names):
            doc.pages[1].Annots[0].Rect = [30, 30, 50, 50]
        self.write(self.cut, ['one', 'new', 'three'], move)
        self.assertTrue(self.merge())
        with self.pdf.open(self.dest) as pdf:
            link = pdf.pages[1].Annots[0]
            self.assertEqual(list(link.Rect), [30, 30, 50, 50])
            self.assertEqual(str(link.A.D), 'dest-3')

    def test_rejects_annotation_anchor_metadata_box_and_witness_font_changes(self):
        edits = dict(
            rect=lambda d, n: setattr(d.pages[1].Annots[0], 'Rect', [30, 30, 10, 50]),
            link=lambda d, n: setattr(d.pages[1].Annots[0].A, 'D', 'other'),
            anchor=lambda d, n: n['dest-0'].__setitem__(3, 320),
            title=lambda d, n: setattr(d.docinfo, 'Title', 'Other'),
            box=lambda d, n: setattr(d.pages[1], 'MediaBox', [0, 0, 250, 400]),
            font=lambda d, n: setattr(d.pages[2].Resources.Font.F, 'BaseFont', self.pdf.Name.Courier))
        self.dest.write_bytes(b'previous')
        for name, change in edits.items():
            with self.subTest(name=name):
                self.write(self.cut, ['one', 'new', 'three'], change)
                self.assertFalse(self.merge())
                self.assertEqual(self.dest.read_bytes(), b'previous')

    def test_failure_or_unavailable_dependency_leaves_no_output(self):
        self.cut.write_bytes(b'broken')
        self.assertFalse(self.merge())
        with self.pdf.open(self.base) as protected:
            protected.save(self.cut, encryption=self.pdf.Encryption(owner='test', user='test'))
        self.assertFalse(self.merge())
        self.write(self.cut, ['one', 'new', 'three'])
        with patch.object(page_pdf, 'available', return_value=False):
            self.assertFalse(self.merge())
        with patch.object(page_pdf.os, 'replace', side_effect=OSError):
            self.assertFalse(self.merge())
        self.assertEqual(set(self.base.parent.iterdir()), {self.base, self.cut})
