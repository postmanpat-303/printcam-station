"""Several printers can live on one print server. Keep paths, tiles and keys separate."""

import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

from station.devices import Device, Found, Wall, service_location, token
from station.discovery import SERVICES, bonjour
from station.settings import Store, vault_id
from station.transport import Local

HOST = "192.168.9.9"
KLIPPER = "Klipper / Moonraker"


class ServiceRoutes(unittest.TestCase):
    def test_pasted_server_addresses(self):
        for addr, expected_port, prefix in [
            (HOST, 7125, ""),
            (HOST + ":7126/", 7126, ""),
            ("http://" + HOST + "/printer-a/", 80, "/printer-a"),
            (HOST + ":80/workshop/Moonraker_2", 80, "/workshop/Moonraker_2"),
            (HOST + "/klipper", 7125, "/klipper"),
        ]:
            with self.subTest(addr=addr):
                self.assertEqual(service_location(addr, "moon", 7125), (HOST, expected_port, prefix))
        self.assertEqual(service_location(HOST + ":5071", "marlin", 0), (HOST, 5071, ""))

    def test_reject_ambiguous_routes(self):
        for part in (
            "//abc",
            "/.hidden",
            "/../api",
            "/test/../printer",
            "/%20folder",
            "/a?api_key=x",
            "/printer#fields",
            "/one\\part",
            "/path@host",
            "/a//b",
            "/a/b/c/d/e",
            "/folder\r\n",
            "/printer/ /x",
            "/printer#",
            "/printer?",
        ):
            with self.subTest(part=part):
                if part.strip() == part:
                    self.assertRaises(ValueError, service_location, HOST + part, "moon", 7125)
                self.assertRaises(ValueError, Found(KLIPPER, HOST, prefix=part).validate)
        for adapter in ["bambu-jpeg", "kobra", "snap", "sdcp", "prusa", "flash"]:
            self.assertRaises(ValueError, service_location, HOST + "/octoprint", adapter, 80)

    def test_announced_paths_persist_and_remove_independently(self):
        a, b = (
            bonjour(
                SERVICES[2],
                f"host {n}",
                HOST,
                80,
                {b"path": f"/octo{n}/".encode(), b"model": b"Host single board computer"},
            )
            for n in (1, 2)
        )
        self.assertEqual(a.prefix, "/octo1")
        self.assertFalse(a.hint)
        self.assertNotEqual(a.alias, b.alias)
        w = Wall()
        self.assertEqual(w.discover(a)[0], "added")
        self.assertEqual(w.discover(b)[0], "added")
        self.assertEqual(w.discover(b)[0], "known")
        self.assertNotEqual(w.devices[0].name, w.devices[1].name)
        with tempfile.TemporaryDirectory() as td:
            store = Store(td)
            store.save(w)
            self.assertEqual(w, store.load())
        w.forget(w.devices[0])
        self.assertEqual(w.discover(a)[0], "hidden")
        self.assertEqual(w.discover(b)[0], "known")
        self.assertEqual(w.devices[0].prefix, "/octo2")

    def test_bound_service_uses_only_its_prefix(self):
        record = bonjour(SERVICES[1], "Moonraker Fixture", HOST, 7125, {b"route_prefix": b"/left"})
        d = Device.found(record)
        self.assertEqual(d.prefix, "/left")
        other = replace(d, prefix="/right")
        self.assertFalse(d.same_secret_target(other))
        self.assertNotEqual(vault_id(d), vault_id(other))
        api = Local(d, "example")
        self.addCleanup(api.close)
        self.assertEqual(api.base, f"http://{HOST}:7125/left")
        with patch.object(api.http, "request") as get:
            with (
                self.assertRaises(ValueError),
                api.open(f"http://{HOST}:7125/right/printer/info", api=True),
            ):
                pass
            get.assert_not_called()
        self.assertIsNone(bonjour(SERVICES[1], "printer", HOST, 7125, {b"route_prefix": b"//bad"}))
        self.assertIsNone(bonjour(SERVICES[2], "printer", HOST, 80, {b"path": b"/\xff"}))

    def test_same_host_ambiguous_move_keeps_saved_identity(self):
        beacon = Found(KLIPPER, HOST, 7125, token("moon", "aaa"), prefix="/one")
        w = Wall()
        _, d = w.discover(beacon)
        self.assertEqual(w.discover(replace(beacon, prefix="/two"))[0], "known")
        self.assertEqual(w.devices, [d])
        self.assertEqual(w.discover(Found("Snapmaker U1", HOST, 80))[0], "added")

    def test_v1_upgrade_is_non_destructive_and_vault_names_are_unchanged(self):
        d = replace(Device.found(Found(KLIPPER, HOST)), saved=True)
        old = {k: v for k, v in asdict(d).items() if k not in {"camera_slot", "prefix"}}
        data = json.dumps(
            {
                "version": 1,
                "devices": [old],
                "scan": False,
                "lookup": False,
                "theme": "Synthwave",
                "capacity": 6,
            }
        )
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            original = folder / "station-v1.json"
            original.write_text(data)
            store = Store(folder)
            wall = store.load()
            self.assertFalse(store.readonly)
            self.assertEqual(wall, Wall([d], scan=False, lookup=False, theme="Synthwave", capacity=6))
            self.assertFalse(store.path.exists())
            self.assertEqual(vault_id(d), token(d.uid, json.dumps([HOST, "moon", 7125, KLIPPER, ""])))
            wall.capacity = 9
            self.assertTrue(store.save(wall))
            self.assertEqual(original.read_text(), data)
            self.assertEqual(Store(folder).load(), wall)
            store.path.write_text("invalid")
            recovered = Store(folder)
            self.assertEqual(recovered.load().devices, [])
            self.assertTrue(recovered.readonly)
