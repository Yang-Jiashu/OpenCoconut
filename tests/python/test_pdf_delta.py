"""Regression tests for the sparse xref writer and conservative compaction."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from backend import page_pdf, pdf_delta


@unittest.skipUnless(page_pdf.available(), 'Optional pikepdf required')
class DeltaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.pdf = page_pdf._pdf
        self.base, self.cut, self.dest = [self.folder/f'{n}.pdf' for n in ('base', 'cut', 'out')]
        self.build(self.base, ['private', 'second', 'third', 'last'])
        self.build(self.cut, ['edited', 'second'], shift=10)
        env = patch.dict(pdf_delta.os.environ, OPENCOCONUT_PDF_DELTA='1')
        env.start()
        self.addCleanup(env.stop)

    def build(self, path, texts, *, shift=0, shared=False):
        pdf = self.pdf
        with pdf.new() as doc:
            doc.docinfo.Title = 'Report'
            for i, text in enumerate(texts):
                page = doc.add_blank_page(page_size=(300, 400))
                page.Contents = doc.make_stream(f'BT /F 12 Tf 11 33 Td ({text}) Tj ET'.encode())
                font = pdf.Dictionary(Type=pdf.Name.Font, Subtype=pdf.Name.Type1, BaseFont=pdf.Name.Helvetica)
                page.Resources = pdf.Dictionary(Font=pdf.Dictionary(F=font))
                if i == 0:
                    link = pdf.Dictionary(Type=pdf.Name.Annot, Subtype=pdf.Name.Link,
                                          Rect=[10+shift, 12, 20+shift, 18],
                                          A=pdf.Dictionary(S=pdf.Name.URI, URI='https://example.org/'))
                    page.Annots = doc.make_indirect(pdf.Array([doc.make_indirect(link)]))
            if shared:
                doc.pages[-1].Contents = doc.pages[0].Contents
            doc.save(path, min_version='1.5', object_stream_mode=pdf.ObjectStreamMode.generate)

    def test_single_page_sparse_index_scrubs_stale_text_preserves_links(self):
        original = self.base.read_bytes()
        with self.pdf.open(self.base) as base:
            old = base.pages[0].Contents
            number, raw = old.objgen, old.read_raw_bytes()
            last = base.pages[-1].Contents.objgen
        self.assertTrue(page_pdf.merge(self.base, self.cut, self.dest, 1, 4))
        data = self.dest.read_bytes()
        self.assertEqual(original, self.base.read_bytes())
        self.assertNotIn(raw, data)
        self.assertEqual(data[len(original):][:len(pdf_delta._MARKER)], pdf_delta._MARKER)
        with self.pdf.open(self.dest, attempt_recovery=False) as doc:
            self.assertEqual(doc.trailer.OCCount, 1)
            self.assertEqual(doc.trailer.OCStart, len(original))
            self.assertEqual(doc.trailer.Prev, int(original.rsplit(b'startxref', 1)[1].split()[0]))
            self.assertEqual(len(doc.pages), 4)
            self.assertIn(b'edited', doc.pages[0].Contents.read_bytes())
            self.assertEqual(doc.get_object(*number).read_bytes(), b'')
            self.assertEqual(last, doc.pages[-1].Contents.objgen)
            link = doc.pages[0].Annots[0]
            self.assertEqual(list(link.Rect), [20, 12, 30, 18])
            self.assertEqual(str(link.A.URI), 'https://example.org/')
            self.assertEqual(doc.check_pdf_syntax(), [])

    def test_reflow_repeated_updates_and_compaction_reset_the_chain(self):
        with patch.object(pdf_delta, '_MAX_UPDATES', 2):
            for i, depth in enumerate([1, 2, 0, 1]):
                self.build(self.cut, [f'first-{i}', f'next-{i}', 'third'])
                prepared = page_pdf.prepare(self.base)
                self.assertTrue(page_pdf.merge(self.base, self.cut, self.dest,
                                                1, 4, last=2, prepared=prepared))
                with self.pdf.open(self.dest, attempt_recovery=False) as doc:
                    self.assertEqual(doc.trailer.get('/OCCount', 0), depth)
                    self.assertEqual('/Prev' in doc.trailer, bool(depth))
                    self.assertEqual('/OCStart' in doc.trailer, bool(depth))
                    for page, word in zip(doc.pages, [f'first-{i}', f'next-{i}', 'third', 'last']):
                        self.assertIn(word.encode(), page.Contents.read_bytes())
                    self.assertEqual(doc.check_pdf_syntax(), [])
                self.dest.replace(self.base)

    def test_switch_pages_resolves_old_content_across_sparse_revisions(self):
        # The stream being replaced may be several xref sections back.
        words = ['private', 'second', 'third', 'last']
        for depth, index in enumerate([0, 2, 0, 1], 1):
            with self.pdf.open(self.base) as old:
                removed = old.pages[index].Contents.read_raw_bytes()
            words[index] = f'update-{depth}'
            self.build(self.cut, words[:index+1])
            self.assertTrue(page_pdf.merge(self.base, self.cut, self.dest, index+1, 4, witness=False))
            self.assertNotIn(removed, self.dest.read_bytes())
            with self.pdf.open(self.dest, attempt_recovery=False) as doc:
                self.assertEqual(doc.trailer.OCCount, depth)
                for page, word in zip(doc.pages, words):
                    self.assertIn(word.encode(), page.Contents.read_bytes())
                self.assertEqual(doc.check_pdf_syntax(), [])
            self.dest.replace(self.base)

    def test_shared_contents_are_not_scrubbed_from_an_unchanged_page(self):
        self.build(self.base, ['private', 'second', 'third', 'last'], shared=True)
        self.assertTrue(page_pdf.merge(self.base, self.cut, self.dest, 1, 4))
        with self.pdf.open(self.dest, attempt_recovery=False) as doc:
            self.assertNotIn('/OCCount', doc.trailer)
            self.assertIn(b'private', doc.pages[-1].Contents.read_bytes())
            self.assertIn(b'edited', doc.pages[0].Contents.read_bytes())

    def test_compact_fallback_for_opt_out_limits_and_private_clone_failure(self):
        for guard in [patch.dict(pdf_delta.os.environ, OPENCOCONUT_PDF_DELTA='0'),
                      patch.object(pdf_delta, '_MAX_APPEND', 16),
                      patch.object(pdf_delta, '_clone', side_effect=OSError),
                      patch.object(pdf_delta, '_scrub', side_effect=ValueError)]:
            with guard:
                self.assertTrue(page_pdf.merge(self.base, self.cut, self.dest, 1, 4))
            with self.pdf.open(self.dest, attempt_recovery=False) as doc:
                self.assertNotIn('/Prev', doc.trailer)
                self.assertIn(b'edited', doc.pages[0].Contents.read_bytes())
            self.assertEqual(set(self.folder.iterdir()), {self.base, self.cut, self.dest})
