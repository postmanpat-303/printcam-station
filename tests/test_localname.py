"""Local-only name lookups never change or connect to a printer on their own."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtTest import QTest

from station.addresschoice import AddressChoice
from station.app import Main, application
from station.devices import Wall, camera_url, service_location
from station.dialogs import Edit, Models
from station.localname import local_host, resolve, with_ip
from station.quick import hint, is_address
from station.settings import Store

NAME = "octopi.local"
IP = "192.168.3.15"


class LocalNameTests(unittest.TestCase):
    def test_strict_single_mdns_label_and_no_public_dns_fallback(self):
        for value in (
            "example.org",
            "octopi.local.example.org",
            "nested.lan.local",
            "a..local",
            "-bad.local",
            "bad-.local",
            "local",
            "anything.local@other",
            "p.local:66666",
            "p.local:0",
            "p.local:",
            "https://login:pw@p.local/cam",
            "foo.local\\share",
            "http://host/.local",
            "printer.local#section",
            "a" * 64 + ".local",
        ):
            self.assertFalse(local_host(value), value)
        with patch("socket.getaddrinfo") as dns, patch("zeroconf.Zeroconf") as zc:
            self.assertFalse(resolve("example.org"))
            dns.assert_not_called()
            zc.assert_not_called()

    def test_service_url_preserves_port_path_and_camera_query(self):
        address = "http://OctoPi.LOCAL.:8080/webcam/?action=stream"
        self.assertEqual(local_host(address), NAME)
        self.assertEqual(hint(address), "camera")
        result = with_ip(address, NAME, IP)
        self.assertEqual(camera_url(result), "http://" + IP + ":8080/webcam/?action=stream")
        self.assertEqual(hint(NAME), "octo")
        self.assertTrue(is_address("pi-45.local:7125/bg"))
        self.assertEqual(
            service_location(with_ip("pi-45.local:7125/bg", "pi-45.local", IP), "moon", 80),
            (IP, 7125, "/bg"),
        )
        self.assertRaises(ValueError, with_ip, address, "other.local", IP)
        self.assertRaises(ValueError, with_ip, address, NAME, "203.0.113.1")
        self.assertRaises(ValueError, service_location, NAME, "octo", 80)

    def test_zeroconf_ipv4_query_and_response_filtering(self):
        with patch("zeroconf.Zeroconf") as zc, patch("zeroconf.AddressResolverIPv4") as resolver:
            instance = resolver.return_value
            instance.request.return_value = True
            instance.parsed_addresses.return_value = [
                IP,
                IP,
                "8.8.8.8",
                "169.254.0.5",
                "::1",
                "10.9.8.7",
                None,
            ]
            self.assertEqual(resolve(NAME), ("10.9.8.7", IP))
            resolver.assert_called_once_with(NAME + ".")
            instance.request.assert_called_once_with(zc.return_value.__enter__.return_value, 2800)
            instance.request.return_value = False
            self.assertEqual(resolve(NAME), ())


class AddressChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = Store(tmp.name)
        store.save(Wall(scan=False, lookup=False))
        self.w = Main(store=store)

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_paste_resolve_and_review_before_connection(self):
        picker = Models(self.w)
        picker.search.setText(NAME)
        picker.proceed()
        self.assertTrue(picker.by_ip)
        self.assertEqual(picker.address, NAME)
        picker.deleteLater()
        edit = Edit(self.w, "Klipper / Moonraker", quick=True, prefill=NAME)
        edit.show()
        self.assertEqual(edit.method.currentData(), "octo")
        self.assertEqual(edit.test_button.text(), "Find local IP")
        self.assertFalse(edit.connect_button.isEnabled())
        self.assertFalse(edit.key.isEnabled())
        edit.key.setText("test")
        with patch("station.addresschoice.AddressChoice") as choice, patch("station.check.Check") as check:
            choice.return_value.exec.return_value = True
            choice.return_value.address = IP
            edit.proceed()
            check.assert_not_called()
        self.assertEqual(edit.host.text(), IP)
        self.assertFalse(edit.key.text())
        self.assertTrue(edit.connect_button.isEnabled())
        self.assertIsNone(edit.result_data)
        self.assertEqual(edit.collect()[0].ip, IP)
        self.assertFalse(self.w.wall.devices)
        edit.reject()

    def test_multiple_devices_require_a_choice_and_failure_saves_nothing(self):
        for addresses in ((IP, "10.0.0.4"), (), (IP,)):
            with patch("station.localname.resolve", return_value=addresses):
                choice = AddressChoice(self.w, NAME)
                choice.show()
                deadline = time.monotonic() + 3
                while choice.timer.isActive() and time.monotonic() < deadline:
                    QTest.qWait(8)
                self.assertFalse(choice.timer.isActive())
                self.assertEqual(choice.use.isEnabled(), len(addresses) == 1)
                if len(addresses) > 1:
                    choice.options.setCurrentIndex(1)
                    self.assertTrue(choice.use.isEnabled())
                if addresses:
                    choice.use.click()
                    self.assertEqual(choice.address, IP)
                else:
                    self.assertFalse(choice.address)
                choice.reject()
        self.assertFalse(self.w.wall.devices)

    def test_explicit_external_camera_resolution_does_not_change_printer_target(self):
        edit = Edit(self.w, "Klipper / Moonraker", quick=True, prefill=IP)
        edit.url.setText("rtsp://camera.local:8554/stream1")
        self.assertIs(edit.local_field(), edit.url)
        with patch("station.addresschoice.AddressChoice") as choice:
            choice.return_value.exec.return_value = True
            choice.return_value.address = "10.80.1.9"
            edit.try_connection()
        d, _, _ = edit.collect()
        self.assertEqual(d.ip, IP)
        self.assertEqual(d.camera, "rtsp://10.80.1.9:8554/stream1")
        edit.reject()
