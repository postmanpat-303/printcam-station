"""Regenerate the public site data and previews using only the offline demo."""
# ruff: noqa: E402

import json
import os
import shutil
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from station import __version__, demo
from station.activity import Activity
from station.app import Main, application
from station.branding import mark_svg
from station.catalog import ADAPTERS, GENERIC, MODEL_COUNT
from station.center import ActivityCenter
from station.details import Details
from station.themes import DEFAULT_THEME, THEMES

docs = root / "docs"
app = application()


def export(widget, name):
    widget.show()
    app.processEvents()
    app.processEvents()
    if not widget.grab().save(str(docs / (name + ".jpg")), "JPG", 94):
        raise RuntimeError(f"Unable to export {name}")


moment = datetime(2026, 12, 26, 13, 30, 30)
with patch("station.demo.datetime") as clock:
    clock.now.return_value = moment
    window = Main(offline=True, show_demo=True)
window.timer.stop()
window.resize(1440, 974)
window.show()
app.processEvents()
for i, theme in enumerate(THEMES.values()):
    window.apply_theme(theme)
    demo.update(window.samples, 0)
    window.layout_wall(force=True)
    for card in window.tiles:
        card.refresh(demo.time.monotonic())
    export(window, f"preview-{i}")

# Capture the real desktop widgets, always using the simulated workshop.
window.apply_theme(DEFAULT_THEME)
demo.update(window.samples, 0)
window.layout_wall(force=True)
window.mini_wall()
window.mini.resize(624, 497)
export(window.mini, "mini-wall")
window.mini.close()
window.preview_code(window.samples[1].d.uid)
window.inspector.resize(880, 750)
window.inspector.go_to(90)
export(window.inspector, "layers")
window.inspector.close()
with (
    patch("station.details.datetime") as clock,
    patch("station.details.time") as display_time,
    patch("station.demo.time") as demo_time,
):
    clock.now.return_value = moment
    demo_time.monotonic.return_value = 7200
    log = window.simulation
    window.simulation = Activity()
    demo.seed_history(window.simulation, window.samples)
    display_time.monotonic.return_value = demo_time.monotonic.return_value = 7201
    demo.update(window.samples, 0)
    details = Details(window, window.samples[0].d.uid)
    export(details, "details")
    details.reject()
    window.simulation = log
demo.update(window.samples, 0)
with patch("station.center.datetime") as clock:
    clock.now.return_value = moment
    activity = ActivityCenter(window)
    export(activity, "activity")
    activity.reject()
window.close()
data = {
    "version": __version__,
    "modelCount": MODEL_COUNT,
    "themes": [asdict(t) for t in THEMES.values()],
    "adapters": {a: asdict(s) for a, s in ADAPTERS.items()},
    "generic": GENERIC,
}
(docs / "ui.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
(docs / "mark.svg").write_text(
    "\n".join(line.rstrip() for line in mark_svg(DEFAULT_THEME).splitlines()) + "\n", encoding="utf-8"
)
for font in (root / "assets/fonts").glob("*"):
    if font.suffix in {".txt", ".ttf"}:
        shutil.copyfile(font, docs / font.name)
shutil.copyfile(root / "licences/Lucide.txt", docs / "Lucide.txt")
print(f"{len(THEMES)} themes, four feature previews and {MODEL_COUNT} profiles for {__version__}")
