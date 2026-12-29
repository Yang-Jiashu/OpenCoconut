"""Guards around the image-heavy PDF compression setting."""
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from backend import pdf_speed


def _chunk(tag, data=b''):
    return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))


def _image(size=1000):
    header = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    pixels = zlib.compress((b'\0' + b'\x12\x34\x56' * size) * size)
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header)
            + _chunk(b'IDAT', pixels) + _chunk(b'IEND'))


_SOURCE = br"""% Image report
\def\foo{\int_0^1 x^2\,dx=\frac{1}{3}}
\documentclass[11pt,twocolumn]{article} % keep this
\usepackage{graphicx}
\begin{document}
$\foo$
\includegraphics[width=\linewidth]{chart.png}
\end{document}
"""


class PdfSpeedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.main = self.root / 'main.tex'
        self.chart = self.root / 'chart.png'
        self.main.write_bytes(_SOURCE)
        self.chart.write_bytes(_image())
        self.stamp = {str(self.main): None, str(self.chart): None}

    def test_lossless_setting_keeps_offsets_and_existing_overlay(self):
        source = _SOURCE.replace(b'width=', b'height=').replace(b'\n', b'\r\n')
        overlay = {Path('main.tex'): source}
        pdf_speed.prepare(self.main, self.stamp, overlay)
        result = overlay[Path('main.tex')]
        self.assertIn(br'\AtBeginDvi{\special{dvipdfmx:config z 1}}', result)
        self.assertEqual(result.replace(pdf_speed._SETTING, b''), source)
        self.assertIn(b'\r\n' + br'\begin{document}', result)
        pdf_speed.prepare(self.main, self.stamp, overlay)
        self.assertEqual(overlay[Path('main.tex')], result)
        self.assertEqual(self.main.read_bytes(), _SOURCE)

    def test_combines_with_raster_replacement(self):
        overlay = {}
        pdf_speed.prepare(self.main, self.stamp, overlay)
        rewritten = overlay[Path('main.tex')]
        self.assertIn(pdf_speed._SETTING, rewritten)
        self.assertIn(b'oo-image-', rewritten)
        self.assertTrue(any(p.suffix == '.pdf' for p in overlay))
        self.assertEqual(self.main.read_bytes(), _SOURCE)

    def test_local_style_reading_source_disables_both_rewrites(self):
        style = self.root / 'layout.sty'
        style.write_bytes(br'\def\size{\filesize{main.tex}}')
        self.stamp[str(style)] = None
        overlay = {}
        pdf_speed.prepare(self.main, self.stamp, overlay)
        self.assertEqual(overlay, {})

    def test_ignore_unusable_or_small_png(self):
        for data in (b'', _image(999), _image()[:29] + b'xxxx'):
            self.chart.write_bytes(data)
            overlay = {}
            pdf_speed.prepare(self.main, self.stamp, overlay)
            self.assertEqual(overlay, {})
        self.chart.unlink()
        pdf_speed.prepare(self.main, self.stamp, overlay)
        self.assertEqual(overlay, {})

    def test_ignore_nonstandard_or_inactive_document(self):
        for src in (
            _SOURCE.replace(br'\documentclass', br'% \documentclass'),
            _SOURCE.replace(br'\begin', br'% \begin'),
            _SOURCE.replace(br'\begin{document}', br'\startdocument'),
            _SOURCE.replace(br'\includegraphics', br'\relax'),
            _SOURCE.replace(br'\includegraphics', br'% \includegraphics'),
            _SOURCE.replace(br'\begin', br'\iffalse' + b'\n' + br'\begin'),
            _SOURCE.replace(br'\begin', br'\let\begin\other' + b'\n' + br'\begin'),
            br'\iffalse' + b'\n' + _SOURCE,
            br'\def\bar{unfinished' + b'\n' + _SOURCE,
            _SOURCE + _SOURCE,
        ):
            with self.subTest(source=src[:80]):
                self.main.write_bytes(src)
                overlay = {}
                pdf_speed.prepare(self.main, self.stamp, overlay)
                self.assertNotIn(pdf_speed._SETTING, overlay.get(Path("main.tex"), b""))

    def test_respect_project_compression_settings(self):
        style = self.root / 'layout.sty'
        self.stamp[str(style)] = None
        for command in (br'\special{dvipdfmx:config z 9}', br'\pdfcompresslevel=0',
                        br'\pdfobjcompresslevel=0', br'\pdf_compresslevel_set:n{3}'):
            with self.subTest(command=command):
                style.write_bytes(command)
                overlay = {}
                pdf_speed.prepare(self.main, self.stamp, overlay)
                self.assertNotIn(pdf_speed._SETTING, overlay.get(Path("main.tex"), b""))
