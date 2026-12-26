"""Reproducible, offline integration exercise for a mixed nine-camera workshop.

Run 'python -m tests.workshop --quick' from the repository root for a short
check or omit --quick to include outages, recovery and print transitions.
"""

import argparse
import asyncio
import os
import sys
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import av
from PySide6.QtCore import QCoreApplication, QEvent

from station import __version__, devices, monitor, transport
from station.activity import HISTORY_LIMIT
from station.app import Main, application
from station.capture import Plan
from station.mosaic import compose, encode, freeze
from station.themes import THEMES

from .lab import CYCLE, HOST, MODELS, Lab, serving, temporary_wall


def check(condition, message):
    if not condition:
        raise AssertionError(message)


class Measurements:
    def __init__(self):
        self.last = {}
        self.pictures = Counter()
        self.reports = Counter()
        self.events = Counter()
        self.last_event = 0
        self.last_print = -1
        self.healthy_during_fault = set()
        self.outages = Counter()

    def sample(self, wall, t):
        now = time.monotonic()
        for state in wall.states.values():
            device = state.d.adapter
            if state.picture and state.picture.received != self.last.get((device, "p")):
                self.pictures[device] += 1
                self.last[device, "p"] = state.picture.received
            if state.job and state.updated != self.last.get((device, "j")):
                self.reports[device] += 1
                self.last[device, "j"] = state.updated
            # One intentionally lost camera must not hide that printer's progress.
            # One intentionally lost status feed must not remove its live image.
            if device == "flash" and state.camera_error and state.recent_job(now):
                self.healthy_during_fault.add((int(t // CYCLE), "flash"))
            if device == "prusa" and state.status_error and state.health(now) == "Current":
                self.healthy_during_fault.add((int(t // CYCLE), "prusa"))
        for event in wall.activity.events:
            if event.seq <= self.last_event:
                break
            self.events[event.kind] += 1
            if event.kind in {"camera_lost", "camera_back", "status_lost", "status_back"}:
                affected = wall.states[event.uid].d.adapter
                self.outages[int(t // CYCLE), affected, event.kind] += 1
        self.last_event = wall.activity.sequence
        check(len(wall.activity.events) <= HISTORY_LIMIT, "activity history overflow")
        check(not wall.desktop.tray, "desktop notifications should be disabled")
        if t >= 14:
            check(
                set(self.pictures) == set(self.reports) == set(MODELS), "missing initial picture or status"
            )
        if int(t // 30) != self.last_print:
            self.last_print = int(t // 30)
            print(
                f"{t:6.1f}s    {self.pictures.total():6d} pictures    {self.reports.total():6d} status reports",
                flush=True,
            )

    def verify(self, duration, cycles, requests):
        for adapter in MODELS:
            pictures, reports = self.pictures[adapter], self.reports[adapter]
            print(f"{MODELS[adapter]:24s}  {pictures:6d} pictures   {reports:6d} reports")
            check(pictures >= duration * 0.3, f"too few {adapter} pictures")
            check(reports >= duration * 0.12, f"too few {adapter} reports")
        check(requests["heartbeat"] and requests["report request"], "missing Creality status handshake")
        for kind in ("camera_lost", "camera_back", "status_lost", "status_back"):
            check(
                self.events[kind] == cycles, f"{kind} reported {self.events[kind]} times, expected {cycles}"
            )
        for i in range(cycles):
            for device, channel in (("flash", "camera"), ("prusa", "status")):
                for transition in ("lost", "back"):
                    kind = f"{channel}_{transition}"
                    check(self.outages[i, device, kind] == 1, f"cycle {i + 1} expected {kind} on {device}")
                check(
                    (i, device) in self.healthy_during_fault,
                    f"{device} lost both channels during an outage",
                )
        for kind in ("started", "paused", "resumed", "complete"):
            check(self.events[kind] >= cycles, f"missing job event {kind}")
        for path in ("/", "/websocket", "Marlin"):
            check(requests[path] > cycles, f"missing connection or reconnect for {path}")
        if cycles:
            print(f"Recovered {cycles} camera and {cycles} status interruptions.")
        else:
            print("Startup check complete. Use --cycles 1 for outages and recovery.")


def exercise_views(wall, app, turn):
    uid = wall.wall.devices[turn % len(wall.wall.devices)].uid
    wall.mini.select(uid if turn % 2 == 0 else "")
    wall.mini.move_by(1)
    if turn % 4 == 0:
        wall.select_layout(4)
        wall.change_page(1)
        wall.resize(784, 548)
        shots = freeze(wall, time.monotonic())
        check(len(shots) >= 7, "missing cameras on a wall photo")
        photo = encode(compose(shots, wall.theme, progress=bool(turn % 8)))
        check(len(photo) > 10_000, "empty wall photo")
    elif turn % 4 == 1:
        before = set(wall.media.live)
        wall.toggle_demo()
        wall.preview_code(wall.samples[(turn // 4) % 4].d.uid)
        wall.inspector.go_to(2)
        wall.inspector.playback()
        app.processEvents()
        check(not wall.inspector.view.path.isEmpty(), "empty demo toolpath")
        check(not freeze(wall, time.monotonic()), "simulation allowed a camera export")
        wall.toggle_demo()
        check(not wall.demo and not wall.inspector.report, "demo data remained in the live wall")
        wall.mini_wall()
        check(set(wall.media.live) == before, "demo interrupted recording")
    elif turn % 4 == 2:
        wall.focus_camera(uid)
        app.processEvents()
        wall.magnify_camera(2)
        wall.magnify_camera(0)
        wall.leave()
        wall.select_layout(6)
    else:
        wall.resize(1450, 946)
        wall.select_layout(9)
        wall.apply_theme(list(THEMES.values())[(turn // 4) % len(THEMES)])


def record(wall, folder):
    clips = []
    for adapter, interval in (("moon", 0), ("rrf", 2), ("flash", 5), ("sdcp", 10)):
        uid = next(d.uid for d in wall.wall.devices if d.adapter == adapter)
        plan = Plan(interval, 24, 2, False)
        check(wall.media.start(uid, folder, plan), f"could not start {adapter} recording")
        clips.append(wall.media.live[uid])
    return clips


def verify_clips(clips):
    for rec in clips:
        check(rec.done.is_set() and rec.result and not rec.result.error, "unfinished or failed recording")
        with av.open(str(rec.result.path)) as player:
            count = sum(1 for _ in player.decode(video=0))
        mode = f"{rec.plan.interval}s" if rec.plan.interval else "layer"
        print(f"{mode:6s}    decoded {count}/{rec.frames} video frames, skipped {rec.skipped}")
        check(count == rec.frames and count > 0, "missing or corrupt video frames")


async def exercise(app, folder, lab, ports, args):
    store = temporary_wall(folder, *ports)
    stats = Measurements()
    duration = 26 if args.quick else args.cycles * CYCLE
    clips = []
    turn = 0
    wall = Main(store=store)
    try:
        wall.resize(1450, 946)
        wall.show()
        wall.cycle(15)
        wall.mini_wall()
        check(
            len(wall.mini.tiles) == 4 and len(wall.states) == 9 and wall.scan is None,
            "unexpected initial setup",
        )
        lab.started = time.monotonic()
        print(f"PrintCam Station {__version__} · 9 simulated printers · {duration} s", flush=True)
        while (t := lab.elapsed()) < duration:
            app.processEvents()
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            if lab.errors:
                raise AssertionError(lab.errors[0])
            stats.sample(wall, t)
            if args.video and t > 8 and not clips:
                clips = record(wall, folder)
            if t > 10 + turn * 12:
                exercise_views(wall, app, turn)
                turn += 1
            await asyncio.sleep(0.018)
    finally:
        wall.close()
        async with asyncio.timeout(15):
            while wall.media.live or wall.isVisible():
                app.processEvents()
                await asyncio.sleep(0.025)
        app.processEvents()
    verify_clips(clips)
    check(store.load().cycle_seconds == 15, "layout preference not saved")
    stats.verify(duration, 0 if args.quick else args.cycles, lab.counts)


async def simulate(app, args):
    source = Path(__file__).resolve().parents[1] / "assets" / "demo"
    lab = Lab([[(source / f"{i}-{j:02}.jpg").read_bytes() for j in range(9)] for i in range(4)])
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda _, context: lab.errors.append(context.get("message", "worker error")))

    def local(value):
        return value == HOST

    def error(kind, value, trace):
        lab.errors.append(f"UI exception: {kind.__name__}")
        sys.__excepthook__(kind, value, trace)

    with (
        TemporaryDirectory() as folder,
        patch.object(devices, "private", local),
        patch.object(transport, "private", local),
        patch.object(monitor, "private", local),
        patch.object(sys, "excepthook", error),
    ):
        async with serving(lab) as ports:
            await exercise(app, folder, lab, ports, args)
    if lab.errors:
        raise AssertionError(lab.errors[0])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--cycles", type=int, default=1, metavar="N", help="run 1 to 20 three-minute print cycles"
    )
    mode.add_argument(
        "--quick", action="store_true", help="26-second startup and view check, without outages"
    )
    parser.add_argument("--video", action="store_true", help="also save and decode four temporary MP4s")
    args = parser.parse_args()
    if not 1 <= args.cycles <= 20:
        parser.error("--cycles must be between 1 and 20")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = application()
    asyncio.run(simulate(app, args))
    print("PASS. Temporary wall and recordings removed.")


if __name__ == "__main__":
    main()
