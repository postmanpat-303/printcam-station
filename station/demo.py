"""A labelled, offline walkthrough using original Blender renders and simulated jobs."""

import time
from functools import lru_cache

from .catalog import PROFILES, ROOT
from .devices import Device
from .monitor import Picture
from .telemetry import Job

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
    from .cards import State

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
        state.job = Job(
            "Paused" if pause else "Printing",
            pct,
            filename,
            nozzle,
            bed,
            left,
            int(layers * pct / 100),
            layers,
        )
        state.picture = Picture(frame(i, 0 if pause else step % 18), now, now, 1)
        state.updated = now
