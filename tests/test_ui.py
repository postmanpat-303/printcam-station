"""Run in Qt's offscreen backend, never use a real settings folder, printer or keychain."""

import os
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station.app import Main, application
from station.devices import Found, Wall
from station.dialogs import Appearance, Edit, Models
from station.finder import Finder, Permission
from station.settings import Store
from station.smart import Facts, Result
from station.themes import DEFAULT_THEME, THEMES


class WallUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.store = Mock()
        self.store.warning = ""
        self.w = Main(offline=True, store=self.store)
        self.w.resize(1280, 920)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()
        self.store.save.assert_not_called()
        self.store.vault.get.assert_not_called()
        self.store.vault.keep.assert_not_called()

    def test_anycubic_default_cloud_has_no_network_or_credentials(self):
        with (
            patch("station.dialogs.mirror.WINDOWS", True),
            patch("station.dialogs.mirror.windows", return_value={"AnycubicSlicerNext": 42}),
        ):
            dialog = Edit(self.w, "Anycubic Kobra X")
            self.assertEqual(dialog.method.currentData(), "mirror")
            self.assertIn("Cloud Printer", dialog.hint.text())
            self.assertEqual(dialog.title.currentData(), "AnycubicSlicerNext")
            d, secret, remember = dialog.collect()
            self.assertFalse(d.ip or secret or remember)
            self.assertTrue(dialog.adjust.isEnabled())
            self.assertEqual(d.source, "AnycubicSlicerNext")
            dialog.reject()

    def test_non_windows_cloud_prompts_no_network_change(self):
        with patch("station.dialogs.mirror.WINDOWS", False):
            dialog = Edit(self.w, "Anycubic Kobra X")
            self.assertNotEqual(dialog.method.currentData(), "mirror")
            self.assertIn("cloud mode", dialog.hint.text())
            dialog.reject()

    def test_ip_quick_setup(self):
        picker = Models(self.w)
        picker.search.setText("10.2.3.4:7125")
        picker.proceed()
        self.assertTrue(picker.by_ip)
        dialog = Edit(self.w, "Klipper / Moonraker", quick=True, prefill=picker.address)
        self.assertEqual(dialog.method.currentData(), "moon")
        d, _, _ = dialog.collect()
        self.assertEqual((d.ip, d.port), ("10.2.3.4", 7125))
        self.assertTrue(d.auto_orient)
        dialog.method.setCurrentIndex(dialog.method.findData("marlin"))
        dialog.host.setText("10.2.3.5:5503")
        d, _, _ = dialog.collect()
        self.assertEqual((d.ip, d.port, d.adapter), ("10.2.3.5", 5503, "marlin"))
        dialog.reject()
        dialog = Edit(
            self.w, "Klipper / Moonraker", quick=True, prefill="http://10.2.3.4:8080/?action=stream"
        )
        self.assertEqual(dialog.method.currentData(), "camera")
        self.assertEqual(dialog.collect()[0].camera, "http://10.2.3.4:8080/?action=stream")
        dialog.reject()

    def test_theme_preview_cancel_and_confirm(self):
        self.assertEqual(self.w.wall.theme, "Standard Dark")
        dlg = Appearance(self.w)
        dlg.preview(THEMES["Synthwave"])
        self.assertEqual(self.w.theme, THEMES["Synthwave"])
        dlg.reject()
        self.assertEqual(self.w.theme, DEFAULT_THEME)
        dlg = Appearance(self.w)
        dlg.preview(THEMES["The Matrix"])
        dlg.accept()
        self.assertEqual(self.w.wall.theme, "The Matrix")

    def test_permission_is_opt_in_persistent_and_reversible(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication

        from station.dialogs import Scan

        with tempfile.TemporaryDirectory() as folder, patch("station.smart.requests.Session") as online:
            store = Store(folder)
            store.save(Wall(scan=False))
            window = Main(store=store)
            self.assertIsNone(window.wall.lookup)
            self.assertFalse(window.assistant.online)
            QTimer.singleShot(30, lambda: QApplication.activeModalWidget().no.click())
            window.ask_lookup()
            self.assertFalse(store.load().lookup)
            window.assistant.request("Sovol special")
            self.assertIn("Offline", window.assistant.results["Sovol special"].note)
            online.assert_not_called()
            scan = Scan(window)
            scan.lookup.setChecked(True)
            scan.accept()
            self.assertTrue(store.load().lookup)
            self.assertFalse(store.load().scan)
            self.assertTrue(window.assistant.online)
            scan = Scan(window)
            scan.lookup.setChecked(False)
            scan.accept()
            self.assertFalse(window.assistant.online)
            window.close()
            online.assert_not_called()

    def test_near_miss_requires_choice_and_bundled_connection_is_exact(self):
        finder = Finder(self.w, "Anycubic Kobra XX")
        self.assertIsNone(finder.fact)
        self.assertFalse(finder.go.isEnabled())
        self.assertEqual(finder.list.item(0).text(), "Anycubic Kobra X")
        finder.pick(finder.list.item(0))
        self.assertEqual(finder.fact.name, "Anycubic Kobra X")
        self.assertTrue(finder.go.isEnabled())
        self.assertEqual(finder.methods.currentData(), "Anycubic Kobra X")
        finder.reject()
        welcome = Permission(self.w)
        self.assertIsNone(welcome.decision)
        welcome.reject()
        self.assertIsNone(welcome.decision)

    def test_new_slicer_profile_recommends_a_check_without_connecting(self):
        model = "Sovol SV97 Plus"
        result = Facts(model, "OrcaSlicer", flavor="Klipper G-code")
        self.w.assistant.results[model] = Result(result)
        with patch("station.app.Monitor.start") as start:
            finder = Finder(self.w, model)
            self.assertEqual(finder.methods.currentData(), "Klipper / Moonraker")
            self.assertIn("Check", finder.note.text())
            self.assertIsNone(finder.selected)
            finder.methods.setCurrentIndex(finder.methods.findData("OctoPrint"))
            self.assertIn("OctoPrint", finder.note.text())
            finder.apply()
            self.assertEqual(finder.selected, "OctoPrint")
            start.assert_not_called()

    def test_marlin_profile_requires_user_service_and_cloud_setup_wins_on_windows(self):
        for model, flavor, expected in (
            ("Sovol SV96", "Marlin 2 G-code", ""),
            ("Anycubic Kobra 88", "Klipper G-code", "Anycubic Slicer Next"),
            ("Bambu Lab XL88", "Klipper G-code", "Bambu Studio"),
        ):
            self.w.assistant.results[model] = Result(Facts(model, "OrcaSlicer", flavor=flavor))
            with patch("station.finder.mirror.WINDOWS", True):
                finder = Finder(self.w, model)
                self.assertEqual(finder.methods.currentData(), expected)
                self.assertEqual(finder.go.isEnabled(), bool(expected))
                if not expected:
                    self.assertIn("Marlin", finder.note.text())
                finder.reject()

    def test_slice_reviews_locally_even_with_online_lookup_allowed(self):
        self.w.assistant.consent(True)
        self.addCleanup(self.w.assistant.consent, False)
        with patch.object(self.w.assistant, "request") as ask:
            finder = Finder(self.w, "Snapmaker U1", from_slice=True)
            self.assertEqual(finder.fact.name, "Snapmaker U1")
            self.assertEqual(finder.methods.currentData(), "Snapmaker U1")
            finder.reject()
            finder = Finder(self.w, "Sovol SV97 Plus", from_slice=True)
            self.assertIsNone(finder.fact)
            self.assertIn("No local match", finder.summary.text())
            ask.assert_not_called()
            finder.search()
            ask.assert_called_once_with("Sovol SV97 Plus", True)
            finder.reject()

    def test_wall_fill_and_last_page(self):
        with patch("station.app.Monitor.start") as start:
            for n in range(10):
                self.w.on_discovery(Found("Snapmaker U1", f"10.2.3.{n + 1}", 80))
            start.assert_not_called()
        self.assertEqual(self.w.pages, 3)
        self.w.select_layout(9)
        self.assertEqual(len(self.w.tiles), 9)
        self.w.change_page(1)
        self.assertEqual(len(self.w.tiles), 1)
        uid = self.w.tiles[0].state.d.uid
        self.w.toggle(uid)
        self.w.remove(uid, confirmed=True)
        self.assertIsNone(self.w.zoom)
        self.assertEqual(self.w.page, 0)
        self.assertEqual(len(self.w.tiles), 9)

    def test_bambu_pairing_gate_and_model_change(self):
        self.w.on_discovery(Found("Bambu Lab P2S", "192.168.10.13"))
        d = self.w.wall.devices[0]
        self.assertTrue(self.w.states[d.uid].locked)
        self.assertFalse(self.w.workers)
        dlg = Edit(self.w, d.model, d)
        dlg.validate()
        self.assertFalse(dlg.result_data)
        self.w.secrets[d.uid] = "test-value"
        dlg = Edit(self.w, d.model, d)
        self.assertTrue(dlg.same())
        dlg.host.setText("192.168.10.14")
        self.assertFalse(dlg.same())
        dlg.validate()
        self.assertFalse(dlg.result_data)
        dlg.key.setText("new-value")
        dlg.validate()
        self.assertEqual(dlg.result_data[2], "new-value")
        self.assertEqual(dlg.result_data[1].ip, "192.168.10.14")
        self.assertFalse(dlg.result_data[1].pin)

    def test_model_search_and_demo_isolation(self):
        picker = Models(self.w)
        picker.search.setText("a1mini")
        self.assertGreaterEqual(picker.results.count(), 1)
        picker.proceed()
        self.assertEqual(picker.model, "Bambu Lab A1 mini")
        self.w.toggle_demo()
        self.assertEqual(len(self.w.tiles), 4)
        self.assertFalse(self.w.wall.devices)

        self.assertFalse(self.w.workers)
        self.w.toggle(self.w.samples[0].d.uid)
        self.assertEqual(len(self.w.tiles), 1)
        self.w.leave()
        self.assertEqual(len(self.w.tiles), 4)
