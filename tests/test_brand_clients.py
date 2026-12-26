"""Synthetic client behaviour. These tests are separate from physical printer evidence."""

import hashlib
import io
import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import av
from PIL import Image

from station import bambu, kobra
from station.catalog import ROOT
from station.devices import Device
from station.monitor import Monitor
from station.transport import AccessRequired, Unsupported

IP = "192.168.10.101"
PEER = b"synthetic test certificate"
PIN = hashlib.sha256(PEER).hexdigest()


class BambuSession(unittest.TestCase):
    def setUp(self):
        self.device = Device("Mini", "Bambu Lab A1 mini", IP, "bambu-jpeg", 8883)
        self.worker = Monitor(self.device, "fixture", clock=lambda: 100.0)
        self.context = MagicMock()
        self.enterContext(patch.object(bambu, "identity", return_value=("TEST", PIN, self.context)))
        self.client = self.enterContext(patch("paho.mqtt.client.Client")).return_value
        self.client.socket.return_value.getpeercert.return_value = PEER
        self.network = self.enterContext(patch("station.bambu.socket.create_connection"))
        self.camera = self.context.wrap_socket.return_value.__enter__.return_value
        self.camera.getpeercert.return_value = PEER

    def simulate(self, *, failed=False):
        def step(timeout):
            try:
                self.client.on_connect(self.client, None, None, SimpleNamespace(is_failure=failed), None)
                if self.worker.bambu_ready.is_set():
                    for report in [
                        {"nozzle_temper": 214, "nozzle_target_temper": 215},
                        {"gcode_state": "RUNNING", "subtask_name": "fixture", "mc_percent": 12},
                        {"layer_num": 16, "total_layer_num": 100, "mc_percent": 16},
                    ]:
                        message = SimpleNamespace(payload=json.dumps({"print": report}).encode())
                        self.client.on_message(self.client, None, message)
                return 0
            finally:
                self.worker.done.set()

        self.client.loop.side_effect = step
        bambu.start(self.worker)

    def test_only_read_status_and_retain_job_across_partial_frames(self):
        self.simulate()
        self.client.subscribe.assert_called_once_with("device/TEST/report")
        self.client.publish.assert_called_once()
        topic, payload = self.client.publish.call_args.args
        self.assertEqual(topic, "device/TEST/request")
        self.assertEqual(json.loads(payload), {"pushing": {"sequence_id": "0", "command": "pushall"}})
        events = self.worker.drain()
        self.assertEqual(events["pin"], PIN)
        self.assertTrue(self.worker.bambu_ready.is_set())
        job = events["job"]
        self.assertEqual(
            (job.name, job.pct, job.layer, job.nozzle, job.nozzle_target), ("fixture", 16, 16, 214, 215)
        )
        self.client.disconnect.assert_called_once()

    def test_denied_access_leaves_video_held(self):
        with self.assertRaises(AccessRequired):
            self.simulate(failed=True)
        self.assertFalse(self.worker.bambu_ready.is_set())
        bambu.camera(self.worker)
        self.network.assert_not_called()
        self.client.publish.assert_not_called()
        self.client.disconnect.assert_called_once()

    def test_different_report_peer_never_activates_video(self):
        self.client.socket.return_value.getpeercert.return_value = b"different"
        with self.assertRaises(AccessRequired):
            self.simulate()
        self.assertFalse(self.worker.bambu_ready.is_set())
        self.client.publish.assert_not_called()
        self.client.subscribe.assert_not_called()

    def allow_camera(self):
        self.worker.bambu_ready.set()
        self.worker.fingerprint = PIN
        self.worker.context = self.context

    def test_mismatched_camera_stops_before_requesting_images(self):
        self.allow_camera()
        self.camera.getpeercert.return_value = b"different"
        with self.assertRaises(AccessRequired):
            bambu.camera(self.worker)
        self.camera.sendall.assert_not_called()
        self.assertIsNone(self.worker.last_frame)

    def test_a1_mini_read_stills_reaches_the_display_state(self):
        self.allow_camera()
        jpeg = (ROOT / "assets/demo/1-00.jpg").read_bytes()
        wire = struct.pack("<I12x", len(jpeg)) + jpeg
        self.camera.makefile.return_value = io.BytesIO(wire)
        receive = self.worker.frame

        def once(raw):
            receive(raw)
            self.worker.stop()

        self.worker.frame = once
        bambu.camera(self.worker)
        self.network.assert_called_once_with((IP, 6000), 5)
        image = self.worker.drain()["picture"]
        self.assertEqual(image.health(100), "Current")
        self.assertEqual(image.health(128), "Stale")
        with Image.open(io.BytesIO(image.jpeg)) as frame:
            frame.verify()

    def test_p2s_selects_the_rtsp_reader(self):
        self.worker.d = Device("Enclosed", "Bambu Lab P2S", IP, "bambu-rtsp", 8883)
        self.allow_camera()
        with patch("station.rtsp.stream") as read:
            bambu.camera(self.worker)
        self.network.assert_called_once_with((IP, 322), 5)
        read.assert_called_once_with(self.camera, self.worker)


def sample_flv():
    """Create a short camera fixture in memory. No real stream or hardware."""
    body = io.BytesIO()
    with av.open(body, mode="w", format="flv") as output:
        stream = output.add_stream("flv", rate=4)
        stream.cctx.width, stream.cctx.height = 160, 120
        stream.cctx.pix_fmt = "yuv420p"
        for color in ("red", "blue", "orange"):
            frame = av.VideoFrame.from_image(Image.new("RGB", (160, 120), color))
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode(None):
            output.mux(packet)
    return body.getvalue()


class AnycubicSession(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        import anycubic_lan

        self.api = anycubic_lan
        self.info = SimpleNamespace(host=IP, discovery=SimpleNamespace(model_id="20030"))
        self.handshake = self.enterContext(patch.object(self.api, "handshake", new_callable=AsyncMock))
        self.handshake.return_value = self.info
        self.factory = self.enterContext(patch.object(self.api, "AnycubicLanClient", autospec=True))
        self.worker = Monitor(Device("Kobra", "Anycubic Kobra X", IP, "kobra", 0))
        self.stream = f"http://{IP}/fixture.flv"

    async def test_cloud_only_mode_does_not_enter_a_control_session(self):
        self.handshake.side_effect = self.api.LanModeDisabledError("disabled")
        with self.assertRaisesRegex(AccessRequired, "LAN mode is unavailable"):
            await kobra.start(self.worker)
        self.factory.assert_not_called()

    async def test_other_model_never_connects(self):
        self.info.discovery.model_id = "different"
        with self.assertRaisesRegex(AccessRequired, "model does not match"):
            await kobra.start(self.worker)
        self.factory.assert_not_called()

    async def test_receive_job_and_discard_a_camera_from_an_unrelated_host(self):
        client = self.factory.return_value
        client.is_connected = True

        def read():
            state = SimpleNamespace(
                status=SimpleNamespace(value="printing"),
                job=SimpleNamespace(
                    progress=25,
                    filename="sample",
                    print_time=2,
                    remain_time=6,
                    current_layer=14,
                    total_layers=55,
                ),
                temperatures=SimpleNamespace(nozzle=215, bed=60),
                camera_url=self.stream,
            )
            on_report = client.add_state_listener.call_args.args[0]
            on_report(state)
            self.assertEqual(self.worker.stream, self.stream)
            state.camera_url = "http://example.invalid/fixture.flv"
            on_report(state)
            self.worker.done.set()

        client.query_all.side_effect = read
        await kobra.start(self.worker)
        report = self.worker.drain()["job"]
        self.assertEqual((report.layer, report.pct, report.remaining), (14, 25, 360))
        self.assertIsNone(self.worker.stream)
        client.connect.assert_awaited_once()
        client.query_all.assert_awaited_once()
        client.disconnect.assert_awaited_once()

    def test_decode_camera_bytes_without_opening_a_network_url_in_the_decoder(self):
        self.worker.set_stream(self.stream)
        self.worker.now = Mock(side_effect=range(100, 200))
        with patch("station.kobra.Local") as factory:
            source = factory.return_value.open.return_value.__enter__.return_value
            source.raw = io.BytesIO(sample_flv())
            kobra.video(self.worker)
            factory.return_value.open.assert_called_once_with(self.stream)
        with Image.open(io.BytesIO(self.worker.drain()["picture"].jpeg)) as image:
            self.assertEqual(image.size, (160, 120))
            image.verify()

    def test_no_local_video_does_not_open_another_host(self):
        for url in ("http://example.invalid/test.flv", "https://user@192.168.10.101/test.flv", None):
            self.worker.set_stream(url)
            with self.assertRaises(Unsupported), patch("station.kobra.Local") as api:
                kobra.video(self.worker)
            api.assert_not_called()
