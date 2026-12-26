"""Small independent examples of the Prusa binary G-code file specification."""

import io
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from station import bgcode
from station.gcode import inspect_file
from station.livefile import layer_at_position
from station.printfile import Document, lines
from station.telemetry import Job

HEADER = struct.pack("<4sIH", b"GCDE", 1, 1)
PREFIX = b";LAYER_CHANGE\nM83\nG0X0Y0\n"
MOVES = b"G1X4Y6E1\n;LAYER_CHANGE\nG1X3Y5E1\n"
COMMAND = b"\xff\xff"
PACKED = (
    PREFIX
    + COMMAND
    + b"\xfb"
    + COMMAND
    + b"\xf7"
    + b"\x1d\x4e\x6fY\x1b\x0c"
    + COMMAND
    + b"\xfa;LAYER_CHANGE\n"
    + COMMAND
    + b"\xfb\x1d\x3e\x5fY\x1b\x0c"
    + COMMAND
    + b"\xf9"
)


def bits(text):
    return int(text.ljust((len(text) + 7) // 8 * 8, "0"), 2).to_bytes((len(text) + 7) // 8, "big")


def block(data, kind=1, codec=0, enc=0, crc=True):
    header = struct.pack("<HHI", kind, codec, len(data))
    value = data
    if codec:
        value = zlib.compress(data) if codec == 1 else bits("".join(f"1{c:08b}" for c in data))
        header += struct.pack("<I", len(value))
    part = header + struct.pack("<H", enc) + (b"\x80\x00\x80\x00" if kind == 5 else b"") + value
    return part + (struct.pack("<I", zlib.crc32(part)) if crc else b"")


def fixture(code, **kwargs):
    return (
        HEADER
        + block(b"Producer=PrusaSlicer 2.8.1\n", kind=0)
        + block(b"printer_model=MK4S\n", kind=3)
        + block(b"not an image\x00", kind=5, enc=2)
        + block(b"estimated printing time (normal mode)=12m 15s\n", kind=4)
        + block(b"filament_type=PLA\nfilament_colour=#234567\n", kind=2, codec=1)
        + block(code, **kwargs)
    )


class BinaryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "Object.BGCODE"

    def read(self, raw, **kwargs):
        self.path.write_bytes(raw)
        return inspect_file(self.path, **kwargs)

    def test_equal_geometry_across_all_compression_and_encoding_combinations(self):
        for codec in range(4):
            for enc in range(3):
                with self.subTest(codec=codec, encoding=enc):
                    updates = []
                    report = self.read(
                        fixture(PACKED if enc else PREFIX + MOVES, codec=codec, enc=enc),
                        progress=updates.append,
                    )
                    self.assertTrue(report.document.binary)
                    self.assertEqual(report.slicer, "PrusaSlicer 2.8.1")
                    self.assertEqual(report.machine, "MK4S")
                    self.assertEqual(report.material, "PLA")
                    self.assertEqual(report.colours, {0: "#234567"})
                    self.assertEqual(report.seconds, 735)
                    self.assertEqual(report.layer_count, 2)
                    self.assertEqual(report.segments, 2)
                    self.assertEqual(list(report.layers[1].traces), [4, 6, 3, 5])
                    self.assertEqual(updates, sorted(set(updates)))
                    self.assertEqual(updates[-1], 99)

    def test_carries_split_lines_and_final_line_without_terminator(self):
        r = self.read(HEADER + block(PREFIX + b"G1X") + block(MOVES[3:].rstrip(), codec=1))
        self.assertEqual(r.segments, 2)
        self.assertEqual(r.layer_count, 2)
        self.assertEqual(list(r.layers[0].traces), [0, 0, 4, 6])

    def test_optional_checksum_and_explicit_empty_blocks(self):
        no_crc = HEADER[:8] + b"\0\0"
        r = self.read(no_crc + block(b"", kind=2, crc=False) + block(PREFIX + MOVES, crc=False))
        self.assertEqual(r.layer_count, 2)
        self.assertEqual(r.segments, 2)

    def test_heatshrink_overlapping_matches_for_both_supported_windows(self):
        for width in (11, 12):
            data = bits("1010000011010000100" + format(1, f"0{width}b") + "0110")
            self.assertEqual(bgcode.heatshrink(data, 9, width, lambda: False), b"ABABABABA")
            with self.assertRaises(ValueError):
                bgcode.heatshrink(data, 8, width, lambda: False)
            with self.assertRaises(ValueError):
                bgcode.heatshrink(data + b"\x00", 9, width, lambda: False)

    def test_packed_literals_spaces_and_bad_commands(self):
        for token, want in [(b"\x1d\x0b", b"G1 0"), (b"\xffYZ", b"YZ"), (b"\xf1P", b"1P")]:
            self.assertEqual(bgcode.meatpack(COMMAND + b"\xfb" + token, lambda: False), want)
        for token in [COMMAND, COMMAND + b"\x09", COMMAND + b"\xfb\xffX", COMMAND + b"\xfb\xf0"]:
            with self.assertRaises(ValueError):
                bgcode.meatpack(token, lambda: False)

    def test_rejects_bad_checksum_invalid_header_bad_lengths_missing_code_and_truncation(self):
        raw = fixture(PACKED, codec=3, enc=2)
        modified = bytearray(raw)
        modified[-8] ^= 12
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.read(modified)
        for bad in (
            raw[:9],
            raw[:-1],
            raw + b"\0",
            raw[:4] + b"\x02" + raw[5:],
            HEADER + block(b"name=A", kind=0),
            HEADER + struct.pack("<HHI", 1, 0, 0xFFFFFFFF),
            HEADER + block(b"x", enc=3),
            HEADER + block(b"x", kind=8),
            HEADER + block(PREFIX + MOVES) + block(b"", kind=2),
            HEADER + block(PREFIX + b"\x00"),
        ):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError):
                self.read(bad)

    def test_rejects_deflate_beyond_the_declared_size_and_trailing_data(self):
        payload = b"a" * 5000
        data = zlib.compress(payload)
        for value, n in [(data, 100), (data + b"junk", 5000), (data[:-2], 5000), (data, 5010), (b"bad", 3)]:
            with self.assertRaises(ValueError):
                bgcode.expand(1, value, n, lambda: False)

    def test_block_count_aggregate_and_line_budgets(self):
        raw = HEADER + block(PREFIX) + block(MOVES)
        with patch.object(bgcode, "MAX_BLOCKS", 1), self.assertRaises(ValueError):
            self.read(raw)
        with patch("station.printfile.MAX_LINE", 8), self.assertRaises(ValueError):
            self.read(raw)
        for payload in (raw, HEADER + block(COMMAND + b"\xfb" + b"\x1d" * 40, enc=1)):
            with self.assertRaises(ValueError):
                list(bgcode.binary_lines(io.BytesIO(payload), len(payload), lambda: False, None, 44, 65536))

    def test_cancel_during_decompression_or_unpacking(self):
        raw = HEADER + block(PACKED, codec=2, enc=2)
        for step in (1, 2, 3):
            calls = iter([False] * step + [True])
            with self.assertRaises(InterruptedError):
                list(lines(io.BytesIO(raw), Document(len(raw), binary=True), calls.__next__, None))

    def test_never_infer_a_job_layer_from_a_compressed_byte_position(self):
        r = self.read(fixture(PACKED, codec=3, enc=2))
        n = r.document.size
        self.assertIsNone(layer_at_position(r, Job("Printing", file_size=n, file_position=n)))
