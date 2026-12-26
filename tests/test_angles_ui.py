"""Switch real Qt widgets between simulated views with no network or user preferences."""

import os
import tempfile
import time
import unittest
from dataclasses import replace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QMenu

from station.app import Main, application
from station.check import Check
from station.devices import Found, Wall
from station.monitor import Picture
from station.settings import Store
from station.telemetry import Job
from station.webcams import angles
from tests.test_webcams import BASE, DATA, MOON, jpeg

VIEWS = tuple((v.slot, v.name) for v in angles(DATA, MOON, BASE))


def frame():
    t = time.monotonic()
    return Picture(jpeg(), t, t, 1)


class AngleWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.store.save(Wall(devices=[MOON], lookup=False, scan=False))
        mock = patch("station.monitor.Monitor.start")
        mock.start()
        self.addCleanup(mock.stop)
        self.w = Main(store=self.store)
        self.w.show()
        self.app.processEvents()
        self.uid = MOON.uid

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_select_angle_in_setup_expires_and_retries(self):
        dialog = Check(self.w, MOON, "")
        dialog.show()
        self.assertTrue(dialog.angles.isHidden())
        first = dialog.worker
        first.post(angles=VIEWS, active_slot=VIEWS[0][0], picture=frame())
        dialog.refresh()
        self.assertFalse(dialog.angles.isHidden())
        self.assertEqual(dialog.source.itemText(0), "Automatic · Front")
        self.assertTrue(dialog.use.isEnabled())
        dialog.source.setCurrentIndex(2)
        dialog.source.activated.emit(2)
        self.assertTrue(first.done.is_set())
        self.assertIsNone(dialog.state.picture)
        self.assertFalse(dialog.use.isEnabled())
        self.assertEqual(dialog.device.camera_slot, VIEWS[1][0])
        dialog.worker.post(angles=VIEWS[:1])
        dialog.began -= 16
        dialog.refresh()
        self.assertIn("unavailable", dialog.source.currentText())
        self.assertFalse(dialog.repeat.isHidden())
        self.assertTrue(dialog.worker.done.is_set())
        dialog.select_angle(0)
        self.assertEqual(dialog.device.camera_slot, "")
        self.assertFalse(dialog.worker.done.is_set())
        dialog.worker.post(
            angles=VIEWS,
            active_slot=VIEWS[0][0],
            picture=frame(),
            job=Job("Printing", 46),
            updated=time.monotonic(),
        )
        dialog.refresh()
        self.assertTrue(dialog.use.isEnabled())
        dialog.accept()
        self.assertTrue(dialog.worker.done.is_set())
        self.assertEqual(self.store.load().devices[0].camera_slot, "")

    def test_wall_switch_discards_old_frame_and_retains_original_report_time(self):
        w = self.w
        worker = w.workers[self.uid]
        job = Job("Printing", 49)
        t = time.monotonic() - 3.5
        worker.post(angles=VIEWS, active_slot=VIEWS[0][0], picture=frame(), job=job, updated=t)
        w.tick()
        tile = w.tiles[0]
        self.assertIsNotNone(tile.view.pix)
        self.assertFalse(tile.angle_button.isHidden())
        menu = QMenu(w)
        tile.populate_angles(menu)
        self.assertEqual([a.isChecked() for a in menu.actions()], [True, False, False])
        w.set_angle(self.uid, "z" * 64)
        self.assertIs(worker, w.workers[self.uid])
        menu.actions()[2].trigger()
        self.assertTrue(worker.done.is_set())
        self.assertIsNone(tile.view.pix)
        self.assertIsNone(tile.view.last_jpg)
        state = w.states[self.uid]
        self.assertIsNone(state.picture)
        self.assertEqual(state.updated, t)
        self.assertIs(state.job, job)
        self.assertEqual(state.d.camera_slot, VIEWS[1][0])
        self.assertEqual(self.store.load().devices[0].camera_slot, VIEWS[1][0])
        worker.post(picture=frame())
        w.tick()
        self.assertIsNone(state.picture)
        w.set_angle(self.uid, "")
        self.assertFalse(self.store.load().devices[0].camera_slot)

    def test_hidden_tile_releases_image_and_visible_tile_is_reused(self):
        w = self.w
        w.on_discovery(Found("Snapmaker U1", "10.0.0.4", 80))
        for worker in w.workers.values():
            worker.post(picture=frame())
        w.tick()
        first, second = w.tiles
        self.assertTrue(first.view.pix and second.view.pix)
        w.toggle(self.uid)
        self.assertIs(w.tiles[0], first)
        self.assertTrue(first.view.pix)
        self.assertIsNone(second.view.pix)
        self.assertIsNone(second.view.last_jpg)
        w.toggle(None)
        self.assertIs(w.tiles[0], first)
        self.assertIsNot(w.tiles[1], second)
        self.assertTrue(w.tiles[1].view.pix)

    def test_duplicate_rejected_before_credentials_change(self):
        d = replace(MOON, uid="a" * 32)
        with patch.object(self.store.vault, "keep") as keep:
            self.w.keep(d, "example", True)
            keep.assert_not_called()
        self.assertEqual(len(self.w.wall.devices), 1)
