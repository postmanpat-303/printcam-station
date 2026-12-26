"""Camera order, keyboard viewing, discovery and monitor identity under real Qt."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from station.app import Main, application
from station.devices import Device, Found, Wall
from station.layout import Arrange, Shortcuts
from station.settings import Store


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.original = [Device.found(Found("Snapmaker U1", f"10.4.3.{i + 1}", 80)) for i in range(10)]
        self.store.save(Wall(devices=list(self.original), scan=False, lookup=False))
        self.start = self.enterContext(patch("station.monitor.Monitor.start"))
        self.w = Main(store=self.store)
        self.w.timer.stop()
        self.w.resize(1280, 900)
        self.w.show()
        self.w.activateWindow()
        self.app.processEvents()
        self.ids = [d.uid for d in self.original]
        self.start.reset_mock()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def press(self, key, mods=Qt.NoModifier):
        QTest.keyClick(QApplication.focusWidget() or self.w, key, mods)
        self.app.processEvents()

    def test_numeric_keys_enlarge_and_arrows_step_through_pages(self):
        self.press(Qt.Key_4)
        self.assertEqual(self.w.zoom, self.ids[3])
        self.assertEqual(self.w.pager.text(), "4 / 10")
        self.press(Qt.Key_Right)
        self.assertEqual(self.w.zoom, self.ids[4])
        self.assertEqual(self.w.page, 1)
        self.press(Qt.Key_Escape)
        self.assertIsNone(self.w.zoom)
        self.assertEqual(self.w.tiles[0].state.d.uid, self.ids[4])
        self.assertTrue(self.w.tiles[0].view.hasFocus())
        self.press(Qt.Key_Space)
        self.assertEqual(self.w.zoom, self.ids[4])
        self.w.nxt.click()
        self.assertEqual(self.w.zoom, self.ids[5])
        self.w.open_position(3)
        self.assertEqual(self.w.zoom, self.ids[7])
        self.w.resize(690, 500)
        self.w.tick()
        self.assertEqual(self.w.page, 3)
        self.w.back.click()
        self.assertEqual(self.w.tiles[1].state.d.uid, self.ids[7])
        self.assertFalse(self.w.zoom)
        self.start.assert_not_called()

    def test_arrow_wrap_and_timer_grace_after_inspection(self):
        self.w.focus_camera(self.ids[0])
        self.w.prev.click()
        self.assertEqual(self.w.zoom, self.ids[-1])
        self.w.cycle(15)
        self.w.next_page = 0
        self.w.tick()
        self.assertEqual(self.w.zoom, self.ids[-1])
        self.w.leave()
        self.assertGreater(self.w.next_page, time.monotonic() + 10)
        self.assertEqual(self.w.page, 2)
        self.w.open_position(3)
        self.assertFalse(self.w.zoom)
        self.w.nxt.click()
        self.assertEqual(self.w.page, 0)
        self.start.assert_not_called()

    def test_cycle_is_saved_and_demo_has_its_own_page_settings(self):
        self.w.change_page(1)
        self.w.cycle(30)
        self.w.toggle_demo()
        self.assertEqual(self.w.page, 0)
        self.assertEqual(self.w.layout_options.cycle_seconds, 0)
        self.w.select_layout(9)
        self.w.cycle(60)
        self.assertEqual(self.store.load().capacity, 4)
        self.assertEqual(self.store.load().cycle_seconds, 30)
        self.w.toggle_demo()
        self.assertEqual(self.w.page, 1)
        self.assertEqual(self.w.capacity, 4)
        self.assertEqual(self.w.layout_options.cycle_seconds, 30)
        self.assertGreater(self.w.next_page, time.monotonic() + 29)
        self.w.next_page = 0
        self.w.tick()
        self.assertEqual(self.w.page, 2)
        self.w.cycle(0)
        self.assertEqual(self.store.load().cycle_seconds, 0)
        self.w.next_page = 0
        self.w.tick()
        self.assertEqual(self.w.page, 2)

    def test_resizing_keeps_original_camera_in_view(self):
        self.w.change_page(-1)
        self.assertEqual(self.w.tiles[0].state.d.uid, self.ids[8])
        self.w.select_layout(6)
        self.assertEqual(self.w.page, 1)
        self.assertIn(self.ids[8], [t.state.d.uid for t in self.w.tiles])
        self.w.resize(740, 520)
        self.w.tick()
        self.assertIn(self.ids[6], [t.state.d.uid for t in self.w.tiles])
        self.w.toggle_demo()
        self.w.toggle_demo()
        self.assertEqual(self.w.page, 3)
        self.start.assert_not_called()

    def test_move_live_device_to_other_page_preserves_existing_monitors(self):
        workers = self.w.workers.copy()
        states = self.w.states.copy()

        def move():
            dlg = QApplication.activeModalWidget()
            dlg.last.click()
            dlg.up.click()
            dlg.accept()

        QTimer.singleShot(0, move)
        self.w.arrange(self.ids[0])
        self.assertEqual(self.w.page, 2)
        self.assertEqual(self.w.wall.devices[8].uid, self.ids[0])
        self.assertEqual(self.store.load().devices, self.w.wall.devices)
        self.assertEqual(self.w.tiles[0].number.text(), "09")
        for key in workers:
            self.assertIs(self.w.workers[key], workers[key])
            self.assertIs(self.w.states[key], states[key])
        self.start.assert_not_called()

    def test_drag_move_does_not_drop_late_discovery_or_restore_removed(self):
        dlg = Arrange(self.w)
        dlg.show()
        self.app.processEvents()
        self.assertTrue(dlg.items.model().moveRow(dlg.items.rootIndex(), 0, dlg.items.rootIndex(), 6))
        self.assertEqual(dlg.order()[5], self.ids[0])
        self.assertTrue(dlg.items.item(5).text().startswith("06"))
        self.w.on_discovery(Found("Snapmaker U1", "10.4.3.92", 80))
        newest = self.w.wall.devices[-1]
        self.w.remove(self.ids[1], confirmed=True)
        self.w.wall.reorder([*dlg.order(), self.ids[0]])
        self.assertEqual(len(self.w.wall.devices), 10)
        self.assertEqual(self.w.wall.devices[-1], newest)
        self.assertNotIn(self.original[1], self.w.wall.devices)
        self.assertEqual(self.w.wall.devices[4].uid, self.ids[0])
        dlg.reject()

    def test_cancel_and_demo_are_isolated(self):
        dlg = Arrange(self.w)
        dlg.last.click()
        dlg.reject()
        self.assertEqual(self.original, self.w.wall.devices)
        self.w.toggle_demo()
        self.w.arrange()
        self.w.open_position(0)
        self.w.change_page(-1)
        self.assertEqual(self.w.zoom, self.w.samples[-1].d.uid)
        self.assertEqual(self.original, self.w.wall.devices)
        keys = Shortcuts(self.w)
        keys.show()
        self.app.processEvents()
        self.assertEqual(keys.scroll.horizontalScrollBar().maximum(), 0)
        keys.reject()
