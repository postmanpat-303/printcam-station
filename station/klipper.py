"""Klipper via Moonraker. These requests only read status and the current file's slicer summary."""

import re
from contextlib import suppress
from urllib.parse import quote

from . import telemetry as tm
from .transport import AccessRequired, Unsupported

OBJECTS = (
    "/printer/objects/query?print_stats&virtual_sdcard=progress,file_position,file_size&display_status=progress"
    "&heater_bed=temperature,target&toolhead=extruder&fan=speed&gcode_move=speed_factor,extrude_factor"
)
TOOL = re.compile(r"extruder(?:[1-9]\d?)?")
PRIMARY = "Klipper / Moonraker"


def report(api):
    # A U1 has four independent heaters. On a stock Klipper printer the other extruders
    # may not exist. Moonraker leaves unavailable objects out of its query response.
    tool = getattr(api, "last_tool", "extruder")
    choices = {"extruder": None}
    if api.d.adapter == "snap":
        choices.update(dict.fromkeys(["extruder1", "extruder2", "extruder3"]))
    elif isinstance(tool, str) and TOOL.fullmatch(tool):
        choices[tool] = None
    data = api.json(OBJECTS + "&" + "&".join(f"{key}=temperature,target" for key in choices))
    status = data["result"]["status"]
    head = status.get("toolhead")
    active = head.get("extruder") if isinstance(head, dict) else None
    if isinstance(active, str) and TOOL.fullmatch(active):
        api.last_tool = active
    stats = status["print_stats"]
    filename = stats.get("filename")
    if (
        not isinstance(filename, str)
        or not filename
        or len(filename) > 512
        or filename.startswith("/")
        or "\\" in filename
        or ".." in filename.split("/")
        or any(ord(c) < 32 for c in filename)
        or stats.get("state") not in {"printing", "paused"}
    ):
        api.file_metadata = ("", {})
        return tm.moon(data)
    last, meta = getattr(api, "file_metadata", ("", {}))
    if filename != last:
        # Metadata is optional. A missing file, old firmware or a restricted API should
        # never take down a working camera or the main job report.
        meta = {}
        with suppress(
            Unsupported, AccessRequired, ValueError, TypeError, KeyError, AttributeError, OSError
        ):
            info = api.json("/server/files/metadata?filename=" + quote(filename, safe=""))["result"]
            if isinstance(info, dict):
                meta = {k: info.get(k) for k in ("estimated_time", "layer_count")}
        api.file_metadata = filename, meta
    return tm.moon(data, meta)
