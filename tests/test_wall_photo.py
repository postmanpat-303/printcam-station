"""An explicitly saved wall JPEG contains only the previewed camera feeds."""

import io
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station.app import Main, application
from station.devices import Wall
from station.mosaic import Shot, WallPhoto, compose, encode, freeze
from station.settings import Store
from station.telemetry import Job
from station.themes import DEFAULT_THEME
from tests.test_capture import D, jpg, sample


class PhotoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_only_direct_fresh_cameras_and_local_progress_labels(self):
        stale = sample(10)
        state = sample(40)
        other = replace(state, job=Job("Private firmware text", 32.2, "Private path"))
        old = replace(state, updated=2)
        mirror = replace(state, d=replace(D, adapter="mirror"))
        repeated = replace(state, picture=replace(state.picture, changed=1))
        inputs = [stale, mirror, state, old, other, repeated]
        owner = SimpleNamespace(offline=False, demo=False, current=inputs)
        shots = freeze(owner, 42)
        self.assertEqual([s.number for s in shots], [3, 4, 5])
        self.assertEqual(shots[0].caption, "Printing   ·   Layer 3   ·   64%")
        self.assertFalse(shots[1].caption)
        self.assertFalse(shots[2].caption)
        self.assertNotIn("Private", repr(shots))
        self.assertNotIn("private", repr(shots))
        owner.demo = True
        self.assertFalse(freeze(owner, 42))
        owner.demo, owner.offline = False, True
        self.assertFalse(freeze(owner, 42))

    def test_photo_output_uses_full_frames_including_portrait(self):
        a = Shot(1, jpg("red", (80, 240)), "Printing", 50)
        b = Shot(2, jpg("blue", (160, 90)))
        image = compose([a, b], DEFAULT_THEME)
        self.assertEqual(image.width(), 1678)
        self.assertLess(image.pixelColor(130, 300).red(), 20)
        self.assertGreater(image.pixelColor(430, 300).red(), 240)
        self.assertGreater(image.pixelColor(1248, 300).blue(), 240)
        with Image.open(io.BytesIO(encode(image))) as decoded:
            self.assertEqual(decoded.format, "JPEG")
            self.assertFalse(decoded.getexif())
        self.assertNotEqual(image, compose([a, b], DEFAULT_THEME, False))
        self.assertRaises(ValueError, compose, [], DEFAULT_THEME)
        self.assertRaises(ValueError, compose, [a] * 10, DEFAULT_THEME)
        self.assertRaises(ValueError, compose, [Shot(1, b"")], DEFAULT_THEME)

    def test_sheet_exclusions_persist_across_groups_and_new_previews(self):
        with tempfile.TemporaryDirectory() as tmp, patch("station.monitor.Monitor.start"):
            store = Store(tmp)
            devices = [replace(D, uid=f"{n:032x}", ip=f"10.2.3.{n + 7}") for n in range(10)]
            store.save(Wall(devices=devices, scan=False, lookup=False))
            w = Main(store=store)
            for s in w.current:
                s.update(vars(sample(time.monotonic())))
            dlg = WallPhoto(w)
            dlg.show()
            try:
                self.assertEqual(dlg.pages.count(), 2)
                self.assertEqual(len(dlg.group()), 9)
                self.assertTrue(dlg.save.isEnabled())
                dlg.include[1].click()
                dlg.pages.setCurrentIndex(1)
                self.assertEqual(len(dlg.group()), 1)
                self.assertEqual(dlg.group()[0].number, 10)
                dlg.include[0].click()
                self.assertFalse(dlg.save.isEnabled())
                dlg.pages.setCurrentIndex(0)
                self.assertFalse(dlg.include[1].isChecked())
                w.current[0].camera_error = "Lost"
                dlg.again.click()
                self.assertEqual(dlg.group()[0].number, 2)
                self.assertFalse(dlg.include[0].isChecked())
                self.assertFalse(dlg.include[8].isChecked())
                predicted = encode(dlg.canvas)
                w.current[3].picture = None
                with patch.object(w.media, "choose", return_value=Path(tmp)):
                    dlg.save.click()
                (path,) = list(Path(tmp).glob("PrintCam-Wall-*.jpg"))
                self.assertEqual(path.read_bytes(), predicted)
                self.assertFalse(dlg.shots)
                self.assertIsNone(dlg.canvas)
            finally:
                dlg.reject()
                w.close()
                w.deleteLater()
                self.app.processEvents()
