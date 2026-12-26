"""Synthetic model announcements, opt-in and fail-safe lookup behaviour."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from station.catalog import UNKNOWN
from station.devices import Device
from station.discovery import SERVICES, bonjour, datagram
from station.smart import (
    INDEX,
    PROFILES_DIR,
    Assistant,
    Library,
    Neighbours,
    builtins,
    public_json,
    sliced_model,
)

IP = "192.168.10.24"
MODEL = "Sovol SV97 Plus"
PROFILE = PROFILES_DIR + "Sovol/machine/"
FILE = "Sovol SV97 Plus 0.4 nozzle"
INHERIT = "fdm_machine_common"
VENDOR = PROFILES_DIR + "Sovol.json"
DATA = {
    INDEX: [],
    VENDOR: {
        "machine_model_list": [{"name": MODEL, "sub_path": "machine/" + MODEL + ".json"}],
        "machine_list": [
            {"name": FILE, "sub_path": "machine/" + FILE + ".json"},
            {"name": INHERIT, "sub_path": "machine/" + INHERIT + ".json"},
        ],
    },
    PROFILE + MODEL + ".json": {"name": MODEL, "type": "machine_model", "nozzle_diameter": "0.4;0.6"},
    PROFILE + FILE + ".json": {
        "name": FILE,
        "type": "machine",
        "printer_model": MODEL,
        "inherits": INHERIT,
        "printable_height": "402",
        "machine_start_gcode": "TEST_MACRO_SHOULD_NEVER_BE_SAVED",
    },
    PROFILE + INHERIT + ".json": {
        "name": INHERIT,
        "type": "machine",
        "inherits": INHERIT,
        "gcode_flavor": "klipper",
        "printable_area": ["0x0", "302x0", "302x302", "0x302"],
        "printable_height": "350",
    },
}


def read(path, allowed):
    if not allowed():
        raise AssertionError("Online check attempted without consent")
    if path not in DATA:
        raise ValueError()
    return DATA[path]


class SmartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.reader = Mock(side_effect=read)
        self.library = Library(self.temp, self.reader)
        self.a = Assistant(self.library)
        self.addCleanup(self.a.consent, False)

    def test_denied_offline_and_exact_bundled_make_no_web_requests(self):
        self.a.request("Anycubic Kobra XX")
        self.assertIn("Anycubic Kobra X", self.a.results["Anycubic Kobra XX"].suggestions)
        self.assertIsNone(self.a.results["Anycubic Kobra XX"].facts)
        self.a.request("Snapmaker U1")
        self.assertEqual(self.a.results["Snapmaker U1"].facts.adapter, "snap")
        self.a.request(MODEL)
        self.assertIsNone(self.a.results[MODEL].facts)
        self.reader.assert_not_called()
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_automatic_unknown_model_facts_cache_and_selective_inheritance(self):
        found = bonjour(
            SERVICES[1],
            "Private workshop",
            IP,
            7125,
            {b"printer_model": MODEL.encode(), b"uuid": b"abcdefg"},
        )
        self.assertEqual(found.hint, MODEL)
        device = Device.found(found)
        self.assertTrue(device.automatic)
        self.assertTrue(device.ready(""))
        self.a.consent(True)
        self.a.request(found.hint)
        self.a.request(found.hint)
        until = time.monotonic() + 3
        while not self.a.drain() and time.monotonic() < until:
            time.sleep(0.005)
        facts = self.a.results[MODEL].facts
        self.assertEqual(facts.volume, "302 × 302 × 402 mm (profile)")
        self.assertEqual(facts.nozzles, "0.4, 0.6 mm nozzles")
        self.assertEqual(facts.flavor, "Klipper G-code")
        self.assertFalse(facts.adapter)
        self.assertEqual(self.reader.call_count, 5)
        self.assertEqual(device.adapter, "moon")
        raw = (self.temp / "model-facts.json").read_text()
        for private in [IP, "Private workshop", "abcdefg", "TEST_MACRO", "start_gcode"]:
            self.assertNotIn(private, raw)
        self.reader.reset_mock()
        again = Library(self.temp, self.reader)
        self.assertEqual(again.search(MODEL, lambda: True).facts, facts)
        self.assertEqual(again.search(MODEL, lambda: False).facts, facts)
        self.reader.assert_not_called()

    def test_no_profile_guess_on_mismatch(self):
        r = self.library.search("Sovol SV97", lambda: True)
        self.assertIsNone(r.facts)
        self.assertIn(MODEL, r.suggestions)
        self.assertEqual(self.reader.call_count, 2)
        self.assertFalse(self.library.cache)
        self.assertFalse(self.library.search("Sovol SV97 Premium", lambda: True).facts)
        self.assertFalse(self.library.search("Sovol SV97 Plus Max", lambda: True).facts)
        self.assertEqual(Neighbours(builtins()).near("Snapmakr U1")[0], "Snapmaker U1")

    def test_arbitrary_text_never_becomes_a_network_target(self):
        for text in (
            "unfamiliar workshop",
            "my personal device",
            "192.168.1.15",
            "http://127.0.0.1/",
            "Sovol SV97 /../bad",
        ):
            self.library.search(text, lambda: True)
        self.assertEqual([call.args[0] for call in self.reader.call_args_list], [INDEX])
        with patch("station.smart.requests.Session") as request:
            for path in [
                "https://example.com",
                "bad",
                PROFILES_DIR + "../bad.json",
                PROFILES_DIR + "Sovol/machine/../bad.json",
                PROFILES_DIR + "Other/machine/Test.json",
            ]:
                with self.assertRaises(ValueError):
                    public_json(path, lambda: True)
            with self.assertRaises(InterruptedError):
                public_json(INDEX, lambda: False)
            request.assert_not_called()

    def test_address_never_needs_a_catalogue_request(self):
        self.a.consent(True)
        for value in (
            "192.168.5.20",
            "klipper.local",
            "snap.local.",
            "Snapmaker 10.1.1.12",
            "Sovol.local:80",
        ):
            self.a.request(value)
            self.assertIn("Connect by IP", self.a.results[value].note)
            self.assertIsNone(self.library.search(value, lambda: True).facts)
        self.assertFalse(self.a.pending)
        self.reader.assert_not_called()

    def test_sliced_models_offer_known_or_recognisable_models_only(self):
        self.assertEqual(sliced_model("Bambu Lab P2S", self.library), "Bambu Lab P2S")
        self.assertEqual(sliced_model("U1", self.library), "")
        self.assertEqual(sliced_model(MODEL, self.library), MODEL)
        for bad in (
            "Sovol.local",
            "octopi.local",
            "Sovol 01.gcode",
            "Workshop 101",
            "My printer",
            "10.1.1.1",
        ):
            self.assertFalse(sliced_model(bad, self.library))
        self.reader.assert_not_called()

    def test_unavailable_network_and_cache_corruption(self):
        self.reader.side_effect = requests.Timeout()
        result = self.library.search(MODEL, lambda: True)
        self.assertIn("unavailable", result.note)
        self.assertFalse(result.facts)
        self.library.path.write_text("invalid")
        self.assertEqual(Library(self.temp).cache, {})
        self.assertTrue(self.library.search("Bambu Lab A1 mini", lambda: True).facts)

    def test_cancellation_prevents_followup_requests(self):
        started = threading.Event()
        unblock = threading.Event()
        ended = threading.Event()

        def slow(path, allowed):
            started.set()
            unblock.wait(1)
            ended.set()
            return []

        self.reader.side_effect = slow
        self.a.consent(True)
        self.a.request(MODEL)
        self.assertTrue(started.wait(1))
        worker = self.a.worker
        self.a.consent(False)
        unblock.set()
        self.assertTrue(ended.wait(1))
        worker.join(timeout=1)
        self.assertEqual(self.reader.call_count, 1)
        self.assertFalse(self.a.drain())
        self.assertFalse(self.a.results)
        self.assertFalse(self.library.cache)

    def test_new_vendor_code_defaults_to_review(self):
        for kind, body, title in [
            ("Bambu", b"NTS: ssdp:alive\r\nDevModel.bambu.com: N99\r\nUSN: abc\r\n", "Bambu Lab N99"),
            ("Anycubic", b"ST: urn:ac:3dprinter:29999\r\nUSN: abc\r\n", "Anycubic 29999"),
        ]:
            d = Device.found(datagram(kind, body, IP)).validation()
            self.assertEqual(d.model, UNKNOWN)
            self.assertFalse(d.ready("ignored"))
            self.assertEqual(d.hint, title)
        v = bonjour(SERVICES[0], "srv", IP, 8080, {b"machine_type": b"New model"})
        self.assertFalse(v.autorun)
        self.assertEqual(v.hint, "Snapmaker New model")
        self.assertFalse(
            bonjour(SERVICES[1], "example", IP, 7125, {b"serial": b"abc", b"device_name": b"Home"}).hint
        )

    def test_unknown_sdcp_keeps_protocol_and_model(self):
        raw = {
            "Data": {"ProtocolVersion": "V3.1", "MachineName": "Elegoo Future", "MainboardID": "board123"}
        }
        f = datagram("SDCP", json.dumps(raw).encode(), IP)
        self.assertEqual(f.hint, "Elegoo Future")
        self.assertEqual(Device.found(f).adapter, "sdcp")

    def test_new_curated_model_code_only_uses_included_adapters(self):
        data = {
            "model": "V3",
            "brand": "Bambu Lab",
            "camera": "Video",
            "volume": [250] * 3,
            "adapter": "bambu-rtsp",
            "codes": ["TEST123"],
            "host": "example.invalid",
            "api_key": "ignored",
        }
        self.reader.side_effect = None
        self.reader.return_value = [data]
        result = self.library.search("Bambu Lab TEST123", lambda: True)
        self.assertEqual(result.facts.adapter, "bambu-rtsp")
        self.assertNotIn("ignored", self.library.path.read_text())
        self.assertNotIn("example.invalid", self.library.path.read_text())
