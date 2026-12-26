"""Qt tests for plate selection, non-blocking loading and local-only follow."""

import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QMimeData, QUrl
from PySide6.QtTest import QTest

from station.app import Main, application
from station.inspector import Inspector, dropped
from tests.test_bgcode import PACKED, fixture
from tests.test_capture import D, sample
from tests.test_printfile import G1, G2, project


class InspectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = project(self.root / "fixture.gcode.3mf", [(11, G1), (2, G2), (3, b"GCDE\x00")])
        self.w = Main(offline=True)
        self.v = Inspector(self.w)
        self.v.show()

    def tearDown(self):
        self.v.close()
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def finish(self):
        deadline = time.monotonic() + 6
        while self.v.out and time.monotonic() < deadline:
            QTest.qWait(8)
        self.assertIsNone(self.v.out)
        self.assertFalse(self.v.abort.isVisible())

    def test_review_only_explicit_slice_model_without_automatic_lookup(self):
        path = self.root / "private.gcode"
        path.write_bytes(b"; printer_model = Snapmaker U1\n" + G1)
        with patch.object(self.w, "offline", False), patch.object(self.w, "find_model") as find:
            self.v.open_file(path)
            self.finish()
            self.assertTrue(self.v.profile.isVisible())
            find.assert_not_called()
            self.v.profile.click()
            find.assert_called_once_with("Snapmaker U1", from_slice=True)
            self.v.open_file(self.file)
            self.assertFalse(self.v.profile.isVisible())
            self.finish()

    def test_binary_gcode_from_prusa_is_local_and_can_suggest_a_profile(self):
        path = self.root / "sample.bgcode"
        path.write_bytes(fixture(PACKED, codec=3, enc=2))
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(path))])
        self.assertEqual(Path(dropped(data)), path)
        with patch.object(self.w, "offline", False), patch.object(self.w, "find_model") as find:
            self.v.open_file(path)
            self.finish()
            self.assertTrue(self.v.report.document.binary)
            self.assertFalse(self.v.view.path.isEmpty())
            self.assertTrue(self.v.plates.isHidden())
            self.assertTrue(self.v.profile.isVisible())
            find.assert_not_called()
            self.v.profile.click()
            find.assert_called_once_with("Prusa MK4S", from_slice=True)

    def test_select_switch_invalid_and_recover_within_project(self):
        self.v.open_file(self.file)
        self.finish()
        self.assertEqual(self.v.report.document.selected, 2)
        self.assertTrue(self.v.plates.isVisible())
        self.assertEqual(self.v.plates.count(), 3)
        self.assertTrue(self.v.slider.isEnabled())
        self.v.shift(1)
        self.assertIn("Layer 2", self.v.mark.whole)
        self.v.select_plate(1)
        self.finish()
        self.assertIsNone(self.v.report)
        self.assertIn("Binary", self.v.view.empty)
        self.assertTrue(self.v.plates.isVisible())
        self.v.select_plate(2)
        self.finish()
        self.assertEqual(self.v.report.document.selected, 11)
        self.assertFalse(self.v.slider.isEnabled())
        self.assertFalse(self.v.view.path.isEmpty())
        self.assertEqual(self.v.plates.currentText(), "Plate 11")

    def test_old_worker_cannot_overwrite_newer_report(self):
        path = self.root / "a.gcode"
        path.write_bytes(G1)
        self.v.open_file(self.file)
        old = self.v.out
        stop = self.v.cancel
        self.v.open_file(path)
        old.put("stale error")
        self.finish()
        self.assertTrue(stop.is_set())
        self.assertFalse(self.v.plates.isVisible())
        self.assertEqual(self.v.report.filename, path.name)
        self.assertFalse(self.v.view.path.isEmpty())
        with patch("station.inspector.threading.Thread"):
            self.v.open_file(self.file)
            self.v.abort.click()
            self.assertTrue(self.v.cancel.is_set())
            self.assertFalse(self.v.timer.isActive())
            self.assertIsNone(self.v.out)
            self.assertIsNone(self.v.report)
            self.assertTrue(self.v.view.path.isEmpty())

    def test_local_drop_does_not_accept_remote_or_multiple_files(self):
        mime = QMimeData()
        local = QUrl.fromLocalFile(str(self.file))
        mime.setUrls([local])
        self.assertEqual(Path(dropped(mime)), self.file)
        for urls in (
            [QUrl("https://example.org/a.gcode")],
            [QUrl("file://remote/a.gcode")],
            [QUrl.fromLocalFile(str(self.root / "v.zip"))],
            [local, local],
        ):
            mime.setUrls(urls)
            self.assertFalse(dropped(mime))

    def test_archive_collision_does_not_enable_layer_follow(self):
        self.v.open_file(self.file)
        self.finish()
        state = sample(time.monotonic(), layer=2)
        state.job = replace(state.job, name=self.file.name, layers=2)
        self.w.states[D.uid] = state
        self.v.find_match()
        self.assertIsNone(self.v.match)
        self.assertFalse(self.v.follow.isVisible())

    def test_plain_file_follow_requires_a_unique_current_report(self):
        path = self.root / "example.gcode"
        path.write_bytes(G2)
        state = sample(time.monotonic(), layer=2)
        state.job = replace(state.job, name=path.name, layers=2)
        self.w.states[D.uid] = state
        self.v.open_file(path)
        self.finish()
        self.assertTrue(self.v.follow.isVisible())
        self.v.follow.click()
        self.assertEqual(self.v.slider.value(), 1)
        self.w.states["other"] = replace(state, d=replace(D, uid="other"))
        self.v.find_match()
        self.assertFalse(self.v.follow.isChecked())
        self.assertIsNone(self.v.match)
        self.w.states.pop("other")
        state.status_error = "Lost"
        self.v.find_match()
        self.assertIsNone(self.v.match)

    def test_tools_layers_zoom_context_and_playback(self):
        path = self.root / "multicolour.gcode"
        path.write_text(
            ";filament_colour=#112233;#992233\n;LAYER_CHANGE\nT0\nG0X0Y0\nM83\nG1X30E1\nT1\nG1Y30E1\n;LAYER_CHANGE\nG2I-15J0E2\n",
            encoding="utf-8",
        )
        self.v.open_file(path)
        self.finish()
        self.assertTrue(self.v.toolbar.isVisible())
        self.assertTrue(self.v.tool.isVisible())
        self.assertEqual(self.v.tool.count(), 3)
        self.assertEqual(sorted(self.v.view.strokes), [0, 1])
        self.v.palette_mode.setCurrentIndex(1)
        self.assertEqual(self.v.view.colour(0), "#112233")
        self.v.tool.setCurrentIndex(2)
        self.assertEqual(self.v.view.only, 1)
        self.v.view.magnify(40)
        self.assertEqual(self.v.view.zoom, 32)
        self.v.context.setChecked(True)
        self.v.play.click()
        self.assertTrue(self.v.anim.isActive())
        self.v.advance()
        self.assertFalse(self.v.anim.isActive())
        self.assertEqual(self.v.position.value(), 2)
        self.assertTrue(self.v.view.ghost)
        self.assertFalse(self.v.view.grab().isNull())
        self.v.view.fit()
        self.assertEqual(self.v.view.zoom, 1)
        self.assertTrue(self.v.view.pan.isNull())
        self.v.play.click()
        self.assertEqual(self.v.position.value(), 1)
        self.v.position.setValue(2)
        self.assertFalse(self.v.anim.isActive())
        self.v.close()
        self.assertFalse(self.v.view.strokes or self.v.view.ghost)
        self.assertIsNone(self.v.report)

    def test_unmarked_file_never_suggests_unverified_live_follow(self):
        path = self.root / "estimated.gcode"
        path.write_text("G0X0Y0Z.2\nG1X2E1\nG0Z.4\nG1Y4E2", encoding="utf-8")
        state = sample(time.monotonic(), layer=2)
        state.job = replace(state.job, name=path.name, layers=2)
        self.w.states[D.uid] = state
        self.v.open_file(path)
        self.finish()
        self.assertIn("Estimated layer", self.v.mark.whole)
        self.assertFalse(self.v.follow.isVisible())
