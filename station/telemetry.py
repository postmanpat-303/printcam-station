"""Translate local reports without retaining old job fields after a connection fails."""

import math
import re
from dataclasses import dataclass, field, replace

from .printfile import printer_path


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


def byte_count(value):
    if type(value) is int and 0 <= value <= 10**12:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value):
        return int(value)
    return None


def normalize(state):
    if not isinstance(state, str) or not state.strip():
        raise ValueError("Missing printer state")
    value = state.strip().replace("_", " ").lower()[:32]
    if value.startswith(("error:", "error ", "failed:")):
        return "Error"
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
        "cancel": "Cancelled",
        "stopping": "Stopping",
        "closed": "Offline",
        "closed with error": "Error",
        "finishing": "Finishing",
        "busy": "Busy",
        "printing from sd": "Printing",
        "no sd job": "No SD job",
    }.get(value, value.capitalize())


@dataclass(frozen=True)
class Heater:
    """Numbered from one, in line with labels on multi-tool printer tiles."""

    number: int
    actual: float | None = None
    target: float | None = None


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
    elapsed: float | None = None
    nozzle_target: float | None = None
    bed_target: float | None = None
    heaters: tuple[Heater, ...] = ()
    fan: float | None = None
    speed_factor: float | None = None
    flow_factor: float | None = None
    filament_mm: float | None = None
    # Session only. Never copy a printer's folder layout to logs or diagnostics.
    server_file: str = field(default="", repr=False)
    file_size: int | None = None
    file_position: int | None = None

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


def _read(group, key):
    return group.get(key) if isinstance(group, dict) else None


def heaters(groups, klipper):
    pattern = r"extruder([1-9]\d?)?" if klipper else r"tool(\d{1,2})"
    values = []
    for key, details in groups.items():
        matched = re.fullmatch(pattern, key) if isinstance(key, str) else None
        if matched:
            n = int(matched[1] or 0) + 1
            actual = number(_read(details, "temperature" if klipper else "actual"), ceiling=1000)
            target = number(_read(details, "target"), ceiling=1000)
            if actual is not None or target is not None:
                values.append(Heater(n, actual, target))
    return tuple(sorted(values, key=lambda x: x.number)[:12])


def moon(body, metadata=None):
    s = body["result"]["status"]
    p = s["print_stats"]
    info = p.get("info") if isinstance(p.get("info"), dict) else {}
    metadata = metadata or {}
    byte_progress = number(_read(s.get("virtual_sdcard"), "progress"), 100, 100)
    # Klipper exposes the slicer's M73 in display_status. At byte zero the display
    # can still describe the previous file, so leave a fresh start at zero.
    display = number(_read(s.get("display_status"), "progress"), 100, 100)
    progress = byte_progress
    if byte_progress is None or (byte_progress and display and (display < 100 or byte_progress >= 95)):
        progress = display
    active = _read(s.get("toolhead"), "extruder") or "extruder"
    if not isinstance(active, str) or not re.fullmatch(r"extruder(?:[1-9]\d?)?", active):
        active = "extruder"
    tool = int(active[8:] or 0) + 1 if active != "extruder" or "extruder1" in s else None
    total = number(metadata.get("estimated_time"), ceiling=31536000)
    elapsed = number(p.get("print_duration"), ceiling=31536000)
    remaining = None
    if total and elapsed is not None and 0 <= elapsed < total and p.get("state") in {"printing", "paused"}:
        remaining = total - elapsed
    state = job(
        p["state"],
        progress,
        p.get("filename"),
        _read(s.get(active), "temperature"),
        _read(s.get("heater_bed"), "temperature"),
        seconds=remaining,
        layer=info.get("current_layer"),
        layers=info.get("total_layer") or metadata.get("layer_count"),
    )
    filament = number(p.get("filament_used"), ceiling=100_000_000)
    if state.state not in ("Printing", "Paused", "Complete", "Error", "Cancelled"):
        elapsed = None
        filament = None
    return replace(
        state,
        tool=tool,
        estimated=remaining is not None,
        elapsed=elapsed,
        nozzle_target=number(_read(s.get(active), "target"), ceiling=1000),
        bed_target=number(_read(s.get("heater_bed"), "target"), ceiling=600),
        heaters=heaters(s, True),
        fan=number(_read(s.get("fan"), "speed"), 100, 100),
        speed_factor=number(_read(s.get("gcode_move"), "speed_factor"), 100, 10000),
        flow_factor=number(_read(s.get("gcode_move"), "extrude_factor"), 100, 10000),
        filament_mm=filament,
        server_file=printer_path(p.get("filename")) if state.state in ("Printing", "Paused") else "",
        file_size=byte_count(_read(s.get("virtual_sdcard"), "file_size")) if state.name else None,
        file_position=byte_count(_read(s.get("virtual_sdcard"), "file_position")) if state.name else None,
    )


def octo(data, temperatures=None):
    """Keep live print progress even if the separate temperature endpoint is disabled."""
    progress = data.get("progress") or {}
    entry = (data.get("job") or {}).get("file") or {}
    temps = temperatures if isinstance(temperatures, dict) else {}

    def actual(name):
        heater = temps.get(name)
        return heater.get("actual") if isinstance(heater, dict) else None

    state = job(
        data["state"],
        progress.get("completion"),
        entry.get("name"),
        nozzle=actual("tool0"),
        bed=actual("bed"),
        seconds=progress.get("printTimeLeft"),
    )
    elapsed = (
        number(progress.get("printTime"), ceiling=31536000)
        if state.state in ("Printing", "Paused", "Complete")
        else None
    )
    tool = 1 if state.nozzle is not None and "tool1" in temps else None
    return replace(
        state,
        tool=tool,
        elapsed=elapsed,
        nozzle_target=number(_read(temps.get("tool0"), "target"), ceiling=1000),
        bed_target=number(_read(temps.get("bed"), "target"), ceiling=600),
        heaters=heaters(temps, False),
        server_file=printer_path(entry.get("path"))
        if state.state in ("Printing", "Paused") and entry.get("origin") == "local"
        else "",
        file_size=byte_count(entry.get("size")) if state.name else None,
        file_position=byte_count(progress.get("filepos")) if state.name else None,
    )


def prusa(data, detail=None):
    p = data["printer"]
    j = data.get("job") or {}
    f = (detail or {}).get("file") or j.get("file") or {}
    state = job(
        p["state"],
        j.get("progress"),
        f.get("display_name") or f.get("name"),
        p.get("temp_nozzle"),
        p.get("temp_bed"),
        j.get("time_remaining"),
    )
    return replace(
        state,
        nozzle_target=number(p.get("target_nozzle"), ceiling=1000),
        bed_target=number(p.get("target_bed"), ceiling=600),
        elapsed=number(j.get("time_printing"), ceiling=31536000)
        if state.state in ("Printing", "Paused", "Complete")
        else None,
    )


def flash(data):
    p = data.get("detail") or data.get("data") or data
    state = {"calibrate_doing": "Calibrating", "canceling": "Cancelling"}.get(p["status"], p["status"])
    result = job(
        state,
        p.get("printProgress"),
        p.get("printFileName"),
        p.get("rightTemp", p.get("nozzleTemp")),
        p.get("platTemp", p.get("platformTemp")),
        p.get("estimatedTime"),
        p.get("printLayer", p.get("currentPrintLayer")),
        p.get("targetPrintLayer", p.get("totalPrintLayer")),
        100,
    )
    return replace(
        result,
        nozzle_target=number(p.get("rightTargetTemp"), ceiling=1000),
        bed_target=number(p.get("platTargetTemp"), ceiling=600),
        elapsed=number(p.get("printDuration"), ceiling=31_536_000)
        if result.state in ("Printing", "Paused", "Complete")
        else None,
        speed_factor=number(p.get("printSpeedAdjust"), ceiling=10000),
        fan=number(p.get("coolingFanSpeed"), ceiling=100),
        estimated=result.remaining is not None,
    )


def ulti(data):
    status = data.get("state") or data["status"]
    total = number(data.get("time_total"), ceiling=31_536_000)
    elapsed = number(data.get("time_elapsed"), ceiling=31_536_000)
    ratio = data.get("progress")
    remaining = number(data.get("time_remaining"), ceiling=31_536_000)
    derived = False
    if total and elapsed is not None:
        if ratio is None:
            ratio = min(1, elapsed / total)
        if remaining is None and elapsed < total:
            remaining = total - elapsed
            derived = True
    # A user can also be asked to clear an aborted job. Do not invent a finish.
    result = job(
        "Awaiting cleanup" if status == "wait_cleanup" else status,
        ratio,
        data.get("name"),
        seconds=remaining,
        scale=100,
    )
    return replace(
        result,
        elapsed=elapsed if result.state in ("Printing", "Paused", "Complete") else None,
        estimated=derived and result.remaining is not None,
    )


def bambu(data):
    result = job(
        data["gcode_state"],
        data.get("mc_percent"),
        data.get("subtask_name") or data.get("gcode_file"),
        data.get("nozzle_temper"),
        data.get("bed_temper"),
        number(data.get("mc_remaining_time"), 60),
        data.get("layer_num"),
        data.get("total_layer_num"),
    )
    return replace(
        result,
        nozzle_target=number(data.get("nozzle_target_temper"), ceiling=1000),
        bed_target=number(data.get("bed_target_temper"), ceiling=600),
    )


def creality(data):
    code = data.get("state", data.get("deviceState"))
    if code is None:
        raise ValueError()
    states = {
        "0": "Idle",
        "1": "Printing",
        "2": "Complete",
        "4": "Stopped",
        "5": "Paused",
        "7": "Cancelling",
        "9": "Preparing",
    }
    if "state" not in data:
        # deviceState describes the machine, not necessarily a job.
        states = {"0": "Idle", "1": "Printing", "7": "Busy"}
    label = states.get(str(code), str(code) if str(code).isalpha() else "Connected")
    if (
        label == "Complete"
        and (progress := number(data.get("printProgress"), ceiling=100)) is not None
        and progress < 100
    ):
        label = "Finishing"
    result = job(
        label,
        data.get("printProgress"),
        data.get("printFileName") or data.get("printName"),
        data.get("nozzleTemp"),
        data.get("bedTemp0"),
        data.get("printLeftTime", data.get("printTimeLeft")),
        data.get("layer"),
        data.get("TotalLayer"),
    )
    return replace(
        result,
        nozzle_target=number(data.get("targetNozzleTemp"), ceiling=1000),
        bed_target=number(data.get("targetBedTemp0"), ceiling=600),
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
    if 1 not in active and label not in ("Complete", "Stopped") and 0 in active:
        label = "Idle"
    current = number(p.get("CurrentLayer"))
    total = number(p.get("TotalLayer"))
    pct = 100 * current / total if total and current is not None else None
    ticks, elapsed = number(p.get("TotalTicks")), number(p.get("CurrentTicks"))
    left = (ticks - elapsed) / 1000 if ticks and elapsed is not None else None
    result = job(
        label, pct, p.get("Filename"), s.get("TempOfNozzle"), s.get("TempOfHotbed"), left, current, total
    )
    return replace(
        result,
        elapsed=number(elapsed, 0.001, 31_536_000) if label not in ("Idle", "Connected") else None,
        estimated=result.remaining is not None,
    )
