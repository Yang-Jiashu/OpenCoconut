import os
import random
import unittest
from unittest.mock import patch

from backend import png_accelerate as png


class AccelerateTests(unittest.TestCase):
    def test_unavailable_or_disabled(self):
        with patch.object(png, '_load', return_value=None):
            self.assertFalse(png.available())
            self.assertIsNone(png.split(bytes(5), 1, 1))
        with patch.dict(os.environ, OPENCOCONUT_ACCELERATE='0'), \
                patch.object(png, '_load', side_effect=AssertionError):
            self.assertFalse(png.available())
            self.assertIsNone(png.split(bytes(5), 1, 1))

    def test_dimensions_and_buffer_length_checked_before_ffi(self):
        cases = [(bytes(5), 0, 1), (bytes(5), 1, -1), (bytes(5), 1, True),
                 (bytes(5), 1.0, 1), (bytes(5), True, 1), (bytes(5), 2**64, 1),
                 (bytes(32769*4+1), 32769, 1), (bytes(65*5), 1, 65),
                 (bytes(6), 1, 1), (bytes(9), 1, 2), (bytearray(5), 1, 1)]
        with patch.object(png, '_load', side_effect=AssertionError):
            for rows, width, count in cases:
                with self.subTest(width=width, count=count):
                    self.assertIsNone(png.split(rows, width, count))

    def test_declined_native_call_does_not_publish_partial_buffers(self):
        import ctypes as c

        def buffer(address, count, width, stride):
            return address

        for convert_status, alpha_status in [(-1, 0), (0, -1)]:
            methods = c, buffer, lambda *_: convert_status, lambda *_: alpha_status
            with patch.object(png, '_load', return_value=methods), \
                    patch.dict(os.environ, OPENCOCONUT_ACCELERATE='1'):
                self.assertIsNone(png.split(bytes(5), 1, 1))
        methods = c, buffer, self.fail, self.fail
        with patch.object(png, '_load', return_value=methods):
            self.assertIsNone(png.split(bytes(5) + b'\x05' + bytes(4), 1, 2))

    @unittest.skipUnless(png.available(), 'Requires macOS vImage')
    def test_native_bytes_equal_portable_filter_split(self):
        rng = random.Random(21)
        for width, count in [(1, 1), (2, 5), (15, 7), (16, 8), (17, 9), (1025, 64), (32768, 3)]:
            with self.subTest(width=width, count=count):
                filters = [bytes([index % 5]) for index in range(count)]
                chunks = [rng.randbytes(width * 4) for _ in filters]
                rows = b''.join(tag + row for tag, row in zip(filters, chunks))
                rgb, mask = png.split(rows, width, count)
                self.assertEqual(rgb, b''.join(tag + b''.join(row[p:p+3] for p in range(0, len(row), 4))
                                               for tag, row in zip(filters, chunks)))
                self.assertEqual(mask, b''.join(tag + row[3::4] for tag, row in zip(filters, chunks)))
                self.assertEqual(rows, b''.join(tag + row for tag, row in zip(filters, chunks)))
