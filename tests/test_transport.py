import io
import unittest
from dataclasses import replace
from unittest.mock import MagicMock, Mock, patch

import requests
from PIL import Image

from station.devices import Device, Found
from station.transport import AccessRequired, Local, Unsupported, decode, jpeg_chunks, read_bounded

IP = "192.168.10.24"
DEVICE = Device.found(Found("Klipper / Moonraker", IP, 7125))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.api = Local(DEVICE, "set-by-owner")
        self.addCleanup(self.api.close)
        self.response = MagicMock()
        self.response.status_code = 200
        self.response.headers = {}
        self.response.iter_content.return_value = [b'{"result":{}}']
        self.response.__enter__.return_value = self.response
        self.api.http.request = Mock(return_value=self.response)

    def test_api_key_only_sent_to_device_service(self):
        self.assertEqual(self.api.json("/server/info"), {"result": {}})
        self.assertFalse(self.api.http.trust_env)
        self.assertEqual(self.api.http.request.call_args.kwargs["headers"]["X-Api-Key"], "set-by-owner")
        self.assertFalse(self.api.http.request.call_args.kwargs["allow_redirects"])
        other = "http://10.2.3.4/video"
        with self.api.open(other):
            pass
        self.assertNotIn("X-Api-Key", self.api.http.request.call_args.kwargs["headers"])
        with self.assertRaises(ValueError), self.api.open(other, api=True):
            pass
        self.assertRaises(ValueError, self.api.json, "//10.2.3.4/info")
        self.assertRaises(ValueError, self.api.json, "/other", {"ignored": True})
        self.assertEqual(self.api.http.request.call_count, 2)

    def test_error_classes(self):
        for status, failure in [
            (401, AccessRequired),
            (403, AccessRequired),
            (302, Unsupported),
            (404, Unsupported),
            (503, ConnectionError),
        ]:
            self.response.status_code = status
            self.assertRaises(failure, self.api.json, "/test")
        self.response.status_code = 200
        self.response.headers = {"Content-Encoding": "gzip"}
        self.assertRaises(Unsupported, self.api.json, "/test")

    def test_bound_response_size(self):
        self.response.headers = {"Content-Length": "300"}
        self.assertRaises(ValueError, read_bounded, self.response, 10)
        self.response.iter_content.assert_not_called()
        self.response.headers = {}
        self.response.iter_content.return_value = [b"abc", b"1234"]
        self.assertRaises(ValueError, read_bounded, self.response, 6)
        self.assertEqual(read_bounded(self.response, 7), b"abc1234")

    def test_slow_small_reads_respect_overall_deadline(self):
        response = requests.Response()
        response.raw = Mock()
        response.raw.read1.side_effect = [b"h", b"i", b"x", b""]
        with patch("station.transport.time.monotonic", side_effect=[0, 3, 6, 9]):
            with self.assertRaises(ValueError):
                read_bounded(response, 256, seconds=8)
        self.assertEqual(response.raw.read1.call_count, 3)

    def test_concatenated_jpegs_without_multipart_type(self):
        self.response.headers = {"Content-Type": "image/jpeg"}
        self.response.raw.read1.side_effect = [b"data" + b"\xff", b"\xd8ok\xff\xd9", b""]
        seen = []
        self.api.picture("http://" + IP + "/stream", seen.append, lambda: False)
        self.assertEqual(seen, [b"\xff\xd8ok\xff\xd9"])

    def test_webcam_selection_skips_inaccessible_and_malformed(self):
        items = [
            {"snapshot_url": "http://10.2.3.4/image"},
            None,
            {"enabled": False, "stream_url": "/video"},
            {"stream_url": "/bad?token=key"},
            {"stream_url": "//example.invalid/stream"},
            {"snapshot_url": "/webcam/?action=snapshot", "stream_url": "/webcam/?action=stream"},
            {"stream_url": "/webcam/?action=stream"},
            {"stream_url": f"http://{IP}:8080/video"},
        ]
        with patch.object(self.api, "json", return_value={"result": {"webcams": items}}):
            self.assertEqual(
                self.api.listed_cameras(),
                [
                    f"http://{IP}/webcam/?action=snapshot",
                    f"http://{IP}/webcam/?action=stream",
                    f"http://{IP}:8080/video",
                ],
            )

    def test_split_stream_boundaries(self):
        frames = [b"\xff\xd8a\xff\xd9", b"\xff\xd8b\xff\xd9"]
        sequence = b"metadata\r\n" + b"\r\n--separator\r\n".join(frames)
        for width in range(1, len(sequence) + 1):
            chunks = [sequence[i : i + width] for i in range(0, len(sequence), width)]
            self.assertEqual(list(jpeg_chunks(chunks, lambda: False)), frames)
        self.assertEqual(list(jpeg_chunks(frames, lambda: True)), [])

    def test_rotation_and_bad_frame(self):
        b = io.BytesIO()
        Image.new("RGB", (14, 36), "white").save(b, "JPEG")
        result = decode(b.getvalue(), replace(DEVICE, rotate=90, flip=True))
        with Image.open(io.BytesIO(result)) as im:
            self.assertEqual(im.size, (36, 14))
        self.assertRaises(ValueError, decode, b"not a jpeg", DEVICE)
