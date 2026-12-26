"""Direct-camera digital zoom and pan. No camera, printer or local settings needed."""

import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QPoint, QPointF, QSize, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest

from station import demo
from station.app import Main, application
from station.lens import MAX_ZOOM, Lens


class LensTests(unittest.TestCase):
    def test_scaling_about_the_pointer_then_drag_and_reset(self):
        canvas = QSize(640, 360)
        image = QSize(1920, 1080)
        anchor = QPointF(480, 144)
        lens = Lens()
        lens.scale(canvas, image, 2, anchor)
        bounds = lens.bounds(canvas, image)
        self.assertAlmostEqual((anchor.x() - bounds.x()) / bounds.width(), 0.75)
        self.assertAlmostEqual((anchor.y() - bounds.y()) / bounds.height(), 0.4)
        lens.pan(canvas, image, QPointF(-25, 40))
        after = lens.bounds(canvas, image)
        self.assertAlmostEqual(after.x(), bounds.x() - 25)
        self.assertAlmostEqual(after.y(), bounds.y() + 40)
        lens.scale(canvas, image, 0)
        self.assertEqual(lens, Lens())

    def test_full_frame_preserved_and_no_blank_space_introduced(self):
        lens = Lens()
        canvas = QSize(720, 500)
        for img in (QSize(1280, 720), QSize(480, 640), QSize(1024, 1024)):
            lens.scale(canvas, img, 0)
            bounds = lens.bounds(canvas, img)
            self.assertLessEqual(bounds.width(), 720.001)
            self.assertLessEqual(bounds.height(), 500.001)
            self.assertAlmostEqual(bounds.center().x(), 360)
            self.assertAlmostEqual(bounds.center().y(), 250)
            lens.scale(canvas, img, 50)
            self.assertEqual(lens.factor, MAX_ZOOM)
            for x in (-1, 1):
                for y in (-1, 1):
                    lens.pan(canvas, img, QPointF(1e5 * x, 1e5 * y))
                    crop = lens.bounds(canvas, img)
                    self.assertLessEqual(crop.left(), 0)
                    self.assertGreaterEqual(crop.right(), 720)
                    self.assertLessEqual(crop.top(), 0)
                    self.assertGreaterEqual(crop.bottom(), 500)


class CloseUpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.w = Main(offline=True, show_demo=True)
        self.w.timer.stop()
        self.w.resize(900, 660)
        self.w.show()
        self.w.activateWindow()
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_magnification_never_alters_shared_bytes_or_persists_on_wall(self):
        self.w.open_position(0)
        self.app.processEvents()
        tile = self.w.tiles[0]
        self.assertTrue(tile.zoom_tools.isVisible())
        picture = tile.state.picture
        cache_key = tile.view.pix.cacheKey()
        tile.bigger.click()
        self.assertEqual(tile.fit.text(), "1.25×")
        self.assertIs(tile.state.picture, picture)
        self.assertEqual(tile.view.pix.cacheKey(), cache_key)
        demo.update(self.w.samples, 37)
        self.w.tick()
        self.assertEqual(tile.view.lens.factor, 1.25)
        self.w.mini_wall()
        self.assertIs(self.w.mini.tiles[0].pix, tile.view.pix)
        self.w.leave()
        self.assertTrue(tile.zoom_tools.isHidden())
        self.assertEqual(tile.view.lens, Lens())
        self.assertFalse(tile.view.grab().isNull())

    def test_wheel_and_drag_while_magnified_do_not_leave_camera(self):
        self.w.open_position(0)
        self.app.processEvents()
        tile = self.w.tiles[0]
        v = tile.view
        pos = QPoint(v.width() // 2, v.height() // 2)
        event = QWheelEvent(
            QPointF(pos),
            QPointF(v.mapToGlobal(pos)),
            QPoint(),
            QPoint(0, 480),
            Qt.NoButton,
            Qt.NoModifier,
            Qt.ScrollUpdate,
            False,
        )
        self.app.sendEvent(v, event)
        self.assertGreater(v.lens.factor, 2)
        QTest.mousePress(v, Qt.LeftButton, pos=pos)
        QTest.mouseMove(v, pos + QPoint(80, 0))
        QTest.mouseRelease(v, Qt.LeftButton, pos=pos + QPoint(80, 0))
        self.assertLess(v.lens.x, 0.5)
        self.assertEqual(self.w.zoom, tile.state.d.uid)
        QTest.mouseDClick(v, Qt.LeftButton, pos=pos)
        self.assertEqual(v.lens.factor, 1)
        self.assertEqual(self.w.zoom, tile.state.d.uid)
        QTest.mouseClick(v, Qt.LeftButton, pos=pos)
        self.assertIsNone(self.w.zoom)

    def test_keys_and_resize(self):
        self.w.open_position(0)
        self.app.processEvents()
        v = self.w.tiles[0].view
        QTest.keyClick(v, Qt.Key_Equal)
        self.assertEqual(v.lens.factor, 1.25)
        QTest.keyClick(v, Qt.Key_Minus)
        self.assertEqual(v.lens.factor, 1)
        self.w.magnify_camera(32)
        self.w.resize(640, 475)
        self.app.processEvents()
        self.assertFalse(v.grab().isNull())
        self.assertEqual(v.lens.factor, 8)
        QTest.keyClick(v, Qt.Key_0)
        self.assertEqual(v.lens.factor, 1)
