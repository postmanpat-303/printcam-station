"""Verify live data reduction, chart continuity and support copy redaction."""

import os
import unittest
from dataclasses import replace
from datetime import datetime
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from station import telemetry as tm
from station.activity import Sample
from station.app import Main, application
from station.details import Details
from station.devices import Device, Found
from station.diagnostics import advice, checks, duration, eta, sanitized_report, temp
from station.monitor import Picture
from station.state import State
from station.trends import segments, visible
from tests.test_station import report

SNAP = Device.found(Found("Snapmaker U1", "10.0.0.25"))
MOON = Device.found(Found("Klipper / Moonraker", "10.0.0.26"))


class InsightTests(unittest.TestCase):
    def test_multi_heater_and_optional_klipper_fields(self):
        body = report()
        stats = body["result"]["status"]
        stats["extruder"]["target"] = 0
        stats["extruder1"] = {"temperature": 32.1, "target": 0}
        stats["extruder2"] = {"temperature": 81, "target": 90}
        stats["extruder3"]["target"] = 240
        stats["heater_bed"]["target"] = 60
        stats["gcode_move"] = {"speed_factor": 1.1, "extrude_factor": 0.985}
        stats["fan"] = {"speed": 0.45}
        stats["print_stats"]["filament_used"] = 5522.8
        data = tm.moon(body)
        self.assertEqual((data.nozzle_target, data.bed_target, data.tool), (240, 60, 4))
        self.assertEqual([x.number for x in data.heaters], [1, 2, 3, 4])
        self.assertEqual([x.actual for x in data.heaters], [18, 32.1, 81, 235.5])
        self.assertEqual(
            (data.speed_factor, data.flow_factor, data.fan, data.filament_mm), (110, 98.5, 45, 5522.8)
        )
        for key in (
            "fan",
            "gcode_move",
            "toolhead",
            "extruder3",
            "extruder",
            "heater_bed",
            "display_status",
        ):
            stats[key] = ["invalid"]
        stats["print_stats"]["info"] = "invalid"
        data = tm.moon(body)
        self.assertEqual(data.state, "Printing")
        self.assertIsNone(data.nozzle_target)
        self.assertIsNone(data.fan)
        self.assertEqual(data.pct, 12)

    def test_octo_heaters_honor_absent_bed_and_tool_order(self):
        data = tm.octo(
            {"state": "Printing"}, {"tool1": {"actual": 29}, "tool0": {"actual": 201, "target": 210}}
        )
        self.assertIsNone(data.bed)
        self.assertEqual(data.nozzle_target, 210)
        self.assertEqual(data.heaters, (tm.Heater(1, 201, 210), tm.Heater(2, 29, None)))
        self.assertEqual(temp(211.5, 215), "211.5 / 215 °C")
        self.assertEqual(temp(None, 200), "—")

    def test_elapsed_approximate_eta_and_day_change(self):
        clock = datetime(2026, 1, 1, 23, 58)
        job = tm.Job("Printing", 41, remaining=180)
        self.assertEqual(eta(job, 2, clock, 0), "Tomorrow 00:00")
        self.assertEqual(eta(job, 180, clock, 0), "")
        self.assertEqual(eta(replace(job, state="Paused"), 2, clock, 0), "")
        self.assertEqual(duration(67), "1m 07s")
        self.assertEqual(duration(3 * 3600 + 5 * 60), "3h 05m")
        self.assertEqual(duration(-0.04), "0s")

    def test_redaction_is_allowlisted_including_error_content(self):
        secret = "DO_NOT_INCLUDE"
        d = replace(
            MOON,
            name=secret,
            hint=secret,
            camera="http://10.2.3.4/" + secret,
            serial=secret,
            source=secret,
            prefix="/" + secret,
        )
        state = State(
            d,
            job=tm.Job(secret, 39, secret),
            camera_error=secret,
            status_error=secret,
            angles=((secret, secret),),
            locked=secret,
            camera_failures=4,
        )
        text = sanitized_report(state, 50)
        for word in (secret, d.ip, "10.2.3.4", d.uid):
            self.assertNotIn(word, text)
        self.assertIn("Klipper / Moonraker", text)
        self.assertIn("video 4", text)
        self.assertIn("manual", text)

    def test_stale_status_and_video_are_independent(self):
        state = State(
            SNAP, Picture(b"jpeg", 32, 30, 1), tm.Job("Printing"), 2, started=0, status_retry=36.5
        )
        image, data = checks(state, 34)
        self.assertEqual(image.status, "Live")
        self.assertEqual(data.status, "Unavailable")
        self.assertIn("Retry in 3s", data.caption)
        self.assertIn("port", advice(state, 34))
        state.updated = 41
        state.camera_retry = 49
        image, data = checks(state, 42)
        self.assertEqual(data.status, "Receiving")
        self.assertEqual(image.status, "Stale")
        self.assertIn("Retry in 7s", image.caption)
        self.assertIn("new network", advice(state, 42, True))
        state.d = replace(MOON, camera_slot="f" * 64)
        state.camera_error = "unavailable"
        self.assertIn("Automatic", advice(state, 42))

    def test_series_break_at_missing_values_tool_changes_and_sleep(self):
        data = [
            Sample(0, 200, 60, tool=1),
            Sample(11, 202, 61, tool=1),
            Sample(22, 201, 60, tool=2),
            Sample(32, None, 61),
            Sample(43, 120, 56, tool=2),
            Sample(100, 20, 21, tool=2),
        ]
        self.assertEqual([len(s) for s in segments(data, "nozzle")], [2, 1, 1, 1])
        self.assertEqual([len(s) for s in segments(data, "bed")], [5, 1])
        self.assertEqual(visible(data, 100)[1:], (300, 250))
        self.assertEqual(visible(data, 1850)[0], [data[-1]])
        self.assertFalse(visible(data, 1950)[0])


class DetailWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.w = Main(offline=True, show_demo=True)
        self.w.show()
        self.w.timer.stop()
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_demo_graph_supports_time_inspection_without_export(self):
        dlg = Details(self.w, self.w.samples[0].d.uid)
        dlg.show()
        self.app.processEvents()
        self.assertTrue(dlg.copy.isHidden())
        self.assertTrue(dlg.temps.isVisible())
        self.assertEqual(dlg.scroll.horizontalScrollBar().maximum(), 0)
        self.assertIn("N4", dlg.tools.text())
        self.assertIn("ETA", dlg.timing.text())
        chart = dlg.chart
        self.assertGreater(len(chart.data), 45)
        QTest.keyClick(chart, Qt.Key_Home)
        self.assertEqual(chart.anchor, chart.data[0].at)
        QTest.keyClick(chart, Qt.Key_Right)
        self.assertEqual(chart.anchor, chart.data[1].at)
        self.assertIn("Nozzle 4", dlg.readout.whole)
        QTest.keyClick(chart, Qt.Key_End)
        self.assertEqual(chart.anchor, chart.data[-1].at)
        dlg.reject()

    def test_keyboard_opens_details_without_replacing_wall(self):
        tile = self.w.tiles[0]
        with patch.object(self.w, "show_details") as show:
            QTest.keyClick(tile.view, Qt.Key_D)
        show.assert_called_once_with(tile.state.d.uid)
        self.assertIsNone(self.w.zoom)
