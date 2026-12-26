"""Standalone Duet object model fixtures. No printer or live credentials needed."""

import json
import os
import threading
import unittest
from contextlib import closing
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from station import duet
from station.app import Main, application
from station.devices import Device, expected_reports, expected_video, service_location
from station.dialogs import Edit
from station.monitor import polling
from station.transport import AccessRequired, Local, Unsupported

IP = "192.168.3.8"
MODEL = "Duet / RepRapFirmware"
D = Device("Tool changer", MODEL, IP, "rrf", 80)
INFO = {"fileName": "0:/gcodes/a/gear.gcode", "size": 1200, "numLayers": 75}
TOOLS = [{"number": 2, "heaters": [1]}, {"number": 0, "heaters": [2]}]
HEATERS = [
    {"current": 61.3, "state": "active", "active": 60},
    {"current": 215.2, "state": "active", "active": 215},
    {"current": 130.5, "state": "standby", "standby": 130, "active": 210},
]


def sample():
    return {
        "state": {"status": "processing", "currentTool": 2},
        "job": {
            "duration": 129,
            "filePosition": 300,
            "timesLeft": {"file": 620, "slicer": 545},
            "layer": 17,
        },
        "heat": {"heaters": HEATERS},
        "seqs": {"heat": 1, "tools": 2, "job": 4},
    }


class DuetTests(unittest.TestCase):
    def setUp(self):
        self.live = sample()
        self.responses = {
            duet.LIVE: self.live,
            duet.HEAT: {"bedHeaterMapping": [[0]]},
            duet.TOOLS: TOOLS,
            duet.FILE: INFO,
        }
        self.calls = []
        self.api = SimpleNamespace(d=D, json=self.query)

    def query(self, path):
        self.calls.append(path)
        v = self.responses[path]
        if isinstance(v, Exception):
            raise v
        return {"result": v}

    def test_file_thermal_mapping_and_caching(self):
        job = polling(self.api)
        self.assertEqual(
            (job.state, job.name, job.pct, job.layer, job.layers), ("Printing", "gear.gcode", 25, 17, 75)
        )
        self.assertEqual((job.remaining, job.elapsed, job.estimated), (545, 129, True))
        self.assertEqual((job.nozzle, job.nozzle_target, job.bed, job.bed_target), (215.2, 215, 61.3, 60))
        self.assertEqual(job.tool, 3)
        self.assertEqual(
            [(t.number, t.actual, t.target) for t in job.heaters], [(1, 130.5, 130), (3, 215.2, 215)]
        )
        self.assertEqual(set(self.calls), {duet.LIVE, duet.HEAT, duet.TOOLS, duet.FILE})
        self.calls.clear()
        self.live["job"]["filePosition"] = 600
        self.live["state"]["status"] = "paused"
        other = polling(self.api)
        self.assertEqual((other.state, other.pct), ("Paused", 50))
        self.assertEqual(self.calls, [duet.LIVE])

    def test_missing_optional_metadata_cannot_invent_a_tool_or_wrong_heater(self):
        self.responses[duet.FILE] = Unsupported()
        self.responses[duet.TOOLS] = ConnectionError()
        self.responses[duet.HEAT] = {"bedHeaters": [-1, 0]}
        job = polling(self.api)
        self.assertEqual((job.bed, job.nozzle, job.pct, job.name), (61.3, None, None, ""))
        self.assertFalse(job.heaters)
        self.assertEqual(job.layer, 17)
        self.assertEqual(job.state, "Printing")

    def test_no_file_carry_over_after_a_new_job_or_position_reset(self):
        polling(self.api)
        self.responses[duet.FILE] = {"fileName": "2.gcode", "size": 500}
        self.live["job"]["filePosition"] = 25
        self.assertEqual(polling(self.api).name, "2.gcode")
        self.responses[duet.FILE] = {"fileName": "3.gcode", "size": 250}
        self.live["seqs"]["job"] += 1
        self.assertEqual(polling(self.api).pct, 10)
        self.live["state"]["status"] = "idle"
        job = polling(self.api)
        self.assertEqual((job.name, job.pct, job.elapsed, job.remaining), ("", None, None, None))
        self.assertNotIn(duet.FILE, self.api.duet_cache)

    def test_simulation_disconnected_and_untrusted_state(self):
        for raw, expected in [
            ("simulating", "Simulating"),
            ("halted", "Error"),
            ("off", "Offline"),
            ("idle", "Idle"),
        ]:
            self.live["state"]["status"] = raw
            job = polling(self.api)
            self.assertEqual(job.state, expected)
            self.assertIsNone(job.pct)
            self.assertIsNone(job.layer)
        self.assertNotIn(duet.FILE, self.calls)
        for raw in ("Unknown text", {}, 7, False):
            self.live["state"]["status"] = raw
            self.assertRaises(Unsupported, polling, self.api)
        self.responses[duet.LIVE] = AccessRequired("Denied")
        self.assertRaisesRegex(AccessRequired, "login", polling, self.api)

    def test_invalid_heater_mappings_stay_blank(self):
        self.assertEqual(duet.readings(HEATERS, -1), (None, None))
        self.assertEqual(duet.readings(HEATERS, False), (None, None))
        self.assertEqual(duet.readings([{"state": "fault", "current": 77}], 0), (None, None))
        self.assertEqual(duet.readings([{"state": "off", "current": 31, "active": 110}], 0), (31, None))
        self.assertEqual(duet.bed_index({"bedHeaterMapping": [[-1], [3, 4]]}), 3)
        self.live["state"]["currentTool"] = -1
        self.live["job"]["timesLeft"] = {"file": 490}
        self.live["job"]["filePosition"] = 4500
        job = polling(self.api)
        self.assertIsNone(job.nozzle)
        self.assertIsNone(job.tool)
        self.assertIsNone(job.pct)
        self.assertEqual(job.remaining, 490)

    def test_real_http_only_gets_known_rr_model_keys(self):
        requests = []
        responses = self.responses

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                requests.append(
                    (self.path, self.headers.get("Authorization"), self.headers.get("X-Api-Key"))
                )
                data = json.dumps({"result": responses[self.path]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            try:
                d = replace(D, ip="127.0.0.1", port=server.server_port)
                with (
                    patch("station.transport.private", side_effect=lambda host: host == "127.0.0.1"),
                    closing(Local(d)) as api,
                ):
                    job = polling(api)
                    self.assertEqual(job.pct, 25)
            finally:
                server.shutdown()
                thread.join(3)
        self.assertEqual(len(requests), 4)
        self.assertTrue(all(path.startswith("/rr_model?") and not a and not b for path, a, b in requests))

    def test_ui_manual_ip_only_or_with_separate_camera(self):
        self.assertEqual(service_location("http://" + IP, "rrf", 80), (IP, 80, ""))
        self.assertFalse(expected_video(D))
        self.assertTrue(expected_reports(D))
        self.assertTrue(D.validation())
        app = application()
        w = Main(offline=True)
        edit = Edit(w, "Klipper / Moonraker", quick=True, prefill=IP)
        try:
            edit.method.setCurrentIndex(edit.method.findData("rrf"))
            edit.show()
            app.processEvents()
            self.assertFalse(edit.key_box.isVisible())
            self.assertTrue(edit.url_box.isVisible())
            self.assertEqual(edit.collect()[0].adapter, "rrf")
            edit.url.setText("http://192.168.3.9/live.mjpg")
            self.assertTrue(expected_video(edit.collect()[0]))
        finally:
            edit.reject()
            w.close()
            w.deleteLater()
            app.processEvents()
