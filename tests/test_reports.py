import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch

from station import telemetry as tm
from station.bambu import Reports
from station.devices import Device, Found
from station.kobra import allowed, snapshot
from station.monitor import Monitor, Picture, polling
from station.transport import AccessRequired, Unsupported

IP = "192.168.10.24"
SNAP = Device.found(Found("Snapmaker U1", IP))


class ReportsTests(unittest.TestCase):
    def test_numeric_display(self):
        for v in [True, None, "nan", "-inf", "inf", "-1", {}, 10**999]:
            self.assertIsNone(tm.number(v))
        self.assertEqual(tm.job("Running", 32, r"m:\folder\part.gcode", seconds=3601).duration, "1h 01m")
        self.assertEqual(tm.file_name("folder/part\u202ecopy\n"), "partcopy")
        self.assertEqual(tm.job("finish", 32, seconds=999).pct, 100)
        self.assertIsNone(tm.job("Operational", 38, "old", layer=40, seconds=2).layer)
        self.assertIsNone(tm.job("Paused", 160).pct)
        self.assertRaises(ValueError, tm.job, "")

    def test_moonraker_and_snapmaker(self):
        data = {
            "print_stats": {
                "state": "printing",
                "filename": "folder/spool.gcode",
                "info": {"current_layer": 4, "total_layer": 40},
            },
            "display_status": {"progress": 0.43},
            "heater_bed": {"temperature": 55.0},
        }
        state = tm.moon({"result": {"status": data}})
        self.assertEqual(
            (state.name, state.pct, state.layer, state.layers, state.bed), ("spool.gcode", 43, 4, 40, 55)
        )
        data["virtual_sdcard"] = {"progress": 0}
        self.assertEqual(tm.moon({"result": {"status": data}}).pct, 0)

    def test_prusa_and_octo(self):
        api = Mock()
        api.d.adapter = "prusa"
        api.json.side_effect = [
            {
                "printer": {"state": "PRINTING", "temp_nozzle": 220},
                "job": {"progress": 32, "time_remaining": 179},
            },
            Unsupported("file unavailable"),
        ]
        self.assertEqual(polling(api), tm.job("Printing", 32, nozzle=220, seconds=179))
        api.d.adapter = "octo"
        api.thermal_due = 0
        api.json.side_effect = [
            {
                "state": "Paused",
                "progress": {"completion": 1.2, "printTimeLeft": 60},
                "job": {"file": {"name": "vase.gcode"}},
            },
            AccessRequired("Optional temperature permission unavailable"),
        ]
        self.assertEqual(polling(api), tm.job("Paused", 1.2, "vase.gcode", seconds=60))

    def test_bambu_fresh_progress_and_new_job(self):
        r = Reports(0)
        self.assertIsNone(r.accept({"bed_temper": 62}, 1))
        state = r.accept(
            {
                "gcode_state": "RUNNING",
                "mc_percent": 97,
                "mc_remaining_time": 3,
                "subtask_name": "first",
                "layer_num": 32,
            },
            2,
        )
        self.assertEqual((state.bed, state.duration, state.layer), (62, "3m", 32))
        self.assertIsNone(r.accept({"bed_temper": 63}, 26))
        self.assertEqual(r.last, 2)
        self.assertTrue(r.refresh_due(27))
        self.assertFalse(r.refresh_due(28))
        self.assertEqual(r.accept({"gcode_state": "FINISH"}, 29).pct, 100)
        new = r.accept({"gcode_state": "PREPARE", "subtask_name": "second"}, 30)
        self.assertEqual(new.name, "second")
        self.assertIsNone(new.pct)
        self.assertIsNone(new.layer)
        self.assertIsNone(new.remaining)

    def test_anycubic_remaining_minutes(self):
        j = SimpleNamespace(progress=8, filename="sample", remain_time=8, current_layer=4, total_layers=50)
        report = SimpleNamespace(
            job=j,
            temperatures=SimpleNamespace(nozzle=250, bed=70),
            status=SimpleNamespace(value="printing"),
        )
        self.assertEqual(snapshot(report), tm.job("Printing", 8, "sample", 250, 70, 480, 4, 50))
        self.assertTrue(allowed(f"http://{IP}/print.flv", IP))
        for url in [
            "http://10.0.0.10/print.flv",
            f"http://user@{IP}/a",
            f"file://{IP}/a",
            f"http://{IP}:a",
        ]:
            self.assertFalse(allowed(url, IP))

    def test_other_adapters_use_their_own_units(self):
        self.assertEqual(tm.creality({"state": 1, "printProgress": 21}).pct, 21)
        self.assertEqual(tm.flash({"detail": {"status": "printing", "printProgress": 0.23}}).pct, 23)
        self.assertEqual(tm.ulti({"state": "printing", "progress": 0.4}).pct, 40)
        report = tm.sdcp(
            {
                "Status": {
                    "CurrentStatus": [1],
                    "PrintInfo": {
                        "CurrentLayer": 4,
                        "TotalLayer": 80,
                        "TotalTicks": 300000,
                        "CurrentTicks": 30000,
                        "Status": 3,
                    },
                }
            }
        )
        self.assertEqual((report.pct, report.remaining), (5, 270))


class WorkerTests(unittest.TestCase):
    def test_locked_printer_starts_no_workers(self):
        w = Monitor(Device.found(Found("Bambu Lab P2S", IP)))
        with patch.object(w, "spawn") as spawn:
            w.start()
        self.assertIn("locked", w.drain())
        spawn.assert_not_called()

    def test_video_can_be_disabled(self):
        w = Monitor(replace(SNAP, video=False))
        with patch.object(w, "spawn") as spawn:
            w.start()
        spawn.assert_called_once_with("status", w.status)
        self.assertEqual(w.drain()["camera_error"], "Video off")

    def test_events_are_coalesced_and_cancelled(self):
        w = Monitor(SNAP, clock=Mock(side_effect=[1, 4, 5]))
        w.frame(b"a", True)
        w.frame(b"a", True)
        pic = w.drain()["picture"]
        self.assertEqual((pic.received, pic.changed), (4, 1))
        w.frame(b"b", True)
        self.assertEqual(w.drain()["picture"].changed, 5)
        w.stop()
        w.post(locked="late event")
        self.assertEqual(w.drain(), {})

    def test_stale_distinct_from_stationary(self):
        p = Picture(b"jpeg", 32, 1, 1)
        self.assertEqual(p.health(33), "Unchanged")
        self.assertEqual(p.health(41), "Stale")
        self.assertEqual(Picture(b"new", 32, 32, 1).health(32), "Current")

    def test_stop_retrying_if_permission_is_missing(self):
        reader = Mock(side_effect=AccessRequired("Access required"))
        w = Monitor(SNAP)
        w.supervise("status", reader)
        self.assertEqual(w.drain()["locked"], "Access required")
        self.assertEqual(reader.call_count, 1)

    def test_backoff_capped_and_error_redacted(self):
        reader = Mock(side_effect=OSError("internal request with private fields"))
        w = Monitor(SNAP)
        with patch.object(w.done, "wait", side_effect=[False] * 6 + [True]) as wait:
            w.supervise("camera", reader)
        self.assertEqual([x.args[0] for x in wait.call_args_list], [2, 4, 8, 16, 32, 45, 45])
        self.assertEqual(w.drain()["camera_error"], "Camera unavailable")
