"""Read-only integration tests. Only the ephemeral loopback fixture is allowed."""

import io
import json
import threading
import time
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from station import klipper, mirror
from station.devices import Device, Found, check_area
from station.monitor import Monitor
from station.transport import Local, Unsupported


def report(state="printing", filename="folder/gear +1.gcode"):
    return {
        "result": {
            "status": {
                "print_stats": {
                    "state": state,
                    "filename": filename,
                    "print_duration": 900,
                    "info": {"current_layer": 14},
                },
                "virtual_sdcard": {"progress": 0.12},
                "display_status": {"progress": 0.33},
                "heater_bed": {"temperature": 55.0},
                "toolhead": {"extruder": "extruder3"},
                "extruder": {"temperature": 18},
                "extruder3": {"temperature": 235.5},
            }
        }
    }


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.api = SimpleNamespace(d=Device.found(Found("Snapmaker U1", "10.0.0.10")), json=Mock())

    def test_metadata_cache_and_active_tool(self):
        meta = {"result": {"estimated_time": 1200, "layer_count": 45}}
        self.api.json.side_effect = [report(), meta, report(), report("complete")]
        a = klipper.report(self.api)
        self.assertIn("extruder3", self.api.json.call_args_list[0].args[0])
        self.assertEqual(
            self.api.json.call_args_list[1].args[0],
            "/server/files/metadata?filename=folder%2Fgear%20%2B1.gcode",
        )
        self.assertEqual((a.tool, a.nozzle, a.remaining, a.layers, a.pct), (4, 235.5, 300, 45, 33))
        self.assertTrue(a.estimated)
        self.assertEqual(klipper.report(self.api), a)
        end = klipper.report(self.api)
        self.assertIsNone(end.remaining)
        self.assertEqual(end.pct, 100)
        self.assertEqual(self.api.json.call_count, 4)

    def test_unavailable_metadata_nonfatal_and_unsafe_filename_ignored(self):
        data = report(filename="../bad")
        data["result"]["status"]["virtual_sdcard"]["progress"] = 0
        self.api.json.side_effect = [data, report(), Unsupported()]
        self.assertEqual(klipper.report(self.api).pct, 0)
        self.assertIsNone(klipper.report(self.api).remaining)
        self.assertEqual(self.api.json.call_count, 3)

    def test_short_and_long_outage_backoff(self):
        t = [0]
        m = Monitor(self.api.d, clock=lambda: t[0])
        m.active["camera"] = -1
        delays = []

        def wait(n):
            t[0] += n
            delays.append(n)
            return len(delays) == 34

        m.done.wait = wait
        m.supervise("camera", Mock(side_effect=ConnectionError()))
        self.assertEqual(delays[:6], [2, 4, 4, 4, 4, 4])
        self.assertEqual(delays[-1], 45)

    def test_mirror_areas_roundtrip_and_bounds(self):
        for brand in ("Anycubic", "Bambu Lab"):
            areas = mirror.defaults(brand)
            dev = replace(self.api.d, view_area=list(areas[0]), status_area=list(areas[1]))
            self.assertEqual(dev.view_area, areas[0])
            self.assertEqual(dev.status_area, areas[1])
        for bad in (
            [100, 100, 10000, 500],
            [-1, 0, 500, 700],
            [1.0, 2, 3, 4],
            None,
            "",
            {},
            [True, 0, 500, 800],
        ):
            with self.assertRaises(ValueError):
                check_area(bad)

    def test_mirror_pairs_detached_studio_only_with_its_own_process(self):
        handles = {"Test": 1, mirror.VIDEO_PANEL: 2}
        with (
            patch.object(mirror, "WINDOWS", True),
            patch.object(mirror, "user", create=True) as user,
            patch.object(mirror, "process_id", side_effect=lambda n: n // 10 + 1),
        ):
            user.IsIconic.return_value = False
            self.assertEqual(mirror.video_window("Bambu Lab", 1, handles), 2)
            self.assertIsNone(mirror.video_window("Bambu Lab", 11, handles))
            self.assertIsNone(mirror.video_window("Anycubic", 1, handles))
            self.assertIsNone(mirror.video_window("Bambu Lab", 1, handles | {"Other": 4}))
            user.IsIconic.return_value = True
            self.assertIsNone(mirror.video_window("Bambu Lab", 1, handles))

    def test_orientation_from_enabled_camera_and_manual_override(self):
        url = "http://10.0.0.10:8080/video"
        row = {"stream_url": url, "flip_vertical": True, "rotation": 90}
        api = Local(self.api.d)
        self.addCleanup(api.close)
        api.json = Mock(return_value={"result": {"webcams": [row]}})
        self.assertEqual(api.listed_cameras(), [url])
        self.assertEqual((api.orientation(url).rotate, api.orientation(url).flip), (270, True))
        self.assertEqual(api.orientation(url + "/wrong"), api.d)
        api.d = replace(api.d, auto_orient=False)
        self.assertEqual(api.orientation(url), api.d)
        api.d = replace(api.d, auto_orient=True, rotate=90)
        self.assertEqual(api.orientation(url), api.d)


class LoopbackTest(unittest.TestCase):
    def test_read_only_server_small_frames_and_klipper(self):
        # A camera may send a single tiny frame and then go quiet. Don't block
        # on a full 8 KiB buffer. No real connection or network address is used.
        buf = io.BytesIO()
        Image.new("RGB", (34, 16), "teal").save(buf, format="JPEG")
        jpeg = buf.getvalue()
        seen = []
        end = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                seen.append((self.path, self.headers.get("X-Api-Key")))
                self.send_response(200)
                if self.path == "/stream":
                    self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                    self.end_headers()
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n")
                    self.wfile.flush()
                    end.wait(4)
                    return
                body = json.dumps(report("complete")).encode()
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            d = Device("Test", "Klipper / Moonraker", "127.0.0.1", "moon", server.server_port)
            api = Local(d, "fixture")
            m = Monitor(d)
            try:
                with (
                    patch("station.transport.private", side_effect=lambda h: h == "127.0.0.1"),
                    patch("station.devices.private", side_effect=lambda h: h == "127.0.0.1"),
                ):
                    self.assertEqual(klipper.report(api).state, "Complete")

                    def emit(raw):
                        m.frame(raw)
                        end.set()

                    start = time.monotonic()
                    api.picture(api.base + "/stream", emit, end.is_set)
                    self.assertLess(time.monotonic() - start, 3.5)
                    self.assertEqual(m.drain()["picture"].health(time.monotonic()), "Current")
                    self.assertEqual([x[1] for x in seen], ["fixture", None])
            finally:
                end.set()
                api.close()
                server.shutdown()
                thread.join(2)
