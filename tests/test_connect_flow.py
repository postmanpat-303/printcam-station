"""Walk through the actual add, preview, switch angle, connect and restart UI."""

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import urlsplit

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtCore import QTimer

from station import devices, monitor, quick, transport
from station.app import Main, application
from station.catalog import ROOT
from station.check import Check
from station.devices import Wall
from station.dialogs import Edit, Models
from station.settings import Store

from .lab import HOST, print_at, service_response


class LocalWorkshop(BaseHTTPRequestHandler):
    """Two services with separate path prefixes on one loopback address."""

    def do_GET(self):
        path = urlsplit(self.path).path
        self.server.calls.append(path)
        root, _, resource = path.removeprefix("/").partition("/")
        if (
            root not in {"first", "second"}
            or self.headers.get("Authorization")
            or self.headers.get("X-Api-Key")
        ):
            self.send_error(400)
            return
        if resource in ("webcam/", "webcam/snapshot.jpg", "webcam2/snapshot.jpg"):
            idx = 2 if root == "second" else int(resource.startswith("webcam2"))
            payload = (ROOT / "assets" / "demo" / f"{idx}-00.jpg").read_bytes()
            kind = "image/jpeg"
        else:
            if root == "first" and resource == "server/webcams/list":
                value = {
                    "result": {
                        "webcams": [
                            {"uid": "bed-01", "name": "Bed", "snapshot_url": "webcam/snapshot.jpg"},
                            {"uid": "rail-01", "name": "Side", "snapshot_url": "webcam2/snapshot.jpg"},
                        ]
                    }
                }
            elif root == "second" and resource == "api/settings":
                value = {"webcam": {"snapshot": "webcam/snapshot.jpg", "name": "Desk"}}
            elif (root == "first") == resource.startswith("api/"):
                value = None
            else:
                value = service_response("/" + resource, print_at(25 if root == "first" else 86))
            if value is None:
                self.send_error(404)
                return
            payload = json.dumps(value).encode("utf-8")
            kind = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


class FirstConnection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.store = Store(folder)
        self.store.save(Wall(scan=False, lookup=False))
        self.server = ThreadingHTTPServer((HOST, 0), LocalWorkshop)
        self.server.calls = []
        self.addCleanup(self.server.server_close)
        self.server.daemon_threads = True
        worker = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)
        for module in (devices, monitor, quick, transport):
            self.enterContext(patch.object(module, "private", lambda h: h == HOST))
        self.enterContext(patch.object(devices, "CAM_PORTS", {self.server.server_port}))
        self.base = f"http://{HOST}:{self.server.server_port}"
        self.open_wall()

    def open_wall(self):
        self.wall = Main(store=self.store)
        self.addCleanup(self.wall.close)
        self.wall.show()
        self.app.processEvents()

    def add_by_address(self, route, save=True, angle=False):
        stage = "model"
        errors = []
        deadline = time.monotonic() + 8
        address = self.base + "/" + route
        timer = QTimer()
        timer.setInterval(30)

        def drive():
            nonlocal stage
            dialog = self.app.activeModalWidget()
            if dialog is None:
                return
            if errors or time.monotonic() > deadline:
                if not errors:
                    errors.append(AssertionError(f"Timed out in {stage} at {self.server.calls[-5:]}"))
                dialog.reject()
                return
            try:
                if isinstance(dialog, Models) and stage == "model":
                    dialog.search.setText(address)
                    self.assertTrue(dialog.go.isEnabled())
                    stage = "address"
                    dialog.go.click()
                elif isinstance(dialog, Edit) and stage == "address":
                    self.assertEqual(dialog.host.text(), address)
                    self.assertEqual(dialog.method.currentData(), "moon")
                    self.assertTrue(dialog.recognize.isChecked())
                    stage = "preview"
                    # The preview runs a nested modal event loop.
                    QTimer.singleShot(0, dialog.test_button.click)
                elif isinstance(dialog, Check) and stage in ("preview", "angle"):
                    if not (dialog.state.picture and dialog.state.job and dialog.use.isEnabled()):
                        return
                    self.assertEqual(dialog.device.adapter, "moon" if route == "first" else "octo")
                    self.assertEqual(dialog.device.prefix, "/" + route)
                    self.assertEqual(dialog.listing[0].text(), "Responding")
                    self.assertEqual(dialog.listing[1].text(), "Image received")
                    if stage == "preview" and angle:
                        index = dialog.source.findText("Side")
                        self.assertGreater(index, 0)
                        stage = "angle"
                        dialog.source.setCurrentIndex(index)
                        dialog.source.activated.emit(index)
                        return
                    if angle:
                        self.assertEqual(dialog.state.active_slot, dialog.device.camera_slot)
                        self.assertTrue(dialog.device.camera_slot)
                    if save:
                        stage = "saved"
                        dialog.use.click()
                    else:
                        stage = "cancel"
                        dialog.reject()
                elif isinstance(dialog, Edit) and stage == "cancel":
                    stage = "closed"
                    dialog.reject()
            except Exception as exc:
                errors.append(exc)
                dialog.reject()

        timer.timeout.connect(drive)
        timer.start()
        try:
            self.wall.pick()
        finally:
            timer.stop()
        if errors:
            raise errors[0]
        self.assertEqual(stage, "saved" if save else "closed")

    def ready(self):
        stop = time.monotonic() + 6
        while time.monotonic() < stop:
            self.app.processEvents()
            if all(state.picture and state.job for state in self.wall.states.values()):
                break
            time.sleep(0.025)
        states = {state.d.adapter: state for state in self.wall.states.values()}
        self.assertEqual(set(states), {"moon", "octo"})
        self.assertTrue(all(s.picture and s.job for s in states.values()))
        self.assertEqual(states["octo"].job.pct, 50)
        self.assertEqual(dict(states["moon"].angles)[states["moon"].active_slot], "Side")
        self.assertNotEqual(states["moon"].picture.jpeg, states["octo"].picture.jpeg)
        return states

    def test_select_angle_recognise_second_service_and_reload(self):
        self.add_by_address("first", angle=True)
        self.add_by_address("second")
        before = self.ready()
        self.assertIn("/first/webcam2/snapshot.jpg", self.server.calls)
        self.assertIn("/second/printer/objects/query", self.server.calls)
        self.assertIn("/second/api/job", self.server.calls)
        self.wall.close()
        self.app.processEvents()
        self.open_wall()
        after = self.ready()
        self.assertEqual(before["moon"].d.camera_slot, after["moon"].d.camera_slot)
        self.assertEqual(before["octo"].d.uid, after["octo"].d.uid)
        self.wall.remove(after["moon"].d.uid, confirmed=True)
        self.assertEqual([d.adapter for d in self.store.load().devices], ["octo"])
        self.assertFalse(self.wall.assistant.online)

    def test_preview_cancel_writes_no_printer(self):
        self.add_by_address("first", save=False)
        self.assertFalse(self.wall.states)
        self.assertFalse(self.store.load().devices)
