"""Regenerate the public site data and previews using only the offline demo."""
# ruff: noqa: E402

import json
import os
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from station import __version__, demo
from station.app import Main, application
from station.branding import mark_svg
from station.catalog import ADAPTERS, GENERIC
from station.themes import DEFAULT_THEME, THEMES

docs = root / "docs"
app = application()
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
    app.processEvents()
    app.processEvents()
    if not window.grab().save(str(docs / f"preview-{i}.jpg"), "JPG", 94):
        raise RuntimeError("Unable to export demonstration")
window.close()
data = {
    "version": __version__,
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
print(f"{len(THEMES)} previews and connection data for {__version__}")
