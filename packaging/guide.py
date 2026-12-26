"""Capture the setup guide from the real desktop forms using synthetic data only."""
# ruff: noqa: E402

import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))

from station import demo, mirror
from station.app import Main, application
from station.devices import Device, Found
from station.dialogs import Edit, Models, Scan
from station.klipper import PRIMARY
from station.state import State


def export(app, dialog, name):
    dialog.show()
    if name == "prusa":
        dialog.resize(575, 805)
    app.processEvents()
    app.processEvents()
    image = dialog.grab()
    dialog.reject()
    if not image.save(str(root / "docs" / ("setup-" + name + ".jpg")), "JPG", 95):
        raise RuntimeError(f"Unable to export {name}")
    print(name, image.width(), image.height())


def discovery(app, window):
    samples = demo.make()
    demo.update(samples, 0)
    window.wall.scan = True
    reports = (("Snapmaker U1", 80), (PRIMARY, 7125), ("Bambu Lab A1 mini", 0))
    now = time.monotonic()
    for i, (model, port) in enumerate(reports):
        device = Device.found(Found(model, "192.168.44." + str(i + 20), port))
        state = State(device)
        if model == "Bambu Lab A1 mini":
            state.locked = "Connect"
        else:
            state.picture = samples[i].picture
            state.job = samples[i].job
            state.updated = now
        window.wall.devices.append(device)
        window.states[device.uid] = state
        window.sightings[device.uid] = now
    # Draw the listening indicator without starting discovery.
    window.scan = True
    try:
        export(app, Scan(window), "discovery")
    finally:
        window.scan = None
        window.wall.scan = False
        window.wall.devices.clear()
        window.states.clear()
        window.sightings.clear()


def capture():
    app = application()
    window = Main(offline=True)
    window.timer.stop()
    try:
        discovery(app, window)
        # Show the normal Check and preview controls. These forms never submit,
        # and the empty offline window's timer and scanner remain stopped.
        window.offline = False
        with patch.object(mirror, "WINDOWS", True), patch.object(mirror, "windows", return_value={}):
            export(app, Models(window), "models")
            for name, profile, options in [
                ("ip", PRIMARY, {"quick": True}),
                ("camera", PRIMARY, {"quick": True, "prefill": "http://192.168.44.40:8080/?action=stream"}),
                ("snap", "Snapmaker U1", {}),
                ("bambu", "Bambu Lab P2S", {}),
                ("anycubic", "Anycubic Kobra X", {}),
                ("prusa", "PrusaLink", {}),
                ("octo", "OctoPrint", {}),
            ]:
                export(app, Edit(window, profile, **options), name)
            studio = Edit(window, "Bambu Lab P2S")
            studio.method.setCurrentIndex(studio.method.findData("mirror"))
            export(app, studio, "studio")
    finally:
        window.offline = True
        window.close()


if __name__ == "__main__":
    capture()
