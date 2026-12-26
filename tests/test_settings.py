import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

from station.devices import Device, Found, Wall
from station.settings import Store, Vault, vault_id

DEVICE = replace(Device.found(Found("Bambu Lab P2S", "192.168.10.3")), confirmed=True)
SECRET = "example-access-code"


class Memory:
    def __init__(self):
        self.items = {}

    def set_password(self, service, key, password):
        self.items[service, key] = password

    def get_password(self, service, key):
        return self.items.get((service, key))

    def delete_password(self, service, key):
        del self.items[service, key]


class SettingsTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.folder = Path(td.name)
        self.native = Memory()
        self.store = Store(self.folder, Vault(lambda: self.native))

    def test_remember_uses_vault_and_device_binding(self):
        updated = self.store.vault.keep(DEVICE, SECRET, True)
        self.assertTrue(updated.saved)
        self.assertTrue(self.store.save(Wall([updated], scan=False, theme="Deep Sea", capacity=6)))
        self.assertNotIn(SECRET, self.store.path.read_text())
        other = Store(self.folder, Vault(lambda: self.native))
        w = other.load()
        self.assertEqual((w.scan, w.theme, w.capacity), (False, "Deep Sea", 6))
        self.assertEqual(other.vault.get(w.devices[0]), SECRET)
        for kwargs in [
            {"ip": "192.168.10.5"},
            {"serial": "new"},
            {"model": "Bambu Lab A1"},
            {"port": 8080},
            {"uid": "1" * 32},
        ]:
            different = replace(updated, **kwargs)
            self.assertNotEqual(vault_id(updated), vault_id(different))
            self.assertFalse(updated.same_secret_target(different))
            self.assertFalse(other.vault.get(different))
        self.assertTrue(other.vault.remove(updated))
        self.assertFalse(self.native.items)
        self.assertFalse(other.vault.get(updated))

    def test_keyring_unavailable_stays_only_for_session(self):
        provider = Mock(side_effect=RuntimeError("vault unavailable"))
        v = Vault(provider)
        saved = v.keep(DEVICE, SECRET, True)
        self.assertFalse(saved.saved)
        self.assertEqual(v.get(saved), SECRET)
        self.assertEqual(Vault(provider).get(saved), "")
        self.assertFalse(v.remove(replace(saved, saved=True)))

    def test_explicit_session_only_never_touches_vault(self):
        provider = Mock()
        v = Vault(provider)
        cfg = v.keep(DEVICE, SECRET, False)
        self.assertFalse(cfg.saved)
        self.assertEqual(v.get(cfg), SECRET)
        self.assertTrue(v.remove(cfg))
        provider.assert_not_called()

    def test_unrecognised_settings_retained(self):
        for text in ['{"version":123}', "garbled", '{"version":1,"devices":[{}]}']:
            self.store.path.write_text(text)
            store = Store(self.folder)
            wall = store.load()
            self.assertTrue(store.readonly)
            self.assertFalse(wall.scan)
            self.assertFalse(store.save(wall))
            self.assertEqual(store.path.read_text(), text)

    def test_atomic_save_error(self):
        self.store.save(Wall([DEVICE]))
        original = self.store.path.read_bytes()
        with patch("station.settings.os.replace", side_effect=OSError()):
            self.assertFalse(self.store.save(Wall()))
        self.assertEqual(self.store.path.read_bytes(), original)
        self.assertEqual(list(self.folder.iterdir()), [self.store.path])

    def test_preview_migration_skips_incomplete_records(self):
        row = {"name": "Test", "kind": "Snapmaker", "ip": "10.1.1.8"}
        prev = self.folder / "devices.json"
        contents = json.dumps(
            [
                {},
                row,
                {"name": "unavailable", "kind": "P2S"},
                row,
                {"name": "Two", "kind": "Snapmaker", "ip": "10.1.1.10"},
            ]
        )
        prev.write_text(contents)
        wall = self.store.migrate()
        self.assertEqual([d.name for d in wall.devices], ["Test", "Two"])
        self.assertIn("Skipped 3", self.store.warning)
        self.assertEqual(prev.read_text(), contents)
        self.assertEqual(wall, self.store.load())
