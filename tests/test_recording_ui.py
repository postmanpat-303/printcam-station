"""Exercise the actual capture buttons with temporary storage and synthetic JPEGs."""

import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import av

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station.app import Main, application
from station.capture import Plan
from station.devices import Wall
from station.recording import CaptureDialog
from station.settings import Store
from tests.test_capture import D, sample


class RecordingUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        store = Store(tmp.name)
        store.save(Wall(devices=[D], scan=False, lookup=False))
        self.enterContext(patch("station.monitor.Monitor.start"))
        self.w = Main(store=store)
        self.w.timer.stop()
        self.w.show()
        self.fill()
        self.media = self.w.media
        self.choose = self.enterContext(patch.object(self.media, "choose", return_value=self.folder))
        self.dialog = CaptureDialog(self.w, D.uid)
        self.dialog.show()
        self.app.processEvents()

    def fill(self, **kw):
        state = self.w.states[D.uid]
        temp = sample(time.monotonic(), **kw)
        state.update(vars(temp))
        self.w.tick()

    def tearDown(self):
        self.dialog.reject()
        for rec in self.media.live.values():
            rec.finish()
            self.assertTrue(rec.done.wait(7))
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def start(self):
        self.dialog.go.click()
        self.assertIn(D.uid, self.media.live)
        return self.media.live[D.uid]

    def finish(self, rec):
        self.assertTrue(rec.done.wait(7))
        self.w.tick()
        self.dialog.refresh()
        self.assertFalse(self.w.rec_button.isVisible())
        self.assertFalse(rec.result.error, rec.result)
        self.assertFalse(self.media.live)
        self.assertFalse(self.media.targets)
        with av.open(str(rec.result.path)) as movie:
            self.assertEqual(len(list(movie.decode(video=0))), rec.frames)

    def test_controls_finish_and_decode(self):
        self.dialog.every.setCurrentIndex(self.dialog.every.findData(0))
        rec = self.start()
        self.assertEqual(rec.plan.interval, 0)
        self.assertTrue(self.w.rec_button.isVisible())
        self.assertTrue(self.dialog.stop.isVisible())
        self.assertFalse(self.dialog.speed.isEnabled())
        self.dialog.save.click()
        path = self.media.last[D.uid].path
        self.assertTrue(path.is_file())
        self.assertEqual(path.read_bytes(), self.w.states[D.uid].picture.jpeg)
        self.assertNotIn(D.name, path.name)
        self.fill(layer=4)
        self.dialog.stop.click()
        self.finish(rec)
        self.assertEqual(rec.frames, 2)
        self.assertTrue(self.dialog.folder.isVisible())
        self.assertIn("saved", self.dialog.saved.whole)

    def test_demo_cannot_initiate_or_feed_a_recording(self):
        self.dialog.reject()
        self.w.toggle_demo()
        self.assertFalse(self.media.start(D.uid, self.folder, Plan()))
        self.media.photo(D.uid)
        self.choose.assert_not_called()
        self.w.toggle_demo()
        self.assertTrue(self.media.start(D.uid, self.folder, Plan(interval=0)))
        self.w.toggle_demo()
        rec = self.media.live[D.uid]
        self.fill(layer=4)
        self.assertIn(D.uid, self.media.live)
        self.media.stop(D.uid, "Finished")
        self.finish(rec)
        self.assertEqual(rec.frames, 2)

    def test_cancel_folder_and_stale_feed_never_write(self):
        self.choose.return_value = None
        self.dialog.save.click()
        self.dialog.go.click()
        self.assertFalse(self.media.live)
        self.choose.reset_mock()
        self.w.states[D.uid].camera_error = "Lost"
        self.dialog.refresh()
        self.dialog.save.click()
        self.dialog.go.click()
        self.choose.assert_not_called()
        self.assertFalse(list(self.folder.glob("PrintCam-*")))

    def test_idle_only_ends_an_active_print(self):
        self.fill(name="Idle")
        rec = self.start()
        self.fill(name="Idle")
        self.assertFalse(rec.stopping.is_set())
        self.fill()
        self.fill(name="Idle")
        self.finish(rec)
        self.assertEqual(rec.result.message, "Print ended")

    def test_different_camera_cannot_inherit_the_previous_video(self):
        rec = self.start()
        self.w.keep(replace(D, ip="10.1.1.62"), "", False)
        self.finish(rec)
        self.assertNotIn(D.uid, self.media.last)
        self.assertTrue(rec.result.path.is_file())

    def test_remove_stops_and_does_not_restore_history(self):
        rec = self.start()
        self.w.remove(D.uid, confirmed=True)
        self.finish(rec)
        self.assertNotIn(D.uid, self.media.last)
        self.assertNotIn(D.uid, self.w.states)

    def test_close_finishes_the_mp4(self):
        rec = self.start()
        self.dialog.reject()
        self.w.close()
        self.assertTrue(rec.done.wait(7))
        if self.w.isVisible():
            self.w.close()
        self.assertFalse(self.w.isVisible())
        self.assertFalse(rec.result.error)
        with av.open(str(rec.result.path)) as movie:
            self.assertEqual(len(list(movie.decode(video=0))), 1)
