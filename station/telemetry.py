"""Translate local reports without retaining old job fields after a connection fails."""

import math
import re
from dataclasses import dataclass, replace


def number(n, scale=1, ceiling=None):
    if n is None or isinstance(n, bool):
        return None
    try:
        v = float(n) * scale
    except (ValueError, TypeError, OverflowError):
        return None
    if not math.isfinite(v) or v < 0 or (ceiling is not None and v > ceiling):
        return None
    return round(v, 1)


def file_name(s):
    if not isinstance(s, str):
        return ""
    return re.sub(
        r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]", "", s.replace("\\", "/").rsplit("/", 1)[-1]
    )[:160]


def normalize(state):
    if not isinstance(state, str) or not state.strip():
        raise ValueError("Missing printer state")
    value = state.strip().replace("_", " ").lower()[:32]
    return {
        "running": "Printing",
        "operational": "Idle",
        "standby": "Idle",
        "ready": "Idle",
        "finished": "Complete",
        "completed": "Complete",
        "finish": "Complete",
        "pause": "Paused",
        "prepare": "Preparing",
        "failed": "Error",
        "canceled": "Cancelled",
        "busy": "Busy",
        "printing from sd": "Printing",
    }.get(value, value.capitalize())


@dataclass(frozen=True)
class Job:
    state: str
    pct: float | None = None
    name: str = ""
    nozzle: float | None = None
    bed: float | None = None
    remaining: float | None = None
    layer: int | None = None
    layers: int | None = None
    tool: int | None = None
    estimated: bool = False

    @property
    def duration(self):
        if self.remaining is None or self.remaining < 1:
            return ""
        mins = math.ceil(self.remaining / 60)
        return f"{mins // 60}h {mins % 60:02}m" if mins >= 60 else f"{mins}m"


def job(state, pct=None, name="", nozzle=None, bed=None, seconds=None, layer=None, layers=None, scale=1):
    label = normalize(state)
    if label in ("Idle", "Offline", "Disconnected"):
        pct, name, seconds, layer, layers = None, "", None, None, None
    if label == "Complete":
        pct, scale, seconds = 100, 1, None
    a, b = number(layer, ceiling=1e7), number(layers, ceiling=1e7)
    return Job(
        label,
        number(pct, scale, 100),
        file_name(name),
        number(nozzle, ceiling=1000),
        number(bed, ceiling=600),
        number(seconds, ceiling=60 * 60 * 24 * 365),
        int(a) if a is not None else None,
        int(b) if b else None,
    )


def moon(body, metadata=None):
    s = body["result"]["status"]
    p = s["print_stats"]
    info = p.get("info") or {}
    metadata = metadata or {}
    fraction = (s.get("virtual_sdcard") or {}).get("progress")
    # Klipper exposes the slicer's M73 in display_status. At byte zero the display
    # can still describe the previous file, so leave a fresh start at zero.
    display = number((s.get("display_status") or {}).get("progress"), 100, 100)
    if fraction is None or (fraction and display):
        fraction = display / 100 if display is not None else fraction
    active = (s.get("toolhead") or {}).get("extruder") or "extruder"
    if not isinstance(active, str) or not re.fullmatch(r"extruder(?:[1-9]\d?)?", active):
        active = "extruder"
    tool = int(active[8:] or 0) + 1 if active != "extruder" or "extruder1" in s else None
    total = number(metadata.get("estimated_time"), ceiling=31536000)
    elapsed = number(p.get("print_duration"))
    remaining = None
    if total and elapsed is not None and 0 <= elapsed < total and p.get("state") in {"printing", "paused"}:
        remaining = total - elapsed
    state = job(
        p["state"],
        fraction,
        p.get("filename"),
        (s.get(active) or {}).get("temperature"),
        (s.get("heater_bed") or {}).get("temperature"),
        seconds=remaining,
        layer=info.get("current_layer"),
        layers=info.get("total_layer") or metadata.get("layer_count"),
        scale=100,
    )
    return replace(state, tool=tool, estimated=remaining is not None)


def octo(data):
    progress = data.get("progress") or {}
    return job(
        data["state"],
        progress.get("completion"),
        ((data.get("job") or {}).get("file") or {}).get("name"),
        seconds=progress.get("printTimeLeft"),
    )


def prusa(data, detail=None):
    p = data["printer"]
    j = data.get("job") or {}
    f = (detail or {}).get("file") or j.get("file") or {}
    return job(
        p["state"],
        j.get("progress"),
        f.get("display_name") or f.get("name"),
        p.get("temp_nozzle"),
        p.get("temp_bed"),
        j.get("time_remaining"),
    )


def flash(data):
    p = data.get("detail") or data.get("data") or data
    return job(
        p["status"],
        p.get("printProgress"),
        p.get("printFileName"),
        p.get("nozzleTemp"),
        p.get("platformTemp"),
        p.get("estimatedTime"),
        p.get("currentPrintLayer"),
        p.get("totalPrintLayer"),
        100,
    )


def ulti(data):
    return job(
        data["state"], data.get("progress"), data.get("name"), seconds=data.get("time_remaining"), scale=100
    )


def bambu(data):
    return job(
        data["gcode_state"],
        data.get("mc_percent"),
        data.get("subtask_name") or data.get("gcode_file"),
        data.get("nozzle_temper"),
        data.get("bed_temper"),
        number(data.get("mc_remaining_time"), 60),
        data.get("layer_num"),
        data.get("total_layer_num"),
    )


def creality(data):
    code = data.get("state", data.get("deviceState"))
    if code is None:
        raise ValueError()
    label = {"0": "Idle", "1": "Printing", "2": "Complete"}.get(
        str(code), str(code) if str(code).isalpha() else "Connected"
    )
    return job(
        label,
        data.get("printProgress"),
        data.get("printFileName") or data.get("printName"),
        data.get("nozzleTemp"),
        data.get("bedTemp0"),
        data.get("printLeftTime"),
        data.get("layer"),
        data.get("TotalLayer"),
    )


def sdcp(data):
    s = data["Status"]
    p = s["PrintInfo"]
    active = s.get("CurrentStatus", [])
    active = active if isinstance(active, list) else [active]
    code = int(p["Status"])
    label = {
        0: "Idle",
        1: "Preparing",
        2: "Printing",
        3: "Printing",
        4: "Printing",
        5: "Pausing",
        6: "Paused",
        7: "Stopping",
        8: "Stopped",
        9: "Complete",
        10: "Checking file",
    }.get(code, "Connected")
    if 1 in active and label == "Idle":
        label = "Printing"
    if 1 not in active and label == "Printing" and 0 in active:
        label = "Idle"
    current = number(p.get("CurrentLayer"))
    total = number(p.get("TotalLayer"))
    pct = 100 * current / total if total and current is not None else None
    ticks, elapsed = number(p.get("TotalTicks")), number(p.get("CurrentTicks"))
    left = (ticks - elapsed) / 1000 if ticks and elapsed is not None else None
    return job(
        label, pct, p.get("Filename"), s.get("TempOfNozzle"), s.get("TempOfHotbed"), left, current, total
    )
