"""Tests for the GTA IV RSC container reader."""

import sys
import unittest
import zlib
from pathlib import Path

_SOURCE_ROOT = Path(__file__).resolve().parents[1]
if str(_SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(_SOURCE_ROOT))

from formats.binary_reader import BinaryReadError, BinaryReader
from formats.rsc import decompress_rsc, parse_rsc_header


class BinaryReaderTests(unittest.TestCase):
    def test_reads_little_endian_values(self):
        reader = BinaryReader(bytes([0x34, 0x12, 0x78, 0x56, 0x34, 0x12]))
        self.assertEqual(reader.u16(), 0x1234)
        self.assertEqual(reader.u32(), 0x12345678)
        self.assertEqual(reader.remaining, 0)

    def test_rejects_out_of_bounds_read(self):
        with self.assertRaises(BinaryReadError):
            BinaryReader(b"\x00").u16()


class RSCContainerTests(unittest.TestCase):
    @staticmethod
    def make_resource(payload=b"GaRAGE test payload"):
        return b"RSC\x05" + b"\x00\x00\x00\x00" + b"\x00\x00\x00\x00" + zlib.compress(payload)

    def test_parses_raw_header_fields(self):
        header = parse_rsc_header(self.make_resource())
        self.assertEqual(header.magic, "RSC")
        self.assertEqual(header.version, 5)
        self.assertEqual(header.header_size, 12)

    def test_decompresses_payload(self):
        expected = b"GaRAGE test payload"
        decoded, trailing = decompress_rsc(self.make_resource(expected))
        self.assertEqual(decoded, expected)
        self.assertEqual(trailing, 0)

    def test_rejects_wrong_signature(self):
        with self.assertRaises(BinaryReadError):
            parse_rsc_header(b"BAD\x05" + bytes(20))

    def test_rejects_truncated_zlib_stream(self):
        with self.assertRaises(BinaryReadError):
            decompress_rsc(self.make_resource()[:-3])

    def test_enforces_decompression_limit(self):
        with self.assertRaises(BinaryReadError):
            decompress_rsc(self.make_resource(b"A" * 2048), max_output_size=32)


if __name__ == "__main__":
    unittest.main()
