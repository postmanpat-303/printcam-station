"""Private RTSP interoperability with synthetic H.264 and an ephemeral loopback camera."""

import base64
import io
import socket
import struct
import threading
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from PIL import Image

from station.catalog import OLD_CAMERA, matches
from station.devices import Device, camera_url
from station.monitor import Monitor
from station.rtsp import START, CameraSocket, Session, Video, h264, track_url
from station.transport import AccessRequired, Unsupported

IP = "192.168.10.70"
BASE = f"rtsp://{IP}:8554/live"
D = Device("Local camera", "Network camera", "", "camera", camera=BASE)
# A 48x32 teal field with one white rectangle, encoded from a synthetic
# Pillow image. The test only needs a decoder on supported platforms.
PARAMS = "Z0LACtzWhAAAAwAEAAADAEI8SJ4=,aM4CPIA="
INTRA = base64.b64decode(
    "ZYiEOhmAAgAAgXAACAkAODxcXAM05OHMc04cxzHMCwEICGDAgAIAODwPgQo2J2p8AAgZLEATGAKA/EAgt021CAQAFMiAAEgADsYtQAEAAEC8AAQEwB4fLy8Bknp45DknjkOQ5AAshEBjg4IABABgcAfIwFysJPAAETI5AGxgOh3KBRThtqEAQAEMlgAEwADMZOKcAQAAIQIAAgygACBQAEAQgMhgAZY8EBAVY4IAA6AAIDg4H8ug5AGxWZ7hRUs6AARsgABOmKlinAEAACEAAAMCDIAAIFIARBAYDCYY8EAlMYIAA4Ag9/g4gCYmv5nAACEkAAL1rw=="
)
SDP = (
    "v=0\r\na=control:*\r\nm=audio 0 RTP/AVP 0\r\na=control:audio\r\n"
    "m=video 0 RTP/AVP 98 96\r\na=rtpmap:98 H265/90000\r\na=rtpmap:96 H264/90000\r\n"
    "a=fmtp:98 sprop-parameter-sets=aWdub3Jl\r\n"
    f"a=fmtp:96 packetization-mode=1;sprop-parameter-sets={PARAMS};profile-level-id=42c00a\r\n"
    "a=control:trackID=1\r\n"
)


def response(body="", *, code=200, extra=""):
    return f"RTSP/1.0 {code} Reply\r\n{extra}Content-Length: {len(body)}\r\n\r\n{body}".encode()


def packet(seq, data, stamp=3, pt=96, first=128):
    return struct.pack(">BBHII", first, pt, seq, stamp, 500) + data


def frame(channel, data):
    return b"$" + struct.pack(">BH", channel, len(data)) + data


class RTSPTests(unittest.TestCase):
    def test_owner_only_camera_urls_and_old_profile_preserved(self):
        self.assertEqual(D.validation(), D)
        self.assertEqual(camera_url(BASE + "/ch0?channel=1&subtype=0"), BASE + "/ch0?channel=1&subtype=0")
        self.assertIn("Network camera", dict(matches("rtsp")))
        old = replace(D, model=OLD_CAMERA, camera=f"http://{IP}/stream")
        self.assertEqual(old.validation(), old)
        self.assertRaises(ValueError, camera_url, BASE, IP, True)
        for url in (
            BASE.replace("rtsp://", "rtsp://user:pass@"),
            "rtsp://public.test/live",
            "rtsp://127.0.0.1/live",
            BASE + "?token=redacted",
            BASE + "/../x",
            BASE + "#junk",
            BASE + "?channel=-1",
            BASE + "%0D%0A",
            BASE + "\r\n",
            BASE + "?stream=secret",
            BASE.replace("8554", "0"),
        ):
            with self.subTest(url=url):
                self.assertRaises(ValueError, camera_url, url)

    def test_sdp_chooses_h264_and_its_own_parameter_sets(self):
        payload, track, params = h264(SDP)
        self.assertEqual((payload, track), (96, "trackID=1"))
        self.assertEqual([x[0] & 31 for x in params], [7, 8])
        self.assertRaises(Unsupported, h264, SDP.replace("H264", "H265"))
        self.assertEqual(track_url(BASE, BASE + "/", "track1"), BASE + "/track1")
        self.assertEqual(track_url(BASE, "", "/track1"), f"rtsp://{IP}:8554/track1")
        self.assertEqual(track_url(BASE, "", BASE + "/track1"), BASE + "/track1")
        for value in (
            "//host/track",
            "rtsp://192.168.10.71/track1",
            "rtsp://name@" + IP + ":8554/track",
            "rtsps://" + IP + ":8554/track",
            "rtsp://" + IP + ":9000/track",
            "../other",
            "a\nb",
        ):
            with self.assertRaises((ValueError, Unsupported)):
                track_url(BASE, "", value)

    def test_rtp_nested_extensions_padding_and_stap_access_units(self):
        v = Video(96)
        self.assertFalse(list(v.packets(packet(0, INTRA, pt=97))))
        self.assertEqual(
            list(v.packets(packet(1, b"\x01\x00\x00\x01abcd" + INTRA + b"\x00\x02", first=176))),
            [START + INTRA],
        )
        stap = b"\x78" + len(INTRA).to_bytes(2, "big") + INTRA + b"\0\2\x67\x01"
        self.assertEqual(list(v.packets(packet(2, stap))), [START + INTRA, START + b"\x67\x01"])
        self.assertFalse(list(v.packets(packet(3, b"\x78\xff\xffbad"))))
        self.assertFalse(list(v.packets(packet(4, b"abc\0", first=160))))

    def test_rtsp_fragment_sequence_wrap_and_lost_fragments(self):
        first = b"\x7c\x85" + INTRA[1:30]
        last = b"\x7c\x45" + INTRA[30:]
        v = Video(96)
        self.assertFalse(list(v.packets(packet(65535, first))))
        self.assertEqual(list(v.packets(packet(0, last))), [START + INTRA])
        self.assertFalse(list(v.packets(packet(1, first))))
        self.assertFalse(list(v.packets(packet(3, last))))
        self.assertFalse(list(v.packets(packet(4, first))))
        self.assertFalse(list(v.packets(packet(5, last, stamp=4))))
        self.assertFalse(list(v.packets(packet(6, first, stamp=5))))
        self.assertEqual(list(v.packets(packet(7, last, stamp=5))), [START + INTRA])
        with patch("station.rtsp.LIMIT", 10), self.assertRaises(ValueError):
            list(v.packets(packet(6, first)))
        self.assertIsNone(v.fragment)

    def test_silent_camera_reader_can_be_interrupted(self):
        worker = Monitor(D)
        a, b = socket.socketpair()
        with a, b, io.BufferedReader(CameraSocket(a, worker.done.is_set)) as reader:
            results = []
            b.sendall(b"half")
            thread = threading.Thread(target=lambda: results.append(reader.read(8)), daemon=True)
            thread.start()
            worker.done.wait(0.035)
            worker.stop()
            thread.join(1.5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(results, [b"half"])
        a, b = socket.socketpair()
        with a, b, CameraSocket(a, lambda: False, 0.015) as raw:
            with self.assertRaises(TimeoutError):
                raw.read(1)

    def test_manual_camera_does_not_receive_a_printer_access_code(self):
        response401 = response(code=401, extra='WWW-Authenticate: Digest realm="local", nonce="test"\r\n')
        conn = Mock()
        session = Session(conn, io.BytesIO(response401), IP, "printer-secret", uri=BASE)
        self.assertFalse(session.code)
        self.assertRaises(AccessRequired, session.play)
        self.assertEqual(conn.sendall.call_count, 1)
        self.assertNotIn(b"Authorization", conn.sendall.call_args.args[0])
        self.assertNotIn(b"printer-secret", conn.sendall.call_args.args[0])

    def test_bambu_session_remains_on_existing_tls_origin(self):
        conn = Mock()
        ok = response(SDP) + response(extra="Session: abc;timeout=40\r\n") + response()
        session = Session(conn, io.BytesIO(ok), IP, "test")
        session.play()
        self.assertIn(
            b"SETUP rtsps://" + IP.encode() + b":322/streaming/live/1/trackID=1",
            conn.sendall.call_args_list[1].args[0],
        )
        self.assertIn(b"Session: abc\r\n", conn.sendall.call_args_list[-1].args[0])
        self.assertEqual(session.payload, 96)

    def test_invalid_responses_and_secondary_hosts_are_not_followed(self):
        for response_data in (
            b"RTSP/1.0 200 OK\r\nContent-Length: 65537\r\n\r\n",
            b"RTSP/1.0 200 OK\r\n" + b"X: y\r\n" * 80,
            response(code=302, extra="Location: rtsp://192.168.10.72/\r\n"),
            response(SDP, extra="Content-Base: rtsp://192.168.10.72/path/\r\n"),
        ):
            conn = Mock()
            s = Session(conn, io.BytesIO(response_data), IP, uri=BASE)
            with self.assertRaises((ValueError, Unsupported)):
                s.play()
            self.assertEqual(conn.sendall.call_count, 1)

    def test_decoder_receives_interleaved_local_h264_and_respects_orientation(self):
        errors = []
        requests = []
        with socket.socket() as server:
            server.settimeout(4)
            server.bind(("127.0.0.1", 0))
            server.listen()
            base = "rtsp://127.0.0.1:" + str(server.getsockname()[1]) + "/camera"

            def local():
                try:
                    with server.accept()[0] as peer, peer.makefile("rb") as reader:
                        peer.settimeout(5)
                        for data in (
                            response(SDP, extra=f"Content-Base: {base}/\r\n"),
                            response(
                                extra="Session: test;timeout=20\r\nTransport: RTP/AVP/TCP;unicast;interleaved=2-3\r\n"
                            ),
                            response(),
                        ):
                            req = b""
                            while (line := reader.readline(4096)) not in (b"", b"\r\n"):
                                req += line
                            requests.append(req)
                            peer.sendall(data)
                        stream = (
                            frame(3, b"report")
                            + response()
                            + b"".join(frame(2, packet(i, INTRA, stamp=1024 * i)) for i in range(10))
                        )
                        peer.sendall(stream)
                        while peer.recv(2048):
                            pass
                except ConnectionResetError:
                    pass
                except Exception as exc:
                    errors.append(str(exc))

            thread = threading.Thread(target=local, daemon=True)
            thread.start()
            worker = Monitor(replace(D, camera=base, rotate=90), "never-send")
            publish = worker.frame

            def ready(data, converted):
                publish(data, converted)
                worker.done.set()

            worker.frame = ready
            with patch("station.devices.private", side_effect=lambda h: h == "127.0.0.1"):
                worker.video()
            thread.join(6)
            self.assertFalse(thread.is_alive())
        self.assertFalse(errors)
        self.assertEqual([r.split()[0] for r in requests], [b"DESCRIBE", b"SETUP", b"PLAY"])
        self.assertNotIn(b"never-send", b"".join(requests))
        self.assertIn(base.encode() + b"/trackID=1", requests[1])
        image = Image.open(io.BytesIO(worker.drain()["picture"].jpeg))
        self.assertEqual(image.size, (32, 48))
        self.assertTrue(all(v > 230 for v in image.getpixel((20, 12))))
