"""Import the icon subset from a local, pinned release. No web access at build or run time.

    npm pack --ignore-scripts lucide-static@1.96.0
    python packaging/import_icons.py path/to/lucide-static-1.96.0.tgz

The original licence covers both Lucide and the Feather glyphs inherited by Lucide.
"""

import base64
import hashlib
import json
import sys
import tarfile
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "lucide-static@1.96.0"
INTEGRITY = "xjj8LLed8VFbH0iG45D7SCUkA/kZbGWP0vCwsufIeZE2TaGMJ4b8yKMY6dguauvTaNpliK1ofjAfiIuHY0USzQ=="
ICONS = {
    "add": "plus",
    "scan": "scan-search",
    "palette": "palette",
    "about": "info",
    "grid": "layout-grid",
    "close": "x",
    "right": "chevron-right",
    "left": "chevron-left",
    "expand": "maximize",
    "restore": "minimize",
    "dots": "ellipsis",
    "external": "external-link",
    "cup": "coffee",
    "lock": "lock-keyhole",
    "cam": "camera",
    "screen": "monitor-play",
    "print": "printer-3d",
    "wifi": "wifi",
    "search": "search",
    "check": "check",
    "retry": "refresh-cw",
    "edit": "pencil",
    "trash": "trash-2",
    "eye": "eye",
    "off": "camera-off",
    "settings": "settings-2",
    "play": "play",
    "down": "chevron-down",
    "layers": "layers",
    "install": "arrow-down",
    "next": "move-right",
    "download": "download",
    "power": "zap",
    "shield": "shield-check",
    "panel": "panels-top-left",
    "lan": "network",
    "help": "circle-help",
    "pause": "pause",
    "box": "box",
    "focus": "scan",
    "terminal": "terminal",
    "mail": "mail",
    "filter": "sliders-horizontal",
    "contrast": "contrast",
    "moon": "moon",
    "sun": "sun",
    "arrow": "arrow-up-right",
    "reel": "film",
    "message": "message-circle",
    "bell": "bell",
    "ring": "bell-ring",
    "activity": "activity",
    "history": "history",
    "time": "clock",
    "success": "circle-check",
    "warning": "triangle-alert",
    "cancel": "circle-x",
    "lost": "wifi-off",
    "mute": "bell-off",
    "copy": "copy",
    "temp": "thermometer",
    "chart": "chart-no-axes-combined",
    "save": "save",
    "move": "arrow-right-left",
    "video": "video",
    "picture": "image",
    "up": "chevron-up",
    "cable": "cable",
    "wand": "wand-sparkles",
    "list": "list",
    "key": "key-round",
    "crop": "crop",
    "bolt": "zap",
    "bigger": "zoom-in",
    "smaller": "zoom-out",
}


def consume(archive):
    if hashlib.sha512(archive.read_bytes()).digest() != base64.b64decode(INTEGRITY):
        raise SystemExit("Incorrect archive for " + PACKAGE)
    shapes = {}
    with tarfile.open(archive, "r:gz") as tgz:
        for key, name in ICONS.items():
            src = tgz.extractfile(f"package/icons/{name}.svg").read().decode("utf-8")
            # Only parse local files after verifying the pinned release above.
            svg = ET.fromstring(src)  # noqa: S314
            if svg.attrib.get("viewBox") != "0 0 24 24":
                raise ValueError(name)
            for item in svg:
                if item.tag.split("}")[-1] not in {
                    "path",
                    "rect",
                    "circle",
                    "line",
                    "polyline",
                    "polygon",
                    "ellipse",
                } or len(item):
                    raise ValueError(name)
                for attr in item.attrib:
                    if attr.lower().startswith("on") or "href" in attr or "url(" in item.attrib[attr]:
                        raise ValueError(attr)
            body = src.split("<svg", 1)[1].split(">", 1)[1].split("</svg>", 1)[0].strip()
            shapes[key] = {"name": name, "body": "".join(line.strip() for line in body.splitlines())}
        licence = tgz.extractfile("package/LICENSE").read()
    (ROOT / "licences/Lucide.txt").write_bytes(licence)
    manifest = {"source": PACKAGE, "licence": "licences/Lucide.txt", "icons": shapes}
    (ROOT / "assets/lucide.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    for color, suffix in (("#ccdae9", ""), ("#1f3345", "-ink")):
        caret = shapes["down"]["body"]
        (ROOT / f"assets/caret{suffix}.svg").write_text(
            f'<!-- Lucide chevron-down. See licences/Lucide.txt. -->\n<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">{caret}</svg>\n',
            encoding="utf-8",
        )
    print(f"Imported {len(shapes)} icons and the complete licence for {PACKAGE}")


if __name__ == "__main__":
    consume(Path(sys.argv[1]))
