"""In-app activity and desktop alerts. Never notify the real operating system."""

import os
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from station.alerts import AlertOptions
from station.app import Main, application
from station.center import ActivityCenter
from station.devices import Device, Found, Wall
from station.settings import Store
from station.telemetry import Job


class ActivityUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.devices = [
            Device.found(Found("Klipper / Moonraker", f"10.2.3.{i}", 7125)) for i in range(1, 8)
        ]
        self.store.save(Wall(devices=self.devices, scan=False, lookup=False))
        for name, value in (
            ("station.monitor.Monitor.start", None),
            ("station.notification.supported", True),
            ("station.notification.QSystemTrayIcon", None),
        ):
            mock = patch(name)
            item = mock.start()
            if value is not None:
                item.return_value = value
            self.addCleanup(mock.stop)
        self.tray = item
        self.w = Main(store=self.store)
        self.w.timer.stop()
        self.w.show()
        self.app.processEvents()
        self.id = self.devices[-1].uid
        self.state = self.w.states[self.id]
        self.now = time.monotonic()
        self.advance("Printing")

    def advance(self, mode, seconds=1):
        self.now += seconds
        self.state.job = Job(mode, 30, "private-job-name.gcode")
        self.state.updated = self.now
        self.w.observe(self.now)

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_activity_targets_an_unseen_page_and_acknowledges(self):
        self.advance("Paused")
        self.assertEqual(self.w.page, 0)
        self.assertIn(self.id, self.w.activity.issues)
        self.assertIn("1", self.w.bell.text())
        self.tray.assert_not_called()

        def choose():
            dialog = QApplication.activeModalWidget()
            dialog.jump(self.id, "view")

        QTimer.singleShot(20, choose)
        self.w.show_activity()
        self.assertEqual(self.w.page, 1)
        self.assertEqual(self.w.zoom, self.id)
        self.assertEqual(self.w.tiles[0].state.d.uid, self.id)
        self.assertEqual(self.w.activity.count(), 0)
        self.assertIn("1", self.w.bell.text())
        self.advance("Printing")
        self.assertNotIn("1", self.w.bell.text())

    def test_session_history_filter_older_pages_clear_without_losing_issues(self):
        clock = datetime.now()
        for i in range(36):
            self.w.activity.record(self.devices[i % 2].uid, "started", self.now, clock)
        self.advance("Paused")
        dlg = ActivityCenter(self.w)
        dlg.show()
        dlg.select(1)
        self.assertEqual(dlg.listing.count(), dlg.PAGE)
        self.assertFalse(dlg.prev.isEnabled())
        self.assertTrue(dlg.next.isEnabled())
        dlg.next.click()
        self.assertEqual(dlg.page, 1)
        self.assertTrue(dlg.prev.isEnabled())
        anchor = dlg.anchor
        self.w.activity.record(self.id, "angle", self.now, clock)
        dlg.refresh()
        self.assertEqual(dlg.anchor, anchor)
        dlg.filter.setCurrentIndex(len(self.devices))
        self.assertEqual(dlg.page, 0)
        self.assertEqual(dlg.listing.count(), 3)
        with patch("station.center.confirm", return_value=True):
            dlg.clear.click()
        self.assertFalse(self.w.activity.events)
        self.assertIn(self.id, self.w.activity.issues)
        dlg.reject()

    def test_demo_quarantines_fake_changes_and_preserves_real_monitor(self):
        self.w.toggle_demo()
        self.w.observe(self.now)
        sample = self.w.samples[0]
        sample.job = Job("Complete")
        self.w.observe(self.now + 1)
        self.assertEqual(self.w.simulation.count(), 1)
        self.assertEqual(self.w.activity.count(), 0)
        dlg = ActivityCenter(self.w)
        dlg.select(2)
        self.assertFalse(dlg.enabled.isEnabled())
        self.assertTrue(dlg.save.isHidden())
        dlg.reject()
        self.advance("Paused")
        self.assertEqual(self.w.activity.count(), 1)
        self.w.toggle_demo()
        self.assertFalse(self.w.simulation.events)
        self.assertEqual(self.w.timeline.count(), 1)
        self.tray.assert_not_called()

    def test_opt_in_persists_and_delivers_only_controlled_copy(self):
        self.tray.assert_not_called()
        dlg = ActivityCenter(self.w)
        dlg.select(2)
        dlg.enabled.setChecked(True)
        dlg.reject()
        self.assertEqual(self.w.wall.alerts, AlertOptions())
        dlg = ActivityCenter(self.w)
        dlg.select(2)
        dlg.enabled.setChecked(True)
        dlg.save.click()
        self.assertEqual(self.store.load().alerts, AlertOptions(enabled=True))
        tray = self.tray.return_value
        tray.show.assert_called_once()
        self.advance("Complete")
        tray.showMessage.assert_not_called()
        self.advance("Complete", seconds=3)
        tray.showMessage.assert_called_once()
        title, message = tray.showMessage.call_args.args[:2]
        self.assertEqual(title, "PrintCam Station")
        self.assertIn("07", message)
        for word in (self.state.d.ip, self.state.d.name, "private", "gcode"):
            self.assertNotIn(word, message)
        self.w.set_alerts(AlertOptions())
        tray.hide.assert_called_once()
        self.advance("Error")
        self.advance("Error", seconds=6)
        tray.showMessage.assert_called_once()

    def test_unavailable_tray_and_forgetting_printer(self):
        with patch("station.notification.supported", return_value=False):
            dlg = ActivityCenter(self.w)
            dlg.select(2)
            self.assertFalse(dlg.enabled.isEnabled())
            self.assertTrue(dlg.save.isHidden())
            dlg.reject()
        self.w.set_alerts(AlertOptions(enabled=True))
        self.advance("Error")
        self.w.remove(self.id, confirmed=True)
        self.assertNotIn(self.id, self.w.activity.watches)
        self.assertFalse(self.w.activity.events)
        self.assertIsNone(self.w.desktop.pending.due)
