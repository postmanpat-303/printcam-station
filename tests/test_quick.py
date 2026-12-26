"""Quick setup never needs a network sweep, a saved key, or a relay service."""

import os
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from station.app import Main, application
from station.check import Check, PreviewMonitor
from station.devices import Device, Found, Wall
from station.dialogs import Edit, Models, Scan
from station.klipper import PRIMARY
from station.monitor import Monitor
from station.quick import already_on_wall, alternate, can_recognize, hint, is_address
from station.settings import Store
from station.telemetry import Job
from station.transport import AccessRequired, Unsupported

IP = "192.168.10.31"
MOON = Device(PRIMARY, PRIMARY, IP, "moon", 7125)
OCTO = Device("OctoPrint", "OctoPrint", IP, "octo", 5000)
SNAP = Found("Snapmaker U1", IP, 80)
P2S = Found("Bambu Lab P2S", "192.168.10.33", 8883)
OCTO_REPLY = {"state": "Printing", "job": {}, "progress": {}}
MOON_REPLY = {"result": {"status": {"print_stats": {"state": "printing"}}}}


class QuickAddressTests(unittest.TestCase):
    def test_is_address_and_hints_are_suggestions_only(self):
        for text, kind in (
            (IP, ""),
            (IP + ":5000", "octo"),
            ("http://" + IP + "/octoprint", "octo"),
            (IP + ":7127/server", "moon"),
            (IP + ":8080/?action=stream", "camera"),
            (IP + "/snapshot.jpg", "camera"),
            ("http://" + IP + "/STREAM", "camera"),
            ("http://example.test/video", ""),
            ("http://bad@" + IP + "/stream", ""),
            (IP + ":999999/stream", ""),
            (IP + "/private/secret", ""),
        ):
            self.assertTrue(is_address(text))
            self.assertEqual(hint(text), kind)
        for text in ("MK4", "A1 mini", "Voron 2.4", "Anycubic Kobra X"):
            self.assertFalse(is_address(text))

    def test_wall_shortcut_obeys_host_port_path_and_ambiguity(self):
        second = replace(MOON, prefix="/two")
        self.assertIs(already_on_wall(IP, [OCTO]), OCTO)
        self.assertIsNone(already_on_wall(IP, [OCTO, MOON]))
        self.assertIsNone(already_on_wall(IP + ":5001", [OCTO]))
        self.assertIs(already_on_wall(IP + ":5000", [OCTO, MOON]), OCTO)
        self.assertIs(already_on_wall("http://" + IP + ":7125/two", [MOON, second]), second)
        self.assertIsNone(already_on_wall("http://a@" + IP, [OCTO]))
        self.assertIsNone(already_on_wall(IP + "/stream", [OCTO]))

    def test_optional_check_may_only_change_protocol(self):
        for d, reply, expected, path in (
            (replace(MOON, prefix="/west", name="Workspace"), OCTO_REPLY, "octo", "/api/job"),
            (OCTO, MOON_REPLY, "moon", "/printer/objects/query?print_stats=state"),
        ):
            with patch("station.quick.Local") as client:
                client.return_value.json.return_value = reply
                other = alternate(d)
                client.assert_called_once_with(other)
                client.return_value.json.assert_called_once_with(path)
                self.assertEqual(
                    (d.ip, d.port, d.prefix, d.uid), (other.ip, other.port, other.prefix, other.uid)
                )
                self.assertEqual(other.adapter, expected)
                if d.name != d.model:
                    self.assertEqual(other.name, d.name)
        for value in (None, {}, {"state": "idle"}, {"state": "ok", "progress": [], "job": {}}):
            with patch("station.quick.Local") as client:
                client.return_value.json.return_value = value
                self.assertIsNone(alternate(MOON))

    def test_recognition_excludes_keys_remembered_or_branded_printers(self):
        for d, key in (
            (MOON, "key"),
            (replace(MOON, automatic=True), ""),
            (replace(MOON, saved=True), ""),
            (replace(MOON, identity="f" * 64), ""),
            (replace(MOON, model="Snapmaker U1"), ""),
            (replace(MOON, camera_slot="a" * 64), ""),
        ):
            self.assertFalse(can_recognize(d, key))

    def test_preview_stops_after_an_access_denial_or_network_failure(self):
        for error in (AccessRequired(), TimeoutError(), ConnectionError()):
            preview = PreviewMonitor(MOON, "", True)
            with (
                patch.object(Monitor, "status", side_effect=error),
                patch("station.check.alternate") as recognize,
                self.assertRaises(type(error)),
            ):
                preview.status()
            recognize.assert_not_called()

    def test_auto_check_only_once_and_only_on_incompatible_reply(self):
        preview = PreviewMonitor(MOON, "", True)
        with (
            patch.object(Monitor, "status", side_effect=Unsupported()),
            patch("station.check.alternate", return_value=OCTO) as recognize,
            patch.object(preview.done, "wait", return_value=True),
        ):
            preview.status()
            self.assertEqual(preview.drain()["alternative"], OCTO)
            with self.assertRaises(Unsupported):
                preview.status()
            recognize.assert_called_once()
        preview = PreviewMonitor(MOON, "", True)
        preview.job(Job("Idle"))
        with (
            patch.object(Monitor, "status", side_effect=ValueError()),
            patch("station.check.alternate") as recognize,
            self.assertRaises(ValueError),
        ):
            preview.status()
        recognize.assert_not_called()


class QuickWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.store.save(Wall(scan=False, lookup=False))
        mock = patch("station.monitor.Monitor.start")
        mock.start()
        self.addCleanup(mock.stop)
        self.w = Main(store=self.store)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_local_ip_paste_stays_away_from_profile_lookup(self):
        picker = Models(self.w)
        picker.search.setText("http://" + IP + ":5000/")
        self.assertTrue(picker.go.isEnabled())
        self.assertFalse(picker.alternate.isHidden())
        self.assertTrue(picker.find_profile.isHidden())
        picker.go.click()
        self.assertTrue(picker.by_ip)
        self.assertFalse(picker.finder)
        edit = Edit(self.w, PRIMARY, quick=True, prefill=picker.address)
        self.assertEqual(edit.method.currentData(), "octo")
        self.assertEqual(edit.collect()[0].port, 5000)
        edit.reject()
        picker = Models(self.w)
        picker.search.setText("Unknown model that might exist")
        self.assertTrue(picker.go.isEnabled())
        picker.select_service("moon")
        self.assertEqual(picker.model, PRIMARY)

    def test_quick_paste_and_explicit_service_choice(self):
        q = Edit(self.w, PRIMARY, quick=True)
        q.show()
        self.assertFalse(q.key.isVisible())
        self.assertTrue(q.recognize.isVisible())
        q.use_key.click()
        self.assertTrue(q.key.isVisible())
        self.assertFalse(q.recognize.isVisible())
        q.key.setText("temporary-only")
        q.host.setText(IP + ":5000")
        q.host.textEdited.emit(q.host.text())
        self.assertFalse(q.key.text())
        self.assertEqual(q.method.currentData(), "octo")
        q.method.activated.emit(q.method.currentIndex())
        self.assertFalse(q.recognize.isChecked())
        q.host.textEdited.emit(IP + ":7125")
        self.assertEqual(q.method.currentData(), "octo")
        q.reject()
        q = Edit(self.w, PRIMARY, quick=True)
        path = IP + ":8080/?action=stream"
        q.host.setText(path)
        q.host.textEdited.emit(path)
        self.assertEqual(q.method.currentData(), "camera")
        self.assertEqual(q.collect()[0].camera, "http://" + path)
        q.reject()

    def test_known_camera_shortcut_does_not_duplicate_a_printer(self):
        self.w.on_discovery(SNAP)
        q = Edit(self.w, PRIMARY, quick=True, prefill=IP)
        self.assertFalse(q.known.isHidden())
        q.known.click()
        self.assertEqual(q.result_data, ("existing", self.w.wall.devices[0].uid))
        self.assertEqual(len(self.w.wall.devices), 1)

    def test_preview_showing_an_alternative_discards_first_service(self):
        dlg = Check(self.w, MOON, "", detect=True)
        initial = dlg.worker
        initial.post(alternative=replace(OCTO, port=MOON.port), status_error="old")
        dlg.refresh()
        self.assertTrue(initial.done.is_set())
        self.assertEqual(dlg.device.adapter, "octo")
        self.assertFalse(dlg.state.status_error)
        self.assertTrue(dlg.switched)
        self.assertFalse(dlg.worker.recognize)
        self.assertIn("OctoPrint", dlg.service_note.text())
        dlg.reject()

    def test_live_discovery_never_pauses_behind_its_own_dialog(self):
        seen = []

        def arrive():
            dlg = QApplication.activeModalWidget()
            self.w.received.put((self.w.scan_epoch, SNAP))
            self.w.received.put((self.w.scan_epoch, P2S))
            self.w.tick()
            dlg.refresh_list()
            seen.append(dlg.results.count())
            dlg.results.setCurrentRow(1)
            seen.append(dlg.open.text())
            dlg.results.setCurrentRow(0)
            dlg.visit()
            if dlg.isVisible():
                dlg.reject()

        QTimer.singleShot(20, arrive)
        QTimer.singleShot(
            250,
            lambda: QApplication.activeModalWidget().reject() if QApplication.activeModalWidget() else None,
        )
        self.w.discovery()
        self.assertEqual(seen, [2, "Set up"])
        self.assertEqual(self.w.zoom, self.w.wall.devices[0].uid)
        self.w.remove(self.w.zoom, confirmed=True)
        self.assertEqual(len(self.w.sightings), 1)

    def test_discovery_untouched_consent_and_explicit_settings(self):
        self.w.wall.lookup = None
        scan = Scan(self.w)
        scan.accept()
        self.assertIsNone(self.w.wall.lookup)
        scan = Scan(self.w)
        scan.enabled.setChecked(True)
        self.assertTrue(scan.dirty())
        self.assertFalse(scan.ip.isEnabled())
        with patch("station.app.Discovery") as scanner:
            scan.apply()
            scanner.return_value.start.assert_called_once()
        self.assertTrue(self.store.load().scan)
        self.assertFalse(scan.dirty())
        self.assertTrue(scan.timer.isActive())
        scan.reject()
