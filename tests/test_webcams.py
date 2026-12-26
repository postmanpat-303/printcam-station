"""Independent camera selection, recovery and local protocol fixtures. No remote peers."""

import io
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from PIL import Image

from station.devices import Device, Found
from station.monitor import Monitor, polling
from station.transport import AccessRequired, Local, Unsupported, decode, jpeg_chunks
from station.webcams import angles, candidates, endpoint

IP = "192.168.10.31"
ORIGIN = f"http://{IP}"
BASE = ORIGIN + ":7125"
MOON = Device.found(Found("Klipper / Moonraker", IP, 7125))
OCTO = replace(Device.found(Found("OctoPrint", IP, 80)), automatic=False)
FRONT = {
    "uid": "aaa",
    "name": "Front",
    "stream_url": "/webcam/?action=stream",
    "snapshot_url": "/webcam/?action=snapshot",
}
BED = {
    "uid": "bbb",
    "name": "Bed detail",
    "stream_url": "http://127.0.0.1:8081/?action=stream",
    "flip_vertical": True,
}
DATA = {"result": {"webcams": [FRONT, BED]}}
OCTOS = {
    "webcam": {
        "defaultWebcam": "head",
        "webcams": [
            {"name": "body", "displayName": "Door", "compat": {"snapshot": "/webcam/?action=snapshot"}},
            {
                "name": "head",
                "displayName": "Nozzle",
                "rotate90": True,
                "compat": {"stream": "/webcam2/?action=stream"},
            },
        ],
    }
}


def jpeg():
    file = io.BytesIO()
    Image.new("RGB", (14, 24), "red").save(file, format="JPEG")
    return file.getvalue()


class WebcamGroups(unittest.TestCase):
    def setUp(self):
        self.api = Local(MOON)
        self.addCleanup(self.api.close)
        self.api.json = Mock(return_value=DATA)

    def test_present_snapshot_and_stream_once_for_each_camera(self):
        front, bed = self.api.cameras()
        self.assertEqual(front.name, "Front")
        self.assertEqual(len(front.urls), 2)
        self.assertEqual(bed.name, "Bed detail")
        self.assertEqual(bed.urls, (ORIGIN + ":8081/?action=stream",))
        self.assertNotEqual(front.slot, bed.slot)
        self.assertEqual((bed.rotate, bed.flip), (180, True))
        self.assertEqual(self.api.orientation(bed.urls[0]).rotate, 180)
        paths = candidates(MOON, BASE, (front, bed))
        self.assertEqual(len(paths), 3)
        self.assertEqual(paths[0], (ORIGIN + "/webcam/?action=snapshot", front.slot))
        self.assertEqual(paths[-1][1], bed.slot)
        self.assertEqual(self.api.json.call_args.args[0], "/server/webcams/list")

    def test_explicit_choice_follows_identity_not_ordinal(self):
        front, bed = self.api.cameras()
        choice = replace(MOON, camera_slot=bed.slot).validation()
        self.assertEqual(candidates(choice, BASE, (bed, front)), [(bed.urls[0], bed.slot)])
        changed = angles(
            {"result": {"webcams": [BED | {"name": "Back", "stream_url": "/webcam2/stream"}, FRONT]}},
            MOON,
            BASE,
        )
        self.assertEqual(changed[0].slot, bed.slot)
        self.assertEqual(candidates(choice, BASE, changed), [(ORIGIN + "/webcam2/stream", bed.slot)])
        self.assertEqual(candidates(choice, BASE, (front,)), [])
        self.assertEqual(candidates(choice, BASE, ()), [])
        self.assertRaises(ValueError, replace(choice, camera=ORIGIN + "/a").validation)
        self.assertRaises(ValueError, replace(choice, camera_slot="oops").validation)

    def test_duplicate_urls_bad_names_and_disabled_devices(self):
        rows = [
            FRONT,
            FRONT,
            BED | {"name": "Front", "uid": "aaa"},
            {"name": "<b>html</b>", "stream_url": "/video"},
            {"enabled": False, "stream_url": "/snapshot.jpg"},
            {"enabled": "false", "stream_url": "/video.mjpg"},
        ]
        parsed = angles({"result": {"webcams": rows}}, MOON, BASE)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(len({s.slot for s in parsed}), 3)
        self.assertEqual([s.name for s in parsed], ["Front · 1", "Front · 2", "Camera"])

    def test_server_paths_stay_on_the_configured_host(self):
        self.assertEqual(
            endpoint("http://localhost:8080/?action=stream", MOON, BASE), ORIGIN + ":8080/?action=stream"
        )
        self.assertEqual(endpoint("/webcam/stream", MOON, BASE), ORIGIN + "/webcam/stream")
        self.assertEqual(
            endpoint("webcam/?action=snapshot", replace(OCTO, prefix="/lab"), ORIGIN),
            ORIGIN + "/lab/webcam/?action=snapshot",
        )
        for bad in [
            "http://10.2.3.4/video",
            "//10.0.0.1/webcam",
            "/api/settings",
            "/webcamstream",
            "/invalid/stream",
            "/webcam?key=a",
            "http://host@localhost/video",
            "http://localhost:0/video",
            "http://127.0.0.1:9001/video",
            "bad\\info",
            "file:///stream",
            "/webcam\n",
            None,
            {},
            42,
        ]:
            with self.subTest(bad=bad):
                self.assertEqual(endpoint(bad, MOON, BASE), "")
        prefixed = replace(OCTO, prefix="/lab")
        self.assertTrue(
            all(url.startswith(ORIGIN + "/lab/") for url, _ in candidates(prefixed, ORIGIN + "/lab", ()))
        )

    def test_octo_profiles_modern_and_legacy(self):
        head, body = angles(OCTOS, OCTO, ORIGIN)
        self.assertEqual((head.name, head.rotate, head.flip), ("Nozzle", 270, False))
        self.assertEqual(body.name, "Door")
        old = angles({"webcam": {"snapshotUrl": "/webcam/?action=snapshot", "flipH": True}}, OCTO, ORIGIN)
        self.assertEqual(old[0].urls, (ORIGIN + "/webcam/?action=snapshot",))
        self.assertTrue(old[0].flip)
        classic = angles({"plugins": {"classicwebcam": {"stream": "/webcam/?action=stream"}}}, OCTO, ORIGIN)
        self.assertEqual(classic[0].urls, (ORIGIN + "/webcam/?action=stream",))

    def test_unconfirmed_octo_discovery_never_fetches_configuration(self):
        self.api.d = replace(OCTO, automatic=True)
        self.assertEqual(self.api.cameras(), ())
        self.api.json.assert_not_called()
        self.api.d = OCTO
        self.api.json.return_value = OCTOS
        self.assertEqual(len(self.api.cameras()), 2)
        self.api.json.assert_called_once_with("/api/settings")

    def test_unavailable_optional_listing_preserves_conventional_endpoints(self):
        for failure in (AccessRequired(), Unsupported(), ConnectionError(), ValueError()):
            self.api.json.side_effect = failure
            self.assertEqual(self.api.cameras(), ())
            self.assertEqual(len(candidates(MOON, BASE, ())), 2)
        self.api.json.side_effect = None
        for bad in (None, {}, {"result": None}, {"result": {"webcams": "bad"}}):
            self.api.json.return_value = bad
            self.assertEqual(self.api.cameras(), ())

    def test_no_fallback_to_unselected_camera_even_if_offline(self):
        groups = self.api.cameras()
        self.assertTrue(all(slot for _, slot in candidates(MOON, BASE, groups)))
        reader = Monitor(replace(MOON, camera_slot=groups[1].slot))
        self.api.picture = Mock(side_effect=ConnectionError())
        with patch("station.monitor.Local", return_value=self.api), self.assertRaises(ConnectionError):
            reader.video()
        self.api.picture.assert_called_once()
        self.assertEqual(self.api.picture.call_args.args[0], groups[1].urls[0])
        self.api.json.return_value = {"result": {"webcams": [FRONT]}}
        with (
            patch("station.monitor.Local", return_value=self.api),
            self.assertRaisesRegex(Unsupported, "Selected angle"),
        ):
            reader.video()
        self.api.picture.assert_called_once()

    def test_continue_from_denied_view_to_public_endpoint(self):
        reader = Monitor(MOON)
        calls = []

        def serve(url, callback, stopped, api):
            self.assertFalse(api)
            calls.append(url)
            if len(calls) < 3:
                raise AccessRequired("Denied")
            callback(jpeg())

        self.api.picture = serve
        with (
            patch("station.monitor.Local", return_value=self.api),
            patch.object(reader.done, "wait", return_value=True),
        ):
            reader.video()
        update = reader.drain()
        self.assertEqual(len(calls), 3)
        self.assertEqual(update["active_slot"], update["angles"][1][0])
        self.assertEqual(update["angles"][1][1], "Bed detail")
        self.assertEqual(update["camera_error"], "")

    def test_corrupt_mjpeg_frame_does_not_end_the_feed(self):
        saved = []
        bad = b"\xff\xd8broken\xff\xd9"

        def send(raw):
            saved.append(decode(raw, MOON))

        with (
            patch.object(self.api, "open") as op,
            patch("station.transport.live_chunks", return_value=[bad, jpeg()]),
        ):
            op.return_value.__enter__.return_value.headers = {
                "Content-Type": "multipart/x-mixed-replace; boundary=v"
            }
            self.api.picture(ORIGIN + "/webcam", send, lambda: False)
        self.assertEqual(len(saved), 1)
        with (
            patch.object(self.api, "open") as op,
            patch("station.transport.live_chunks", return_value=[bad] * 3),
        ):
            op.return_value.__enter__.return_value.headers = {
                "Content-Type": "multipart/x-mixed-replace; boundary=v"
            }
            with self.assertRaises(Unsupported):
                self.api.picture(ORIGIN + "/webcam", send, lambda: False)

    def test_jpeg_parser_ignores_nested_thumbnail_and_split_headers(self):
        raw = jpeg()
        # APP1 payload contains a smaller complete file and a stray end marker.
        payload = b"Exif\0\0" + raw + b"\xff\xd9"
        app1 = b"\xff\xe1" + (len(payload) + 2).to_bytes(2, "big") + payload
        picture = raw[:2] + app1 + raw[2:]
        body = b"--frame\r\n" + picture + b"\r\n--frame\r\n" + raw
        for n in (1, 2, 3, 7, 31, 64, 256, len(body)):
            parts = (body[i : i + n] for i in range(0, len(body), n))
            self.assertEqual(list(jpeg_chunks(parts, lambda: False)), [picture, raw])
        self.assertEqual(list(jpeg_chunks([b"\xff\xd8partial" + raw], lambda: False)), [raw])

    def test_octo_job_and_temperatures_have_independent_permissions(self):
        self.api.d = OCTO
        body = {"state": "Printing", "progress": {"completion": 48, "printTime": 321}}
        temp = {"temperature": {"tool0": {"actual": 214.5}, "tool1": {"actual": 28}, "bed": {"actual": 58}}}
        self.api.json.side_effect = [body, temp, body, body, AccessRequired("Denied"), body]
        with patch("station.monitor.time.monotonic", side_effect=[5, 8, 11, 14]):
            a, b, c, d = (polling(self.api) for _ in range(4))
        self.assertEqual(a, b)
        self.assertEqual((a.pct, a.nozzle, a.tool, a.bed, a.elapsed), (48, 214.5, 1, 58, 321))
        self.assertEqual(c, d)
        self.assertEqual((c.state, c.pct, c.nozzle, c.bed), ("Printing", 48, None, None))

    def test_motion_progress_does_not_finish_on_a_stale_previous_display(self):
        from station.telemetry import moon

        data = {
            "print_stats": {"state": "printing"},
            "virtual_sdcard": {"progress": 0.022},
            "display_status": {"progress": 1},
        }
        item = moon({"result": {"status": data}})
        self.assertEqual(item.pct, 2.2)
