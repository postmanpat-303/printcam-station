"""Capture synthetic video locally. No printer connection, desktop capture or real footage."""

import io
import os
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import av
from PIL import Image

from station.capture import MIN_FREE, NO_SIGNAL, Movie, Plan, Recorder, can_layer, fresh, output, snapshot
from station.devices import Device
from station.monitor import Picture
from station.state import State
from station.telemetry import Job

D = Device("private-device-name", "Klipper / Moonraker", "10.1.1.5", "moon", 7125)


def jpg(colour, size=(80, 60)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "JPEG")
    return buf.getvalue()


def sample(t, layer=3, *, name="Printing", changed=None, angle="front", data=None):
    picture = Picture(data or jpg("teal"), t, t if changed is None else changed, 1)
    return State(
        D,
        picture,
        Job(name, 64, "private-job-name.gcode", 210, 60, layer=layer),
        updated=t,
        active_slot=angle,
    )


class Captures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.r = Recorder(self.folder, 3, Plan())

    def tearDown(self):
        if self.r.started is not None:
            self.r.finish()
            self.r.thread.join(6)
            self.assertFalse(self.r.thread.is_alive())

    def wait(self):
        self.assertTrue(self.r.done.wait(7))
        self.assertFalse(self.r.result.error, self.r.result)
        return self.r.result

    def test_exclusive_snapshots_do_not_overwrite_or_embed_labels(self):
        frame = sample(1)
        with patch("station.capture.datetime") as clock:
            clock.now.return_value = datetime(2026, 1, 1, 12)
            one = snapshot(frame.picture.jpeg, self.folder, 7)
            two = snapshot(jpg("red"), self.folder, 7)
        self.assertNotEqual(one, two)
        self.assertEqual(one.read_bytes(), frame.picture.jpeg)
        self.assertNotIn(D.name, one.name)
        self.assertNotIn("private-job", one.name)
        self.assertNotIn(D.ip, one.name)
        self.assertRaises(ValueError, snapshot, b"bad", self.folder, 1)
        if os.name != "nt":
            self.assertFalse(one.stat().st_mode & 0o077)

    def test_invalid_folders_empty_files_and_plans(self):
        with self.assertRaises(ValueError):
            with output(self.folder / "missing", 4, ".mp4"):
                pass
        with self.assertRaises(ValueError):
            with output(self.folder, 4, ".mp4"):
                raise ValueError()
        self.assertFalse(list(self.folder.iterdir()))
        for key in ("interval", "fps", "hours"):
            self.assertRaises(ValueError, Plan, **{key: -5})
        self.assertIn("15 seconds", Plan().description())

    def test_one_hour_uses_an_absolute_clock_and_bounded_queue(self):
        r = self.r
        with patch.object(r.thread, "start"):
            r.start(sample(0), 0)
            for i in range(1, 3601):
                r.sample(sample(i), float(i) + 0.35)
            self.assertEqual(r.pending.qsize(), 3)
            self.assertGreater(r.skipped, 0)
            self.assertEqual(r.next, 30)
            r.pending.get_nowait()
            r.sample(sample(3602), 3602.5)
            self.assertEqual(r.next, 3610)
        r.thread.start()
        r.finish()
        self.assertEqual(self.wait().frames, 3)

    def test_complete_print_ends_movie_with_a_last_fresh_image(self):
        r = self.r
        r.start(sample(30, data=jpg("blue")), 30)
        r.sample(sample(33), 33)
        r.sample(sample(40, data=jpg("green")), 40)
        r.sample(sample(43, name="Complete", data=jpg("red")), 43)
        outcome = self.wait()
        self.assertEqual(outcome.frames, 3)
        self.assertEqual(outcome.message, "Print ended")
        self.assertNotIn(D.name, outcome.path.name)
        with av.open(str(outcome.path)) as video:
            self.assertEqual(len(video.streams), 1)
            rate = video.streams.video[0].average_rate
            self.assertEqual(rate.numerator / rate.denominator, 24)
            frames = list(video.decode(video=0))
            self.assertEqual(len(frames), 3)
            self.assertEqual(frames[0].to_image().size, (80, 60))
            self.assertGreater(frames[0].to_image().getpixel((30, 20))[2], 200)
            self.assertGreater(frames[-1].to_image().getpixel((30, 20))[0], 200)

    def test_one_frame_per_layer_skips_duplicate_or_stale_reports(self):
        r = self.r = Recorder(self.folder, 1, Plan(0, 12, 1, False))
        self.assertTrue(can_layer(sample(1), 1))
        self.assertFalse(can_layer(sample(1), 30))
        self.assertFalse(can_layer(sample(1, name="Idle"), 1))
        self.assertRaises(ValueError, r.start, sample(1, name="Idle"), 1)
        r.start(sample(1), 1)
        r.sample(sample(8), 8)
        r.sample(sample(10, 4, changed=1), 10)
        r.sample(sample(11, 4), 11)
        r.sample(sample(12, 5), 40)
        r.sample(sample(43, 5, name="Complete"), 43)
        self.assertFalse(r.stopping.is_set())
        r.sample(sample(44, 5), 44)
        r.finish()
        self.assertEqual(self.wait().frames, 3)

    def test_never_fill_gaps_or_mix_camera_views(self):
        stale = sample(0)
        self.assertFalse(fresh(stale, 30))
        self.assertRaises(ValueError, self.r.start, stale, 30)
        self.r.start(sample(100), 100)
        self.r.sample(sample(115, changed=100), 115)
        self.r.sample(sample(116), 145)
        self.r.sample(sample(146, angle="different"), 146)
        result = self.wait()
        self.assertEqual(result.frames, 1)
        self.assertEqual(result.message, "Camera changed")
        with av.open(str(result.path)) as video:
            self.assertEqual(len(list(video.decode(video=0))), 1)

    def test_initial_old_completion_and_absent_feed(self):
        self.r.start(sample(0, name="Complete"), 0)
        self.r.sample(sample(2, name="Complete"), 2)
        self.assertFalse(self.r.stopping.is_set())
        self.r.sample(State(D), NO_SIGNAL + 4)
        self.assertIn("ten minutes", self.wait().message)

    def test_time_limit_and_no_disk_space(self):
        self.r.start(sample(0), 0)
        self.r.sample(sample(43200), 43200)
        self.assertEqual(self.wait().message, "Time limit reached")
        self.r = Recorder(self.folder, 4, Plan())
        with patch("station.capture.shutil.disk_usage", return_value=SimpleNamespace(free=MIN_FREE - 1)):
            self.r.start(sample(2), 2)
            self.assertTrue(self.r.done.wait(5))
        self.assertTrue(self.r.result.error)
        self.assertIsNone(self.r.result.path)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_portrait_dimensions_and_frame_change_preserve_aspect(self):
        with output(self.folder, 2, ".mp4") as (file, path):
            video = Movie(file, 30)
            try:
                video.append(jpg("white", (47, 79)))
                video.append(jpg("red", (96, 32)))
            finally:
                video.close()
        with av.open(str(path)) as video:
            pics = [frame.to_image() for frame in video.decode(video=0)]
        self.assertEqual([p.size for p in pics], [(48, 80)] * 2)
        self.assertTrue(all(v < 36 for v in pics[-1].getpixel((22, 3))))
        self.assertGreater(pics[-1].getpixel((22, 38))[0], 195)

    def test_non_h264_encoder_fallback_and_invalid_input(self):
        with patch.object(av, "codecs_available", {"mpeg4"}):
            self.r.start(sample(2), 2)
            self.r.finish()
            path = self.wait().path
        with av.open(str(path)) as video:
            self.assertEqual(video.streams.video[0].codec_context.name, "mpeg4")
        self.r = Recorder(self.folder, 2, Plan())
        self.r.start(sample(2, data=b"not an image"), 2)
        self.assertTrue(self.r.done.wait(7))
        self.assertTrue(self.r.result.error)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_disabled_video_and_slicer_windows_cannot_start(self):
        for d in (replace(D, video=False), replace(D, adapter="mirror")):
            state = sample(1)
            state.d = d
            self.assertFalse(fresh(state, 1))
