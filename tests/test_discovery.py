import json
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from station.catalog import ADAPTERS, CODES, MODEL_COUNT, PROFILES, matches
from station.devices import MAX_AUTO, Device, Found, Wall, camera_url, token
from station.discovery import SERVICES, Discovery, bonjour, datagram

IP = "192.168.10.24"
ALT = "192.168.10.25"
SNAP = Found("Snapmaker U1", IP, 80, token("snap", "sample"), "My workshop")
MOON = Found("Klipper / Moonraker", IP, 7125, token("moon", "server"))
P2S = Found("Bambu Lab P2S", IP, 8883, token("bambu", "sample"))


class CatalogTests(unittest.TestCase):
    def test_connections(self):
        self.assertGreaterEqual(MODEL_COUNT, 75)
        self.assertEqual(MODEL_COUNT, sum(bool(p.brand) for p in PROFILES.values()))
        seen = []
        for name, profile in PROFILES.items():
            if profile.brand:
                self.assertEqual(len(profile.volume), 3, name)
                self.assertTrue(all(d > 0 for d in profile.volume), name)
                self.assertTrue(profile.source.startswith("https://"), name)
            seen.extend(code.upper() for code in profile.codes)
            for connection in profile.choices(True):
                with self.subTest(model=name, connection=connection):
                    cfg = Device(
                        "Test",
                        name,
                        IP,
                        connection,
                        5001 if connection == "marlin" else ADAPTERS[connection].port,
                        camera="http://" + IP + "/video" if connection == "camera" else "",
                        source="Bambu Studio" if connection == "mirror" else "",
                    )
                    self.assertEqual(cfg.validation(windows=True), cfg)
                    if connection == "mirror":
                        self.assertRaises(ValueError, cfg.validation)
        self.assertEqual(len(set(seen)), len(seen))
        self.assertEqual(len(CODES), len(seen))

    def test_search(self):
        self.assertIn("Bambu Lab A1 mini", dict(matches("a1mini")))
        self.assertIn("Snapmaker U1", dict(matches("u1")))
        self.assertIn("Bambu Lab P2S", dict(matches("N7")))
        self.assertTrue(any("Ender" in k for k, _ in matches("ender 3")))
        self.assertEqual(list(matches("no-such-model-2026")), [])


class DiscoveryTests(unittest.TestCase):
    def test_snapmaker(self):
        props = {b"machine_type": b"U1", b"device_name": b"Bench 2", b"sn": b"example"}
        record = bonjour(SERVICES[0], "srv", IP, 23000, props)
        self.assertEqual((record.port, record.friendly), (80, "Bench 2"))
        self.assertTrue(Device.found(record).ready(""))
        self.assertIsNone(bonjour(SERVICES[0], "srv", IP, 80, {}))
        self.assertIsNone(bonjour(SERVICES[0], "srv", "127.0.0.1", 80, props))
        self.assertEqual(
            bonjour(SERVICES[0], "srv", IP, 80, {**props, b"device_name": b"bad\nalias"}).friendly, ""
        )

    def test_bambu_held_for_owner(self):
        p = b"NOTIFY * HTTP/1.1\r\nDevModel.bambu.com: N7\r\nUSN: example::upnp:rootdevice\r\n"
        record = datagram("Bambu", p, IP)
        self.assertEqual(record.model, "Bambu Lab P2S")
        self.assertFalse(Device.found(record).ready("anything"))
        self.assertFalse(replace(Device.found(record), confirmed=True).ready(""))
        self.assertIsNone(datagram("Bambu", p + b"NTS: ssdp:byebye\r\n", IP))
        self.assertIsNone(datagram("Bambu", p, "203.0.113.1"))
        self.assertIsNone(datagram("Bambu", b"DevModel.bambu.com: unknown", IP))

    def test_supported_anycubic_announcements(self):
        for kind, name in [(20030, "Kobra X"), (20025, "Kobra S1")]:
            p = f"ST: urn:ac:3dprinter:{kind}\r\n".encode()
            record = datagram("Anycubic", p, IP)
            self.assertEqual(record.model, "Anycubic " + name)
            self.assertFalse(record.autorun)
        self.assertIsNone(datagram("Anycubic", b"ST: urn:ac:3dprinter:99999", IP))

    def test_sdcp_advertised_address_and_version(self):
        values = {
            "MachineName": "Unlisted",
            "MainboardIP": IP,
            "MainboardID": "local123",
            "ProtocolVersion": "V3.0",
        }

        def response(**mods):
            return datagram("SDCP", json.dumps({"Data": {**values, **mods}}).encode(), IP)

        self.assertEqual(response().model, "SDCP 3 printer")
        self.assertIsNone(response(MainboardIP=ALT))
        self.assertIsNone(response(ProtocolVersion="v2.0"))
        self.assertIsNone(response(MainboardID=""))
        self.assertIsNone(datagram("SDCP", b"{}", IP))

    def test_delivery_rate_and_cancel(self):
        emit = Mock()
        listener = Discovery(emit, Mock())
        with patch("station.discovery.time.monotonic", side_effect=[0, 5, 45, 46]):
            for x in [SNAP, SNAP, SNAP, P2S]:
                listener.send(x)
        listener.stop()
        listener.send(MOON)
        self.assertEqual(emit.call_count, 3)


class WallTests(unittest.TestCase):
    def test_unattended_one_tile_and_name(self):
        w = Wall()
        self.assertEqual(w.discover(MOON)[0], "added")
        uid = w.devices[0].uid
        self.assertEqual(w.discover(SNAP)[0], "upgraded")
        self.assertEqual(w.discover(MOON)[0], "known")
        self.assertEqual(w.devices[0].uid, uid)
        self.assertEqual(w.devices[0].name, "My workshop")
        self.assertEqual(len(w.devices), 1)

    def test_protected_credentials_never_follow_announcements(self):
        original = Device.found(MOON)
        for option in (
            {"saved": True},
            {"automatic": False},
            {"camera": "http://" + IP + "/video"},
            {"pin": "b" * 64},
            {},
        ):
            original_cfg = replace(original, **option)
            w = Wall([original_cfg])
            event, _ = w.discover(SNAP, protected=() if option else [original.uid])
            self.assertEqual(event, "known")
            self.assertEqual(w.devices, [original_cfg])
            self.assertEqual(w.discover(replace(MOON, ip=ALT))[0], "moved")
            self.assertEqual(w.devices, [original_cfg])

    def test_aliases_remain_hidden_and_can_be_added_again(self):
        w = Wall()
        _, d = w.discover(SNAP)
        w.forget(d)
        for report in [SNAP, MOON, replace(SNAP, ip=ALT)]:
            self.assertEqual(w.discover(report)[0], "hidden")
        w.set_device(d)
        self.assertEqual(w.discover(SNAP)[0], "known")
        self.assertRaises(ValueError, w.set_device, replace(d, uid="2" * 32))

    def test_two_servers_on_same_host_and_limit(self):
        w = Wall()
        for port in [7125, 7126]:
            w.discover(replace(MOON, port=port, identity=""))
        self.assertEqual(len(w.devices), 2)
        self.assertNotEqual(w.devices[0].name, w.devices[1].name)
        for i in range(1, MAX_AUTO):
            w.discover(Found("OctoPrint", f"10.0.1.{i}", 5000))
        self.assertEqual(len(w.devices), MAX_AUTO)
        self.assertEqual(w.discover(P2S)[0], "limit")

    def test_camera_addresses(self):
        for url in [
            "http://127.0.0.1/video",
            "http://example.org/",
            "http://user:code@" + IP + "/",
            "https://" + IP + "/?token=abcd",
            "file:///tmp/x",
            "http://" + IP + "/cam#part",
        ]:
            self.assertRaises(ValueError, camera_url, url)
        for url in [
            "http://" + ALT + "/video",
            "http://" + IP + ":9000/video",
            "http://" + IP + "/unknown",
        ]:
            self.assertEqual(camera_url(url), url)
            self.assertRaises(ValueError, camera_url, url, IP, True)
        good = f"http://{IP}:8080/webcam/?action=stream"
        self.assertEqual(camera_url(good, IP, True), good)
