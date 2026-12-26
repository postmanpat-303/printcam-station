"""Sliced XY motion previews, arcs and tool colour metadata."""

import math
import unittest
from unittest.mock import patch

from station.arcs import arc_points
from station.gcode import UNKNOWN_TOOL, Parser


def read(source):
    parser = Parser("slice.gcode")
    for line in source.splitlines():
        parser.line(line.strip())
    return parser.result()


class ArcTests(unittest.TestCase):
    def test_radius_and_offsets_clockwise_and_counter_clockwise(self):
        for clockwise in (True, False):
            with self.subTest(clockwise=clockwise):
                y = -1 if clockwise else 1
                quarter = arc_points(1, 0, 0, y, clockwise, {"I": -1})
                other = arc_points(1, 0, 0, y, clockwise, {"R": 1})
                for a, b in zip(quarter, other, strict=True):
                    self.assertLess(math.dist(a, b), 1e-10)
                long_arc = arc_points(1, 0, 0, y, clockwise, {"R": -1})
                self.assertGreater(len(long_arc), 2 * len(quarter))
                self.assertEqual(quarter[-1], (0, y))
                self.assertTrue(all(x >= 0 and yy * y >= 0 for x, yy in quarter))
                for x, yy in quarter:
                    self.assertAlmostEqual(math.hypot(x, yy), 1)

    def test_partial_or_unsupported_arcs_do_not_turn_into_straight_extrusions(self):
        self.assertIsNone(arc_points(0, 0, 2, 2, False, {"R": 0.1}))
        self.assertIsNone(arc_points(0, 0, 2, 2, True, {"I": 1, "J": 1, "R": 3}))
        self.assertIsNone(arc_points(0, 0, 0, 0, False, {"R": 2}))
        self.assertIsNone(arc_points(0, 0, 100, 100, False, {"I": 1}))
        for invalid in ("G18\nG2 X20 I10 E1", "G3 X20 R5 E1", "G03 X20 I1 E1", "G3 X20 I10 P4 E1"):
            r = read(";LAYER_CHANGE\nG0X0Y4\nM83\n" + invalid)
            self.assertTrue(r.layers[0].partial)
            self.assertTrue(r.partial)
            self.assertEqual(r.segments, 0)

    def test_complete_circle_helical_endpoints_and_correct_plane(self):
        r = read("""
        SET_PRINT_STATS_INFO CURRENT_LAYER=1 TOTAL_LAYER=1
        M83
        G17
        T2
        G1X10Y0Z.2
        G3 I-10 J0 E1
        G2 X0 Y-10 I-10 J0 Z.4 E.5
        G2 X-10 Y0 I0 J10
        """)
        a = r.layers[0]
        self.assertEqual((r.arcs, a.arcs), (2, 2))
        self.assertEqual(a.z, 0.2)
        self.assertGreater(r.segments, 24)
        self.assertFalse(a.partial)
        self.assertEqual(list(a.traces[-2:]), [0, -10])
        self.assertEqual(set(a.tools), {2})
        for i in range(0, len(a.traces), 4):
            self.assertAlmostEqual(math.hypot(*a.traces[i : i + 2]), 10, places=5)
        self.assertAlmostEqual(r.bounds[0], -10, delta=0.05)

    def test_absolute_center_and_relative_endpoint_respect_units(self):
        r = read("""
        ;LAYER:0
        G20
        G0 X2 Y1
        M83
        G91
        G90.1
        G03 X-1 Y1 I1 J1 E1
        G91.1
        G03 X-1 Y-1 I0 J-1 E1
        """)
        self.assertEqual(r.arcs, 2)
        self.assertAlmostEqual(r.layers[0].traces[-2], 0)
        self.assertAlmostEqual(r.layers[0].traces[-1], 25.4, places=4)
        self.assertEqual(set(r.layers[0].tools), {UNKNOWN_TOOL})
        self.assertFalse(r.partial)

    def test_tessellation_cannot_overrun_preview_budget(self):
        with patch("station.gcode.MAX_PER_LAYER", 3):
            r = read(";LAYER_CHANGE\nG0X0Y0\nM83\nG1X1E1\nG2 I3 E2")
        self.assertEqual(r.segments, 1)
        self.assertEqual(len(r.layers[0].tools), 1)
        self.assertTrue(r.partial)


class MultiColourTests(unittest.TestCase):
    def test_estimated_layers_ignore_zhop_and_unretract(self):
        r = read("""
        M83
        G0X10Y0Z.2
        G1X20E1
        G1E-1
        G1Z.7
        G0X15
        G1E1
        G0Z.2
        G1X10E1
        G0Z.4
        G1X20E1
        """)
        self.assertTrue(r.inferred)
        self.assertEqual([layer.z for layer in r.layers], [0.2, 0.4])
        self.assertEqual([len(layer.tools) for layer in r.layers], [2, 1])

    def test_purge_before_markers_does_not_create_spurious_layers(self):
        for marker in (
            ";LAYER_CHANGE",
            ";LAYER:0",
            "SET_PRINT_STATS_INFO CURRENT_LAYER=1",
            "; layer 1, Z = 0.2",
            "; layer #1",
        ):
            r = read("G0X0Y0Z.2\nM83\nG1X123E3\n" + marker + "\nG0X10Y8Z.2\nG1X14E2")
            self.assertEqual(len(r.layers), 1, marker)
            self.assertFalse(r.inferred, marker)
            self.assertEqual(r.layers[0].number, 1)
            self.assertEqual(r.bounds, (10, 8, 14, 8))

    def test_mixed_slicer_markers_never_duplicate_a_layer(self):
        for header in (
            "; CHANGE_LAYER\n; layer num/total_layer_count: {}/2",
            "; layer num/total_layer_count: {}/2\n; CHANGE_LAYER",
        ):
            r = read(header.format(1) + "\nG0X1Y2\nG1X2E1\n" + header.format(2) + "\nG1X3E2")
            self.assertEqual(r.layer_count, 2)
            self.assertEqual([layer.number for layer in r.layers], [1, 2])

    def test_double_tool_layer_and_sanitised_slicer_colours(self):
        r = read("""
        ; generated by Snapmaker Orca 2
        ;LAYER_CHANGE
        M73 P12 R20
        T1
        G0 X0 Y1 Z0.2
        M83
        G1 X1 E1
        T3
        G1 X3 E1
        ; filament_colour = #CAD8E5;#123abc;untrusted;#ffcceeFF
        ; filament_type = PLA;PETG;PLA;PETG
        ; filament used [g] = 0, 2.46, 0, 1
        ; total filament used [g] = 3.46
        """)
        self.assertEqual(r.layers[0].tools, bytearray([1, 3]))
        self.assertEqual(r.colours, {0: "#CAD8E5", 1: "#123ABC", 3: "#FFCCEE"})
        self.assertEqual(r.materials[3], "PETG")
        self.assertEqual(r.layers[0].pct, 12)
        self.assertEqual(r.layers[0].left, 1200)
        self.assertEqual(r.weights, {1: 2.46, 3: 1.0})
        self.assertEqual(r.grams, 3.46)
        self.assertEqual(r.tool_names, "T1, T3")

    def test_native_bambu_header_and_change_layer(self):
        r = read("""
        ; BambuStudio 02.03.04
        ; model printing time: 23m 00s; total estimated time: 29m 43s
        ; total layer number: 1
        ; total filament weight [g] : 6.32
        ; gcode_flavor = marlin
        ; printer_model = Bambu Lab P2S
        ; CHANGE_LAYER
        ; Z_HEIGHT: 0.25
        T3
        G1 X1 Y2
        G1 X5 E1 (X90 E14)
        T65535
        """)
        self.assertEqual((r.slicer, r.dialect, r.grams), ("BambuStudio 02.03.04", "Marlin", 6.32))
        self.assertEqual(r.seconds, 1783)
        self.assertEqual(r.layers[0].z, 0.25)
        self.assertEqual(r.bounds, (1, 2, 5, 2))
        self.assertEqual(r.tool_names, "T3")

    def test_marlin_mode_reset_and_klipper_explicit_relative_extrusion(self):
        a = "\n;LAYER:0\nG0X0Y0\nM83\nG1X2E1\nG90\nG1X4E1\nG1X6E2"
        self.assertEqual(read(";FLAVOR:Marlin" + a).segments, 2)
        self.assertEqual(read(";gcode_flavor=klipper" + a).segments, 3)
