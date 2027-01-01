"""Synthetic PNGs only. The 8 MP sample is encoded one scanline at a time."""
import random
import re
import struct
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from backend import jobs, raster
from backend.paths import engine_path


WIDTH, HEIGHT = 4000, 2000
ENGINE = engine_path().resolve()


def _chunk(tag, data=b''):
    return (struct.pack('>I', len(data)) + tag + data
            + struct.pack('>I', zlib.crc32(tag + data)))


def _png(payload, w=WIDTH, h=HEIGHT, bits=8, color=6, interlace=0, dpi=(11811, 11811, 1)):
    header = struct.pack('>IIBBBBB', w, h, bits, color, 0, 0, interlace)
    density = _chunk(b'pHYs', struct.pack('>IIB', *dpi)) if dpi else b''
    return (b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header) + density
            + _chunk(b'IDAT', payload[:53]) + _chunk(b'IDAT', payload[53:]) + _chunk(b'IEND'))


def _pixels():
    # Keep the working set small. Each row alternates opaque and translucent pixels.
    row = b'\0' + b'\x12\x34\x56\xff\x9a\xbc\xde\x40' * (WIDTH // 2)
    encoder = zlib.compressobj(1)
    return b''.join(encoder.compress(row) for _ in range(HEIGHT)) + encoder.flush()


class RasterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.png = _png(_pixels())

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        for mapping in (raster._cache, raster._files):
            cache = patch.dict(mapping, clear=True)
            cache.start()
            self.addCleanup(cache.stop)

    def test_split_filters_and_channels_across_decoder_chunks(self):
        # Incompressible filtered bytes force at least one decoder input boundary.
        rng = random.Random(42)
        rows = [rng.randbytes(WIDTH * 4) for _ in range(5)]
        compressed = zlib.compress(b''.join(bytes([i]) + row for i, row in enumerate(rows)))
        self.assertGreater(len(compressed), 65536)
        rgb, alpha = raster._split(WIDTH, 5, compressed)
        expected_rgb = bytearray()
        expected_alpha = bytearray()
        for index, row in enumerate(rows):
            expected_rgb.append(index)
            expected_alpha.append(index)
            for pos in range(0, len(row), 4):
                expected_rgb.extend(row[pos:pos + 3])
                expected_alpha.append(row[pos + 3])
        self.assertEqual(zlib.decompress(rgb), expected_rgb)
        self.assertEqual(zlib.decompress(alpha), expected_alpha)

    def test_split_rejects_invalid_rows_and_streams(self):
        row = b'\x00abcd'
        for payload in (zlib.compress(row[:-1]), zlib.compress(b'\x05abcd'),
                        zlib.compress(row * 2), zlib.compress(row)[:-1],
                        zlib.compress(row) + b'trailing'):
            with self.subTest(payload=payload), self.assertRaises((ValueError, zlib.error)):
                raster._split(1, 1, payload)

    def test_parallel_streams_reproduce_filtered_rows_in_order(self):
        rng = random.Random(331)
        width, height = 613, 329  # More than four batches and a short final batch.
        data = b''.join(bytes([i % 5]) + (bytes(width * 4) if i < 128 else rng.randbytes(width * 4))
                        for i in range(height))
        source = zlib.compress(data)
        reference = raster._portable_split(data, width, height)
        with patch.object(raster.hardware, 'profile', return_value={'parallel': True}), \
                patch.object(raster, '_PARALLEL_PIXELS', 1), \
                patch.object(raster, '_deflate', wraps=raster._deflate) as encode:
            actual = raster._split(width, height, source)
            self.assertEqual(encode.call_count, 6)
            for packed, raw in zip(actual, reference):
                reader = zlib.decompressobj()
                self.assertEqual(reader.decompress(packed), raw)
                self.assertTrue(reader.eof)
                self.assertFalse(reader.unused_data)
            with self.assertRaises((ValueError, zlib.error)):
                raster._split(width, height, source[:-1])
            with patch.object(raster, '_LIMIT', 128), self.assertRaisesRegex(ValueError, 'budget'):
                raster._split(width, height, source)
            self.assertFalse(raster._parallel.locked())

    def test_parallel_busy_or_unavailable_uses_serial_and_cancel_stops_early(self):
        rows = (b'\0' + b'\x01\x02\x03\x04' * 256) * 400
        source = zlib.compress(rows)
        expected = raster._split(256, 400, source)
        with patch.object(raster.hardware, 'profile', return_value={'parallel': True}), \
                patch.object(raster, '_PARALLEL_PIXELS', 1):
            with raster._parallel, patch.object(raster, 'ThreadPoolExecutor', side_effect=AssertionError):
                self.assertEqual(raster._split(256, 400, source), expected)
            with patch.object(raster, 'ThreadPoolExecutor', side_effect=RuntimeError):
                self.assertEqual(raster._split(256, 400, source), expected)
            job = jobs.Job(self.root/'main.tex', 'test')
            with patch.object(job, 'check', side_effect=[None, None, jobs.Cancelled('stop')]), \
                    self.assertRaises(jobs.Cancelled):
                raster._split(256, 400, source, job)
            self.assertFalse(raster._parallel.locked())

    def test_wrap_rejects_unsupported_headers_and_damaged_chunks_before_decode(self):
        for kwargs in [dict(w=499), dict(w=32769), dict(w=16384, h=8192),
                       dict(color=3), dict(bits=16), dict(interlace=1),
                       dict(dpi=(11811, 11811, 0)), dict(dpi=(200, 200, 1)), dict(dpi=(11811, 4000, 1))]:
            with self.subTest(kwargs=kwargs), patch.object(raster, '_split') as decode:
                self.assertIsNone(raster._wrap(_png(b'ignored', **kwargs)))
                decode.assert_not_called()
        damaged = bytearray(self.png)
        damaged[damaged.index(b'IDAT') + 5] ^= 1
        for data in (b'not a PNG', self.png[:-1], damaged):
            self.assertIsNone(raster._wrap(data))

    def test_rgb_reuses_predictor_and_preserves_srgb_and_geometry(self):
        raw = zlib.compress((b'\0' + b'\x11\x33\x55' * 1000) * 1000)
        data = _png(raw, w=1000, h=1000, color=2, dpi=None)
        pdf = raster._wrap(data[:33] + _chunk(b'sRGB', b'\0') + data[33:])
        self.assertIn(b'/CalRGB', pdf)
        self.assertIn(b'/Intent/Perceptual', pdf)
        self.assertNotIn(b'/SMask', pdf)
        self.assertIn(b'/MediaBox[0 0 1000.0000000 1000.0000000]', pdf)
        self.assertIn(b'stream\n' + raw + b'\nendstream', pdf)
        # A transparent colour key cannot be passed through as ordinary RGB.
        for extra in (_chunk(b'tRNS', b'\0'*6), _chunk(b'sRGB', b'\xff')):
            self.assertIsNone(raster._wrap(data[:33] + extra + data[33:]))
        with self.assertRaises((ValueError, zlib.error)):
            raster._wrap(_png(raw[:-2], w=1000, h=1000, color=2))

    def test_idot_index_does_not_change_pixels_or_bypass_validation(self):
        raw = zlib.compress((b'\0' + b'\x10\x33\x55\xfe' * 1000) * 1000)
        plain = _png(raw, w=1000, h=1000)
        index = _chunk(b'iDOT', b'\0' * 28)
        pos = plain.index(b'IDAT') - 4
        indexed = plain[:pos] + index + plain[pos:]
        self.assertEqual(raster._wrap(indexed), raster._wrap(plain))
        damaged = bytearray(indexed)
        damaged[pos + 8] ^= 1
        self.assertIsNone(raster._wrap(damaged))
        bad = _png(raw[:-4], w=1000, h=1000)
        with self.assertRaises((ValueError, zlib.error)):
            raster._wrap(bad[:pos] + index + bad[pos:])

    def test_proof_reuses_only_ready_images_and_preserves_tex_overlay(self):
        main, a, b = [self.root / name for name in ('main.tex', 'a.png', 'b.png')]
        src = b'\\includegraphics[width=10cm]{a.png}\n'
        main.write_bytes(src)
        a.write_bytes(self.png)
        stamp = {str(main): (1,), str(a): (2,)}
        initial = {}
        with patch.object(Path, 'open', side_effect=AssertionError('cold proof opened a file')):
            raster.prepare(self.root, stamp, initial, cached_only=True)
        self.assertEqual(initial, {})
        raster.prepare(self.root, stamp, initial)
        pdf_name = next(rel for rel in initial if rel.suffix == '.pdf')
        b.write_bytes(self.png)
        stamp[str(b)] = (3,)
        source = b'% adapted\n' + src + src.replace(b'a.png', b'b.png')
        proof = {Path('main.tex'): source}
        with patch.object(raster, '_image', side_effect=AssertionError('proof loaded a PNG')):
            raster.prepare(self.root, stamp, proof, cached_only=True)
            self.assertEqual(proof[Path('main.tex')], source.replace(b'a.png', pdf_name.name.encode()))
            self.assertIs(proof[pdf_name], initial[pdf_name])
            # A concurrent cache update or a source edit must fall back, never
            # wait for the full build or display a stale image.
            skipped = {}
            with raster._cache_lock:
                raster.prepare(self.root, stamp, skipped, cached_only=True)
            self.assertEqual(skipped, {})
            raster.prepare(self.root, {**stamp, str(a): (4,)}, skipped, cached_only=True)
            self.assertEqual(skipped, {})
            raster._cache.clear()
            raster.prepare(self.root, stamp, skipped, cached_only=True)
            self.assertEqual(skipped, {})

    def test_fractional_dpi_and_stamp_invalidation(self):
        image = self.root / 'chart.png'
        raw = zlib.compress((b'\0' + b'\x11\x33\x55\xfe' * 1862) * 1325)
        image.write_bytes(_png(raw, w=1862, h=1325, dpi=(5669, 5669, 1)))
        first = raster._image(image, None, (1,))
        self.assertIn(b'/MediaBox[0 0 931.0478455 662.5340469]', first[1])
        self.assertIn(b'/SMask', first[1])
        with patch.object(Path, 'open', side_effect=AssertionError('reread unchanged image')):
            self.assertEqual(first, raster._image(image, None, (1,)))
        image.write_bytes(_png(raw, w=1862, h=1325, dpi=(11811, 11811, 1)))
        second = raster._image(image, None, (2,))
        self.assertNotEqual(first, second)
        raster._cache.clear()
        with patch.object(raster, '_wrap', wraps=raster._wrap) as encode:
            self.assertEqual(second, raster._image(image, None, (2,)))
            encode.assert_called_once()

    def test_prepare_reuses_pdf_without_mutating_originals(self):
        (self.root/'fig').mkdir()
        source = br'''\documentclass{article}
\usepackage{graphicx}
\begin{document}
\includegraphics[width=0.3\linewidth]{fig/a.png}
\includegraphics[width=0.3\linewidth]{fig/a.png}
\includegraphics[width=100pt]{fig/b.png}
\end{document}
'''
        originals = {'main.tex': source, 'fig/a.png': self.png, 'fig/b.png': self.png}
        for name, data in originals.items():
            (self.root/name).write_bytes(data)
        stamp = {str(self.root/name): None for name in originals}
        overlay = {}
        with patch.object(raster, '_image', wraps=raster._image) as image, \
                patch.object(raster, '_wrap', wraps=raster._wrap) as encode:
            raster.prepare(self.root, stamp, overlay)
            self.assertEqual(image.call_count, 2)  # One lookup per unique path.
            repeated = {}
            raster.prepare(self.root, stamp, repeated)
            self.assertEqual(repeated, overlay)
            encode.assert_called_once()  # Identical bytes, even at a second path.
        self.assertEqual(len(overlay), 2)
        (name,) = [p for p in overlay if p.suffix == '.pdf']
        pdf = overlay[name]
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertTrue(pdf.rstrip().endswith(b'%%EOF'))
        self.assertIn(b'/SMask ', pdf)
        self.assertIn(b'/DeviceGray', pdf)
        self.assertEqual(pdf.count(b'/Predictor 15'), 2)
        offset = int(re.search(br'startxref\s+(\d+)', pdf)[1])
        self.assertEqual(pdf[offset:offset+4], b'xref')
        self.assertEqual(overlay[Path('main.tex')].count(name.name.encode('ascii')), 3)
        after = {p.relative_to(self.root).as_posix(): p.read_bytes()
                 for p in self.root.rglob('*') if p.is_file()}
        self.assertEqual(after, originals)

        if ENGINE.is_file():
            # Only the regenerated TeX and its PDF enter the integration test.
            with tempfile.TemporaryDirectory() as work:
                for rel, body in overlay.items():
                    (Path(work)/rel).write_bytes(body)
                run = subprocess.run([str(ENGINE), '--untrusted', 'main.tex'], cwd=work,
                                     stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
                self.assertEqual(run.returncode, 0, run.stdout[-2000:])
                result = (Path(work)/'main.pdf').read_bytes()
                self.assertTrue(result.startswith(b'%PDF-'))
                self.assertTrue(result.rstrip().endswith(b'%%EOF'))

    def test_prepare_keeps_native_paths_and_bad_pixel_data(self):
        main = self.root/'main.tex'
        image = self.root/'a.png'
        stamp = {str(main): None, str(image): None}
        main.write_bytes(br'''\includegraphics{a.png}
\includegraphics[height=3cm]{a.png}
\includegraphics[width=90pt,height=2cm]{a.png}
\includegraphics[trim=1 2 3 4,clip,width=\linewidth]{a.png}
\includegraphics[width=\customsize]{a.png}
\includegraphics[width=10cm]{\dynamicpath/a.png}
\includegraphics[width=0.3\linewidth]{../a.png}
% \includegraphics[width=0.3\linewidth]{a.png}
''')
        image.write_bytes(self.png)
        overlay = {}
        with patch.object(raster, '_image') as lookup:
            raster.prepare(self.root, stamp, overlay)
            lookup.assert_not_called()
        main.write_bytes(br'\includegraphics[width=0.3\linewidth]{a.png}')
        image.write_bytes(_png(zlib.compress(b'\x00short')))
        raster.prepare(self.root, stamp, overlay)
        self.assertEqual(overlay, {})
        self.assertFalse(raster._cache)
