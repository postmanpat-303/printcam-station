"""PrusaLink discovery, normal API interoperability and isolation of access details."""

import json
import os
import tempfile
import threading
import unittest
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station import telemetry as tm
from station.activity import Activity
from station.app import Main, application
from station.devices import Device, Wall
from station.dialogs import Edit
from station.discovery import bonjour
from station.settings import Store, vault_id
from station.state import State
from station.transport import AccessRequired, Local

SERVICE = "_prusalink._tcp.local."
IP = "192.168.10.35"
ANNOUNCEMENT = bonjour(SERVICE, "Workshop printer." + SERVICE, IP, 80, {})
DEVICE = Device.found(ANNOUNCEMENT)


class PrusaLinkTests(unittest.TestCase):
    def test_only_announced_prusalink_is_offered_and_needs_setup(self):
        self.assertEqual(ANNOUNCEMENT.model, "PrusaLink")
        self.assertNotIn("Workshop", ANNOUNCEMENT.identity)
        self.assertFalse(ANNOUNCEMENT.autorun)
        self.assertFalse(DEVICE.ready(""))
        self.assertIsNone(bonjour(SERVICE, "x", IP, 8080, {}))
        self.assertIsNone(bonjour(SERVICE, "x", "127.0.0.1", 80, {}))
        wall = Wall()
        self.assertEqual(wall.discover(ANNOUNCEMENT)[0], "added")
        self.assertEqual(wall.discover(ANNOUNCEMENT)[0], "known")
        self.assertEqual(len(wall.devices), 1)

    def test_api_key_and_digest_users_have_separate_vault_records(self):
        a, b = replace(DEVICE, prusa_user="User A"), replace(DEVICE, prusa_user="User B")
        for other in (DEVICE, b):
            self.assertNotEqual(vault_id(a), vault_id(other))
            self.assertFalse(a.same_secret_target(other))
        for bad in ["guest\nuser", 'guest"', "guest:", " "]:
            with self.assertRaises(ValueError):
                replace(a, prusa_user=bad).validation()
        with self.assertRaises(ValueError):
            replace(a, model="OctoPrint", adapter="octo").validation()
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            saved = store.vault.keep(a, "example-password", False)
            self.assertTrue(store.save(Wall(devices=[saved])))
            self.assertNotIn("example-password", store.path.read_text())
            self.assertEqual(store.load().devices[0].prusa_user, "User A")
            self.assertEqual(store.vault.get(b), "")
            self.assertEqual(store.vault.get(a), "example-password")

    def test_printer_needs_attention_is_a_distinct_report(self):
        from datetime import datetime

        data = {
            "printer": {
                "state": "PRINTING",
                "temp_nozzle": 202,
                "target_nozzle": 206,
                "temp_bed": 61,
                "target_bed": 60,
            },
            "job": {"progress": 14, "time_remaining": 421, "time_printing": 68},
        }
        job = tm.prusa(data)
        self.assertEqual((job.elapsed, job.nozzle_target, job.bed_target), (68, 206, 60))
        log = Activity()
        state = State(DEVICE, job=job, updated=1)
        log.observe(state, 2, datetime.now())
        data["printer"]["state"] = "ATTENTION"
        state.job = tm.prusa(data)
        self.assertEqual(log.observe(state, 3, datetime.now())[0].kind, "attention")
        self.assertIn("attention", log.issues[DEVICE.uid])

    def test_http_digest_is_confined_to_local_printer_requests(self):
        calls = []

        class Service(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                auth = self.headers.get("Authorization", "")
                calls.append((self.path, auth, self.headers.get("X-Api-Key", "")))
                if self.path.startswith("/api") and not auth:
                    self.send_response(401)
                    self.send_header(
                        "WWW-Authenticate", 'Digest realm="PrusaLink", nonce="local-test", qop="auth"'
                    )
                    self.end_headers()
                else:
                    body = json.dumps({"printer": {"state": "IDLE"}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

        with ThreadingHTTPServer(("127.0.0.1", 0), Service) as service:
            threading.Thread(target=service.serve_forever, args=(0.01,), daemon=True).start()
            d = replace(DEVICE, ip="127.0.0.1", port=service.server_port, confirmed=True, prusa_user="user")
            client = Local(d, "example-password")
            self.addCleanup(client.close)
            try:
                with patch("station.transport.private", side_effect=lambda h: h == "127.0.0.1"):
                    self.assertEqual(client.json("/api/v1/status")["printer"]["state"], "IDLE")
                    with client.open(client.base + "/snapshot"):
                        pass
                    self.assertTrue(calls[1][1].startswith("Digest "))
                    self.assertEqual(calls[-1], ("/snapshot", "", ""))
                    self.assertNotIn("example-password", repr(calls))
                    self.assertTrue(all(not key for _, _, key in calls))
                    # An ordinary key owner must never be silently switched to Digest.
                    other = Local(replace(d, prusa_user=""), "example-api-key")
                    self.addCleanup(other.close)
                    with self.assertRaises(AccessRequired):
                        other.json("/api/v1/status")
                    self.assertEqual(calls[-1], ("/api/v1/status", "", "example-api-key"))
            finally:
                service.shutdown()


class PrusaSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        self.w = Main(offline=True)
        self.w.on_discovery(ANNOUNCEMENT)
        self.d = self.w.wall.devices[0]

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def test_new_login_prompt_is_explicit_and_never_reuses_password(self):
        edit = Edit(self.w, self.d.model, self.d)
        self.assertEqual(edit.login.currentData(), "digest")
        self.assertIsNone(edit.collect())
        edit.username.setText("test-user")
        edit.key.setText("sample-password")
        d, key, persist = edit.collect()
        self.assertTrue(d.confirmed)
        self.assertTrue(d.ready(key))
        self.assertFalse(persist)
        self.assertEqual(d.prusa_user, "test-user")
        edit.login.setCurrentIndex(1)
        self.assertFalse(edit.key.text())
        edit.reject()
        self.w.secrets[d.uid] = key
        edit = Edit(self.w, d.model, d)
        self.assertTrue(edit.same())
        self.assertEqual(edit.collect()[1], key)
        edit.username.setText("other-user")
        self.assertFalse(edit.same())
        self.assertIsNone(edit.collect())
        edit.reject()

    def test_existing_api_configuration_stays_an_api_key(self):
        existing = replace(self.d, confirmed=True, automatic=False)
        self.w.secrets[existing.uid] = "test-api-key"
        edit = Edit(self.w, existing.model, existing)
        self.assertEqual(edit.login.currentData(), "key")
        self.assertEqual(edit.collect()[1], "test-api-key")
        edit.login.setCurrentIndex(0)
        edit.username.setText("user")
        self.assertFalse(edit.same())
        self.assertIsNone(edit.collect())
        edit.reject()
