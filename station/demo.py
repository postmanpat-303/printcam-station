"""A labelled, offline walkthrough using original Blender renders and simulated jobs."""

import math
import time
from datetime import datetime, timedelta
from functools import lru_cache

from .catalog import PROFILES, ROOT
from .devices import Device
from .monitor import Picture
from .telemetry import Heater, Job

SCENES = [
    ("Snapmaker U1", "Twist vase.3mf", 64, 456, 1980, 215, 60),
    ("Bambu Lab P1S", "Drive gears.3mf", 82, 185, 720, 224, 55),
    ("Creality K1 Max", "Hex organiser.gcode", 37, 382, 4800, 209, 60),
    ("Prusa MK4S", "Wave lamp.bgcode", 51, 309, 2460, 217, 58),
]


@lru_cache(maxsize=12)
def frame(i, n):
    return (ROOT / "assets" / "demo" / f"{i}-{n:02}.jpg").read_bytes()


def make():
    from .state import State

    return [
        State(Device(model, model, "", PROFILES[model].adapter, uid=f"{i:032x}"))
        for i, (model, *_) in enumerate(SCENES)
    ]


def update(states, step):
    now = time.monotonic()
    for i, (_, filename, pct, layers, left, nozzle, bed) in enumerate(SCENES):
        bump = (step // 12) % 10
        pause = i == 2
        if not pause:
            pct += bump
            left -= bump * 45
        state = states[i]
        u1 = i == 0
        state.job = Job(
            "Paused" if pause else "Printing",
            pct,
            filename,
            nozzle,
            bed,
            left,
            int(layers * pct / 100),
            layers,
            tool=4 if u1 else None,
            elapsed=int(left * pct / (100 - pct)),
            nozzle_target=215 if u1 else None,
            bed_target=60 if u1 else None,
            heaters=(Heater(1, 31, 0), Heater(2, 30, 0), Heater(3, 32, 0), Heater(4, 215, 215))
            if u1
            else (),
            fan=85 if u1 else None,
            speed_factor=100 if u1 else None,
            flow_factor=98 if u1 else None,
        )
        state.picture = Picture(frame(i, 0 if pause else step % 18), now, now, 1)
        state.updated = now


def seed_history(log, samples):
    """Provide a simulated temperature chart and a short history on the demo wall."""
    from .activity import Sample, Watch

    now = time.monotonic()
    clock = datetime.now()
    events = []
    for state in samples:
        watch = Watch(started=True)
        job = state.job
        since = job.elapsed or 0
        uid = state.d.uid
        events.extend(((since + 120, uid, "connected"), (since, uid, "started")))
        if job.state == "Paused":
            events.append((25, uid, "paused"))
        elif job.tool == 4:
            events.extend(((130, uid, "camera_lost"), (96, uid, "camera_back")))
        for i in range(60):
            nozzle = 24 + (job.nozzle - 24) * min(1, max(0, (i - 7) / 11)) + math.sin(i) * 1.8
            bed = 24 + (job.bed - 24) * min(1, i / 13) + math.sin(0.4 * i) * 0.6
            watch.samples.append(Sample(now - 600 + i * 10, round(nozzle, 1), round(bed, 1), tool=job.tool))
        log.watches[uid] = watch
    for ago, uid, kind in sorted(events, reverse=True):
        log.record(uid, kind, now - ago, clock - timedelta(seconds=ago))
