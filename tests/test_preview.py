"""Send a real Qt preview to an isolated local fixture, including an alternate print service."""

import json
import os
import threading
import time
import unittest
from contextlib import ExitStack
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import urlsplit

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station.app import Main, application
from station.check import Check
from station.devices import Device
from tests.test_webcams import jpeg


class PreviewIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def test_user_approved_preview_recognizes_octo_with_manual_path_and_fresh_picture(self):
        requests = []

        class Http(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                parts = urlsplit(self.path)
                requests.append(
                    (self.path, self.headers.get("X-Api-Key"), self.headers.get("Authorization"))
                )
                code = 200
                data = {}
                if parts.path == "/lab/api/job":
                    data = {
                        "job": {"file": {"name": "part.gcode"}},
                        "progress": {"completion": 72.5},
                        "state": "Printing",
                    }
                elif parts.path == "/lab/api/printer":
                    data = {"temperature": {"tool0": {"actual": 202}, "bed": {"actual": 48}}}
                elif parts.path == "/lab/webcam/":
                    data = jpeg()
                elif parts.path != "/lab/api/settings":
                    code = 404
                body = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(code)
                self.send_header(
                    "Content-Type", "image/jpeg" if isinstance(data, bytes) else "application/json"
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        with ExitStack() as context:
            for src in ("quick", "transport", "devices", "monitor"):
                context.enter_context(
                    patch(f"station.{src}.private", side_effect=lambda x: x == "127.0.0.1")
                )
            server = context.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Http))
            thread = threading.Thread(target=server.serve_forever, args=(0.015,), daemon=True)
            thread.start()
            context.callback(thread.join, 2)
            context.callback(server.shutdown)
            d = Device("Lab", "Klipper / Moonraker", "127.0.0.1", "moon", server.server_port, prefix="/lab")
            w = Main(offline=True)
            context.callback(w.close)
            dlg = Check(w, d, "", detect=True)
            dlg.show()
            context.callback(dlg.reject)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                self.app.processEvents()
                if dlg.switched and dlg.state.job and dlg.state.picture:
                    break
                time.sleep(0.015)
            self.assertTrue(dlg.switched)
            self.assertEqual(dlg.device, replace(d, model="OctoPrint", adapter="octo"))
            self.assertEqual((dlg.state.job.pct, dlg.state.job.nozzle), (72.5, 202))
            self.assertIsNotNone(dlg.state.picture)
            self.assertTrue(dlg.use.isEnabled())
            self.assertTrue(
                all(path.startswith("/lab/") and not key and not auth for path, key, auth in requests)
            )
            self.assertTrue(any(path.startswith("/lab/printer/objects/query") for path, *_ in requests))
            self.assertTrue(any(path == "/lab/api/job" for path, *_ in requests))
