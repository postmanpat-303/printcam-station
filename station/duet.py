"""Read the public standalone RepRapFirmware 3 object model at an owner-entered address.

Only rr_model is used. There is no password, login, console, reply, file
transfer or configuration endpoint. Machine status and optional metadata
have independent lifetimes. A simulated job is never a live print.
"""

import time
from dataclasses import replace

from . import telemetry as tm
from .transport import AccessRequired, Unsupported

LIVE = "/rr_model?flags=f"
FILE = "/rr_model?key=job.file&flags=d1"
HEAT = "/rr_model?key=heat&flags=d3"
TOOLS = "/rr_model?key=tools&flags=d3"
STATES = {
    "disconnected": "Disconnected",
    "starting": "Starting",
    "updating": "Updating",
    "off": "Offline",
    "halted": "Error",
    "held": "Paused",
    "pausing": "Pausing",
    "paused": "Paused",
    "resuming": "Resuming",
    "cancelling": "Cancelling",
    "processing": "Printing",
    "simulating": "Simulating",
    "busy": "Busy",
    "changingTool": "Changing tool",
    "idle": "Idle",
}
PRINTING = {"processing", "pausing", "paused", "resuming", "cancelling", "held"}


def mapping(item):
    return item if isinstance(item, dict) else {}


def array(item):
    return item if isinstance(item, list) else []


def valid_index(value):
    return type(value) is int and 0 <= value < 128


def model(api, path):
    response = api.json(path)
    if "result" not in response:
        raise Unsupported("Expected a RepRapFirmware 3 object model.")
    return response["result"]


def optional(api, path, stamp, ttl):
    """Refresh descriptive metadata on a reported change, with a timed fallback."""
    if not hasattr(api, "duet_cache"):
        api.duet_cache = {}
    saved = api.duet_cache.get(path)
    now = time.monotonic()
    if saved and saved[0] == stamp and now < saved[1]:
        return saved[2]
    try:
        value = model(api, path)
    except (OSError, ValueError, TypeError, KeyError, Unsupported, AccessRequired, RecursionError):
        value = None
    api.duet_cache[path] = (stamp, now + (ttl if value is not None else 20), value)
    return value


def bed_index(heat):
    # Newer RRF can group several elements per bed. Display one actual
    # primary reading, never an average of different zones or targets.
    for group in array(heat.get("bedHeaterMapping")):
        for index in array(group):
            if valid_index(index):
                return index
    return next((i for i in array(heat.get("bedHeaters")) if valid_index(i)), None)


def readings(heaters, index):
    if not valid_index(index) or index >= len(heaters):
        return None, None
    data = mapping(heaters[index])
    state = data.get("state")
    if state in ("fault", "offline"):
        return None, None
    target = data.get(state) if state in ("active", "standby") else None
    return tm.number(data.get("current"), ceiling=1000), tm.number(target, ceiling=1000)


def tool_readings(heaters, tools):
    result = {}
    for item in tools[:128]:
        tool = mapping(item)
        number = tool.get("number")
        if not valid_index(number):
            continue
        for index in array(tool.get("heaters")):
            current, target = readings(heaters, index)
            if current is not None or target is not None:
                result[number] = tm.Heater(number + 1, current, target)
                break
    return result


def report(api):
    try:
        live = mapping(model(api, LIVE))
    except AccessRequired:
        raise AccessRequired(
            "This Duet needs a login. PrintCam only reads open local object models."
        ) from None
    state = mapping(live.get("state"))
    status = state.get("status")
    if not isinstance(status, str) or status not in STATES:
        raise Unsupported("Expected standalone RepRapFirmware 3 machine status.")
    seqs = mapping(live.get("seqs"))
    raw = mapping(live.get("job"))
    position = tm.number(raw.get("filePosition"), ceiling=1e12)
    printing = status in PRINTING or (status == "changingTool" and position is not None)
    if printing:
        prev = getattr(api, "duet_position", None)
        if prev is not None and position is not None and position < prev:
            getattr(api, "duet_cache", {}).pop(FILE, None)
        api.duet_position = position
        file = mapping(raw.get("file"))
        if not file.get("size"):
            file = mapping(optional(api, FILE, seqs.get("job"), 25))
    else:
        raw = file = {}
        api.duet_position = None
        getattr(api, "duet_cache", {}).pop(FILE, None)
    size = tm.number(file.get("size"), ceiling=1e12)
    pct = position * 100 / size if size and position is not None and position <= size else None
    remaining = None
    times = mapping(raw.get("timesLeft"))
    for source in ("slicer", "filament", "file"):
        remaining = tm.number(times.get(source), ceiling=31_536_000)
        if remaining is not None:
            break

    heat = mapping(live.get("heat"))
    readings_list = array(heat.get("heaters"))
    bed = bed_index(heat)
    tools = array(live.get("tools"))
    if readings_list:
        if bed is None:
            bed = bed_index(mapping(optional(api, HEAT, seqs.get("heat"), 120)))
        if not any(mapping(t).get("heaters") for t in tools):
            tools = array(optional(api, TOOLS, seqs.get("tools"), 120))
    bed_temp, bed_target = readings(readings_list, bed)
    resolved = tool_readings(readings_list, tools)
    tool = state.get("currentTool")
    active = resolved.get(tool) if valid_index(tool) else None
    label = "Printing" if printing and status == "changingTool" else STATES[status]
    job = tm.job(
        label,
        pct,
        file.get("fileName"),
        active.actual if active else None,
        bed_temp,
        remaining,
        raw.get("layer"),
        file.get("numLayers"),
    )
    return replace(
        job,
        elapsed=tm.number(raw.get("duration"), ceiling=31_536_000),
        estimated=remaining is not None,
        tool=tool + 1 if valid_index(tool) else None,
        nozzle_target=active.target if active else None,
        bed_target=tm.number(bed_target, ceiling=600),
        heaters=tuple(resolved[key] for key in sorted(resolved)[:12]),
    )
