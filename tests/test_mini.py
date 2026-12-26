"""The compact window uses the existing monitor state and follows the station lifetime."""

import os
import tempfile
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from station import demo
from station.app import Main, application
from station.devices import Device, Found, Wall
from station.mini import describe
from station.settings import Store
from station.themes import THEMES


class MiniTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(tmp.name)
        devices = [Device.found(Found("Snapmaker U1", f"10.4.3.{i + 1}", 80)) for i in range(10)]
        store.save(Wall(devices=devices, scan=False, lookup=False))
        self.start = self.enterContext(patch("station.monitor.Monitor.start"))
        self.w = Main(store=store)
        self.w.timer.stop()
        self.w.show()
        self.w.activateWindow()
        samples = demo.make()
        demo.update(samples, 0)
        for i, current in enumerate(self.w.current):
            sample = samples[i % 4]
            current.job = sample.job
            current.updated = sample.updated
            current.picture = sample.picture
        self.w.tick()
        self.app.processEvents()
        self.ids = [d.uid for d in devices]
        self.start.reset_mock()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()
        self.start.assert_not_called()

    def test_existing_decoded_images_and_no_job_names(self):
        self.w.mini_wall()
        m = self.w.mini
        self.app.processEvents()
        for tile, source in zip(m.tiles, self.w.tiles, strict=True):
            self.assertIs(tile.picture, source.state.picture)
            self.assertIsNotNone(tile.pix)
            self.assertIs(tile.pix, source.view.pix)
            self.assertEqual(tile.caption.badge, "Live")
            self.assertNotIn(source.state.job.name, tile.toolTip() + tile.accessibleName())
        self.w.showMinimized()
        self.app.processEvents()
        self.assertTrue(m.isVisible())
        self.assertTrue(m.windowFlags() & Qt.WindowStaysOnTopHint)
        m.top.click()
        self.assertFalse(m.windowFlags() & Qt.WindowStaysOnTopHint)
        self.assertTrue(m.isVisible())
        self.w.apply_theme(THEMES["Synthwave"])
        m.resize(335, 219)
        self.app.processEvents()
        self.assertTrue(all(t.width() > 120 and t.height() > 64 for t in m.tiles))

    def test_grid_wrap_and_navigation_does_not_change_main_page_until_requested(self):
        self.w.mini_wall()
        m = self.w.mini
        m.move_by(-1)
        self.app.processEvents()
        self.assertEqual(m.position.text(), "3 / 3")
        self.assertFalse(m.tiles[2].isVisible())
        self.assertIsNone(m.tiles[2].picture)
        self.assertEqual(m.tiles[1].caption.uid, self.ids[-1])
        m.tiles[1].click()
        self.assertEqual(m.focus, self.ids[-1])
        m.move_by(1)
        self.assertEqual(m.focus, self.ids[0])
        m.move_by(-2)
        self.assertEqual(m.focus, self.ids[8])
        self.assertEqual(self.w.page, 0)
        m.leave()
        self.assertFalse(m.focus)
        self.assertEqual(m.page, 2)
        m.tiles[0].click()
        m.open_station()
        self.assertIsNone(self.w.mini)
        self.assertEqual(self.w.zoom, self.ids[8])

    def test_disappearing_camera_does_not_leave_picture_and_close_frees_refs(self):
        self.w.mini_wall(self.ids[2])
        m = self.w.mini
        self.w.wall.devices.pop(2)
        m.refresh(time.monotonic(), True)
        self.assertFalse(m.focus)
        self.assertNotIn(self.ids[2], [t.caption.uid for t in m.tiles])
        self.w.wall.devices.clear()
        m.refresh(time.monotonic(), True)
        self.assertIsNone(self.w.mini)
        self.assertTrue(all(not t.pix and not t.picture for t in m.tiles))

    def test_stale_feed_and_progress_independent_and_no_mirrors(self):
        now = time.monotonic()
        s = self.w.current[0]
        s.status_error = "Waiting"
        original = describe(s, now, False, True)
        self.assertEqual(
            (original.state, original.percent, original.badge, original.recording),
            ("Status unavailable", None, "Live", True),
        )
        s.status_error = ""
        s.camera_error = "Stopped"
        stale = describe(s, now, False, False)
        self.assertEqual((stale.badge, stale.state), ("Stale", "Printing"))
        s.d = replace(s.d, model="Anycubic Slicer Next", adapter="mirror", source="test")
        s.job = None
        self.w.mini_wall()
        self.assertIsNone(self.w.mini.tiles[0].pix)
        self.assertEqual(self.w.mini.tiles[0].caption.state, "Slicer view")
        self.assertFalse(self.w.mini.tiles[0].caption.badge)

    def test_demo_and_real_frames_do_not_cross_and_cleanup_on_close(self):
        self.w.mini_wall()
        self.w.toggle_demo()
        self.assertIsNone(self.w.mini)
        self.w.mini_wall()
        m = self.w.mini
        self.assertTrue(all(t.pix and t.caption.badge == "Demo" for t in m.tiles))
        self.w.toggle_demo()
        self.assertIsNone(self.w.mini)
        self.w.mini_wall()
        self.w.close()
        self.assertIsNone(self.w.mini)

    def test_shortcut_reuses_single_window(self):
        QTest.keyClick(self.w, Qt.Key_M, Qt.ControlModifier | Qt.ShiftModifier)
        self.app.processEvents()
        m = self.w.mini
        self.assertIsNotNone(m)
        self.w.mini_wall(self.ids[4])
        self.assertIs(self.w.mini, m)
        self.assertEqual(m.focus, self.ids[4])
        m.close()
        self.assertIsNone(self.w.mini)
