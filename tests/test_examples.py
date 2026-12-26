"""Exercise the same layer controls in an offline station as for real prints."""

import os
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station import demo, examples
from station.app import Main, application
from station.gcode import Parser


class DemoLayers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.window = Main(offline=True, show_demo=True)
        self.window.timer.stop()
        self.window.show()
        self.app.processEvents()
        self.window.code_button.click()
        self.v = self.window.inspector

    def tearDown(self):
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def test_examples_are_layered_and_explicit_about_simulation(self):
        v = self.v
        self.assertEqual(v.plates.count(), len(demo.SCENES))
        for i, s in enumerate(self.window.samples):
            with self.subTest(scene=i):
                v.select_plate(i)
                self.assertEqual(v.origin.text(), "DEMO")
                self.assertEqual(v.palette_mode.currentText(), "Demo colours")
                self.assertTrue(v.profile.isHidden())
                self.assertFalse(v.view.path.isEmpty())
                self.assertEqual(v.report.layer_count, s.job.layers)
                self.assertTrue(v.follow.isChecked())
                self.assertEqual(v.position.value(), s.job.layer)
                self.assertEqual(v.match[0], s.d)
                v.go_to(s.job.layers)
                self.assertFalse(v.view.path.isEmpty())
                self.assertFalse(v.follow.isChecked())
                self.assertIn("Simulated", v.notes.text())
                self.assertIsNone(v.filename)
                self.assertIsNone(v.remote)
                drawn = v.report.segments
                examples.draw(v.report, i, s.job.layers - 1)
                self.assertEqual(v.report.segments, drawn)

    def test_demo_follow_scrub_and_play_are_independent(self):
        v = self.v
        demo.update(self.window.samples, 36)
        v.find_match()
        layer = self.window.samples[0].job.layer
        self.assertEqual(v.position.value(), layer)
        v.shift(-2)
        v.find_match()
        self.assertEqual(v.position.value(), layer - 2)
        v.follow.click()
        self.assertEqual(v.position.value(), layer)
        v.play.click()
        self.assertFalse(v.follow.isChecked())
        v.advance()
        self.assertEqual(v.position.value(), layer + 1)
        v.follow.click()
        self.assertFalse(v.anim.isActive())
        self.assertEqual(v.position.value(), layer)
        v.close()
        self.assertIsNone(v.match)
        self.assertIsNone(v.example)
        self.assertFalse(v.timer.isActive())

    def test_file_cannot_follow_a_real_machine_inside_demo(self):
        v = self.v
        sample = self.window.samples[0]
        self.window.states[sample.d.uid] = sample
        self.addCleanup(self.window.states.clear)
        with patch("station.inspector.threading.Thread") as thread:
            v.open_file(sample.job.name)
            thread.return_value.start.assert_called_once()
        parser = Parser(sample.job.name)
        parser.line("SET_PRINT_STATS_INFO TOTAL_LAYER=456 CURRENT_LAYER=1")
        parser.line("M83")
        parser.line("G0 X1 Y2")
        parser.line("G1 X3 Y4 E.03")
        report = parser.result()
        report.layers[0].number = sample.job.layer
        v.out.put(report)
        v.tick()
        self.assertIn(sample.job.layer, v.by_number)
        self.assertEqual(v.origin.text(), "LOCAL FILE")
        self.assertEqual(v.palette_mode.itemText(1), "Slicer colours")
        self.assertIsNone(v.match)
        self.assertIsNone(v.example)
        self.assertTrue(v.follow.isHidden())
        self.assertTrue(v.plates.isHidden())

    def test_demo_activity_explains_the_paused_tile_without_alerts(self):
        events = list(self.window.simulation.events)
        self.assertEqual(events[0].kind, "paused")
        self.assertEqual(events[0].uid, self.window.samples[2].d.uid)
        self.assertTrue(all(not e.notify for e in events))
        self.assertEqual([e.kind for e in events[:3]], ["paused", "camera_back", "camera_lost"])
        self.assertEqual(events, sorted(events, key=lambda e: e.when, reverse=True))
        self.assertFalse(self.window.activity.events)
        self.assertIsNone(self.window.desktop.tray)

    def test_selected_camera_opens_its_example(self):
        uid = self.window.samples[3].d.uid
        self.window.toggle(uid)
        self.window.preview_code()
        self.assertEqual(self.v.example, 3)
        self.assertEqual(self.v.report.filename, demo.SCENES[3][1])
        self.window.preview_code(self.window.samples[1].d.uid)
        self.assertEqual(self.v.example, 1)
