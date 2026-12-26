"""Deterministic printer transitions, bounded session history and opt-in desktop delivery."""

import json
import tempfile
import unittest
from dataclasses import asdict, replace
from datetime import datetime, timedelta

from station.activity import CAMERA_GRACE, HISTORY_LIMIT, STATUS_GRACE, TREND_WINDOW, Activity
from station.alerts import AlertOptions, Notices
from station.devices import Device, Found, Wall
from station.monitor import Picture
from station.settings import Store
from station.state import State
from station.telemetry import Job

START = datetime(2026, 1, 1, 10)
D = Device.found(Found("Klipper / Moonraker", "192.168.10.31", 7125))
UID = D.uid


class Workshop(unittest.TestCase):
    def setUp(self):
        self.log = Activity()
        self.state = State(D)
        self.time = 0

    def go(
        self, mode="Printing", *, delay=1, picture=True, updated=True, changed=None, pct=40, moved=False
    ):
        self.time += delay
        t = self.time
        if updated:
            self.state.updated = t
            self.state.job = Job(mode, pct, "my-private-print.gcode", 209, 59)
            self.state.status_error = ""
        if picture:
            self.state.picture = Picture(b"sensitive", t, t if changed is None else changed, 1)
            self.state.camera_error = ""
        return self.log.observe(self.state, t, START + timedelta(seconds=t), moved)

    def changes(self, *args, **kwargs):
        return [v.kind for v in self.go(*args, **kwargs)]

    def problems(self):
        return self.log.issues.get(UID, ())

    def test_baseline_and_completed_only_after_real_transition(self):
        self.assertEqual(self.changes("Complete"), ["connected"])
        self.assertFalse(self.changes("Complete"))
        self.assertFalse(self.changes("Idle"))
        self.assertEqual(self.changes("Printing"), ["started"])
        self.assertFalse(self.changes("Printing", pct=100))
        self.assertEqual(self.changes("Idle", pct=100), ["inactive"])
        self.assertFalse(self.changes("Complete"))
        self.assertEqual(self.log.count(), 0)
        self.changes("Printing")
        self.changes("Finishing")
        self.assertEqual(self.changes("Complete"), ["complete"])
        self.assertEqual(self.log.count(), 1)
        self.assertFalse(self.changes("Complete"))
        self.log.acknowledge()
        self.assertEqual(self.log.count(), 0)

    def test_pause_resume_failed_and_cancelled(self):
        self.assertEqual(self.changes("Paused"), ["connected"])
        self.assertEqual(self.problems(), ("paused",))
        self.assertEqual(self.log.count(), 0)
        self.changes("Resuming")
        self.assertEqual(self.changes("Printing"), ["resumed"])
        self.assertFalse(self.problems())
        self.changes("Pausing")
        self.assertEqual(self.changes("Paused"), ["paused"])
        self.assertEqual(self.changes("Paused"), [])
        self.assertEqual(self.changes("Error"), ["error"])
        self.assertEqual(self.problems(), ("error",))
        self.go("Printing")
        self.go("Stopping")
        self.assertEqual(self.changes("Stopped"), ["cancelled"])
        self.assertEqual(self.log.count(), 3)

    def test_channel_gaps_have_grace_and_recover_independently(self):
        self.go()
        self.state.camera_error = "timeout"
        self.assertFalse(self.changes(picture=False))
        self.assertFalse(self.changes(picture=False, delay=CAMERA_GRACE - 1))
        self.assertEqual(self.changes(picture=False), ["camera_lost"])
        self.assertEqual(self.problems(), ("camera_lost",))
        self.state.status_error = "unavailable"
        self.go(picture=False, updated=False)
        self.assertEqual(
            self.changes(picture=True, updated=False, delay=STATUS_GRACE), ["status_lost", "camera_back"]
        )
        self.assertEqual(self.problems(), ("status_lost",))
        self.assertEqual(self.changes("Complete"), ["status_back"])
        self.assertFalse(self.problems())
        self.assertTrue(all(e.kind != "complete" for e in self.log.events))

    def test_suspended_app_does_not_generate_old_finish(self):
        self.go()
        self.assertEqual(self.changes("Complete", delay=61), [])

    def test_brief_outage_then_valid_transition_and_grace_for_new_camera(self):
        self.go()
        self.state.status_error = "lost"
        self.go(updated=False)
        self.assertEqual(self.changes("Complete", delay=5), ["complete"])
        self.log.new_angle(UID)
        self.state.picture = None
        self.go("Complete", picture=False)
        self.assertFalse(self.problems())
        self.assertEqual(self.changes("Complete", delay=21, picture=False), ["camera_missing"])
        self.assertFalse(self.log.events[0].notify)

    def test_unchanged_warning_requires_two_minutes_while_actively_printing(self):
        for _ in range(10):
            self.go("Idle", delay=20, changed=0)
        self.assertFalse(self.problems())
        for _ in range(6):
            self.go(delay=20, changed=0)
            self.assertFalse(self.problems())
        self.assertEqual(self.changes(delay=20, changed=0), ["unchanged"])
        self.assertFalse(self.changes(delay=20, changed=0))
        self.assertEqual(self.problems(), ("unchanged",))
        self.assertEqual(self.changes(), ["changed"])
        self.assertFalse(self.problems())

    def test_no_spurious_missing_alert_for_locked_and_disabled_channels(self):
        self.state.locked = "review"
        for _ in range(3):
            self.assertFalse(self.changes(delay=30, picture=False, updated=False))
        self.assertEqual(self.problems(), ("access",))
        self.state = State(replace(D, video=False))
        for _ in range(3):
            self.go(delay=30, picture=False)
        self.assertFalse(self.problems())
        self.assertEqual(self.log.count(), 0)
        self.go(picture=False, moved=True)
        self.assertEqual(self.problems(), ("moved",))

    def test_no_alarms_from_non_reporting_connections(self):
        for adapter in ("camera", "mirror", "identify"):
            self.state = State(replace(D, adapter=adapter))
            for _ in range(3):
                self.go(delay=30, updated=False)
            self.assertFalse(self.problems())
        self.assertEqual(self.log.count(), 0)

    def test_initial_outage_is_visible_but_silent(self):
        self.go(picture=False, updated=False)
        self.assertEqual(
            self.changes(delay=26, picture=False, updated=False), ["status_missing", "camera_missing"]
        )
        self.assertEqual(self.log.count(), 0)
        self.assertEqual(self.changes(), ["connected", "status_back", "camera_back"])

    def test_history_privacy_clear_remove_and_time_series_bound(self):
        for i in range(HISTORY_LIMIT * 2):
            self.go("Printing" if i % 2 else "Paused", delay=12)
        self.go("Confidential.gcode")
        self.assertEqual(len(self.log.events), HISTORY_LIMIT)
        watch = self.log.watches[UID]
        self.assertLessEqual(len(watch.samples), 181)
        self.assertGreaterEqual(watch.samples[0].at, self.time - TREND_WINDOW)
        for text in ("my-private", "sensitive", "Confidential", D.ip):
            self.assertNotIn(text, repr((self.log.events, watch)))
        self.log.clear()
        self.assertFalse(self.log.events)
        self.assertTrue(self.log.watches)
        self.go("Error")
        self.log.forget(UID)
        self.assertFalse(self.log.watches or self.log.issues or self.log.events)

    def test_gaps_in_graph_have_no_stale_values(self):
        self.go()
        self.state.status_error = "lost"
        self.go(updated=False, delay=15)
        a, b = self.log.watches[UID].samples
        self.assertEqual((a.bed, a.nozzle, a.progress), (59, 209, 40))
        self.assertIsNone(b.nozzle)
        self.assertIsNone(b.bed)
        self.assertIsNone(b.progress)


class Delivery(unittest.TestCase):
    def setUp(self):
        self.log = Activity()
        self.options = AlertOptions(enabled=True, connection=True)
        self.notices = Notices()

    def add(self, kind, t=0, uid=UID, notify=True):
        self.notices.add(self.log.record(uid, kind, t, START, notify), self.options)

    def read(self, t, issues=()):
        return self.notices.take(t, START, self.options, {UID: 2, "second": 3}, {UID: issues})

    def test_off_by_default_filters_and_quiet_midnight(self):
        self.assertFalse(AlertOptions().allows("complete", START))
        opt = replace(self.options, connection=False, quiet=True)
        self.assertTrue(opt.allows("complete", START))
        self.assertFalse(opt.allows("new", START))
        self.assertFalse(opt.allows("camera_lost", START))
        for hour in range(24):
            self.assertEqual(opt.is_quiet(START.replace(hour=hour)), hour < 7 or hour >= 22)
        midday = replace(opt, start=720, end=765)
        self.assertTrue(midday.is_quiet(START.replace(hour=12)))
        self.assertFalse(midday.is_quiet(START.replace(hour=12, minute=45)))
        self.assertTrue(replace(opt, start=opt.end).is_quiet(START))

    def test_notifications_aggregate_and_respect_resolved_issues(self):
        self.add("paused")
        self.assertIsNone(self.read(2))
        self.add("complete", 4)
        self.assertIsNone(self.read(5))
        self.assertIn("Printer 02", self.read(7))
        self.add("camera_lost", 8)
        self.add("error", 9)
        self.add("complete", 9, "second")
        self.assertIsNone(self.read(11, ("error",)))
        self.assertIn("3 updates for 2 printers", self.read(15, ("error", "camera_lost")))
        self.add("camera_lost", 41)
        self.assertIsNone(self.read(43, ("camera_lost",)))
        self.add("camera_lost", 325)
        self.assertIn("Camera", self.read(327, ("camera_lost",)))

    def test_stale_disabled_ignored_and_dropped_printers(self):
        self.add("complete", 0, notify=False)
        self.assertIsNone(self.read(3))
        self.add("complete", 4)
        self.assertIsNone(self.read(70))
        self.add("complete", 72)
        self.notices.remove(UID)
        self.assertIsNone(self.read(76))
        self.add("complete", 80)
        self.options = AlertOptions()
        self.assertIsNone(self.read(82))

    def test_settings_validate_and_roundtrip_without_activity_data(self):
        for bad in (
            None,
            [],
            {"quiet": 1},
            {"start": 19},
            {"end": 1440},
            {"enabled": "true"},
            {"enabled": 1},
        ):
            self.assertEqual(AlertOptions.load(bad), AlertOptions())
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            pref = replace(self.options, quiet=True, start=45, end=615)
            self.assertTrue(store.save(Wall(alerts=pref)))
            self.assertEqual(store.load().alerts, pref)
            data = json.loads(store.path.read_text())
            self.assertEqual(data["alerts"], asdict(pref))
            self.assertNotIn("events", data)
            self.assertNotIn("samples", data)
