"""Local read-only slicer reports. No printer transport, macro evaluation or G-code sender."""

import re
from array import array
from dataclasses import dataclass, field
from pathlib import Path

from .arcs import arc_points
from .printfile import MAX_LINE as MAX_LINE
from .printfile import TEXT_FILE, Document, lines, source
from .telemetry import file_name

MAX_LAYERS = 50000
MAX_SEGMENTS = 2500000
MAX_PER_LAYER = 75000
DECIMAL = r"[+-]?(?:\d{1,8}(?:\.\d{0,12})?|\.\d{1,12})"
AXIS = re.compile(r"([XYZEPRIJ])\s*(" + DECIMAL + r")(?![\d.])", re.I | re.ASCII)
STATS = re.compile(r"(TOTAL_LAYER|CURRENT_LAYER)\s*=\s*(\d{1,6})\b", re.I)
NUMBERED = re.compile(
    r"layer\s+(?:num/total_layer_count\s*:\s*|#\s*)?(\d{1,5})(?:/(\d{1,5}))?(?:\s*,\s*z\s*=\s*("
    + DECIMAL
    + r"))?\s*$",
    re.I,
)
CODE = re.compile(
    r"^(?:N\d{1,10}\s*)?(G9[01]\.1|[GMT]\d{1,4}|SET_PRINT_STATS_INFO|ACTIVATE_EXTRUDER)(?![\d_.])",
    re.I | re.ASCII,
)
SCALE = {"d": 86400, "h": 3600, "m": 60, "s": 1}
UNKNOWN_TOOL = 255


def duration(value):
    """Normal-mode duration strings from Orca and PrusaSlicer, or numeric seconds."""
    value = value.strip().lower()
    if re.fullmatch(DECIMAL, value):
        seconds = float(value)
    else:
        bits = re.findall("(" + DECIMAL + r")\s*([dhms])", value)
        seconds = sum(float(n) * SCALE[unit] for n, unit in bits)
    return round(seconds) if 0 < seconds < 31536000 else None


def clock_text(seconds):
    if seconds is None:
        return "—"
    hours, tail = divmod(round(seconds), 3600)
    minutes, seconds = divmod(tail, 60)
    if hours:
        return f"{hours}h {minutes:02}m" + (f" {seconds:02}s" if seconds else "")
    return f"{minutes}m {seconds:02}s" if minutes else f"{seconds}s"


@dataclass
class Layer:
    number: int
    pct: float | None
    left: int | None
    tool: int | None
    z: float | None = None
    traces: array = field(default_factory=lambda: array("f"))
    partial: bool = False
    tools: bytearray = field(default_factory=bytearray)
    arcs: int = 0
    marker_end: int = 0


@dataclass
class Report:
    filename: str
    slicer: str = ""
    machine: str = ""
    flavor: str = ""
    material: str = ""
    grams: float | None = None
    seconds: int | None = None
    layer_count: int = 0
    tools: set = field(default_factory=set)
    layers: list = field(default_factory=list)
    klipper: bool = False
    has_m73: bool = False
    segments: int = 0
    partial: bool = False
    bounds: tuple = ()
    document: Document | None = None
    inferred: bool = False
    colours: dict[int, str] = field(default_factory=dict)
    materials: dict[int, str] = field(default_factory=dict)
    weights: dict[int, float] = field(default_factory=dict)
    arcs: int = 0

    @property
    def dialect(self):
        return self.flavor or ("Klipper markers" if self.klipper else "Unspecified")

    @property
    def tool_names(self):
        return ", ".join(f"T{n}" for n in sorted(self.tools))


class Parser:
    def __init__(self, name):
        self.report = Report(name)
        self.byte_position = 0
        self.tool = None
        self.layer = None
        self.pct = self.left = None
        self.x = self.y = self.e = self.z = None
        self.relative = self.relative_e = False
        self.xy_plane = True
        self.absolute_centre = False
        self.inches = False
        self.mark_source = ""
        self.moves = False
        self.estimated = None

    def begin(self, number, source):
        r = self.report
        # Startup purge lines can precede the slicer's first marker. Never
        # combine a speculative layer with the actual slicer's layer list.
        if r.inferred and source != "inferred" and number > 0:
            r.inferred = r.partial = False
            r.layers.clear()
            r.segments = r.arcs = 0
            self.layer = None
            if source == "slicer":
                number = 1
        if not 0 < number <= MAX_LAYERS:
            return
        if self.layer and number == self.layer.number:
            return
        if len(r.layers) >= MAX_LAYERS:
            raise ValueError("Too many layer markers for a local preview.")
        layer = Layer(number, self.pct, self.left, self.tool, marker_end=self.byte_position)
        r.layers.append(layer)
        self.layer = layer
        self.mark_source = source

    def comment(self, text):
        r = self.report
        lower = text.lower()
        if lower in {"layer_change", "change_layer", "layer change"}:
            if self.mark_source in {"", "slicer", "inferred"}:
                self.begin(len(r.layers) + 1, "slicer")
        elif lower.startswith("layer:"):
            value = lower[6:].strip()
            if value.isdecimal() and len(value) <= 5:
                self.begin(int(value) + 1, "cura")
        elif lower.startswith("layer ") and (numbered := NUMBERED.fullmatch(lower)):
            if self.mark_source in ("", "inferred", "numbered"):
                self.begin(int(numbered[1]), "numbered")
                if self.layer and numbered[3]:
                    self.layer.z = float(numbered[3])
            if numbered[2]:
                r.layer_count = int(numbered[2])
        elif lower.startswith(("bambustudio ", "orcaslicer ", "prusaslicer ")):
            r.slicer = file_name(text)[:72]
        elif lower.startswith(("generated by ", "generated with ")):
            r.slicer = file_name(re.split(r" on \d{4}-\d\d-\d\d", text.split(" ", 2)[-1])[0])[:72]
        elif lower.startswith(("model printing time:", "total estimated time:")):
            r.seconds = duration(re.split("total estimated time:", lower)[-1].split(";")[0])
        else:
            parts = re.split(r"\s*[:=]\s*", text, maxsplit=1)
            if len(parts) != 2:
                return
            key, value = parts
            key = key.lower()
            if key in {"layer_count", "total layer number", "total layers", "total layer count", "layers"}:
                if value.isdecimal() and len(value) <= 5:
                    r.layer_count = int(value)
            elif key in {"z", "z_height", "z height"} and self.layer and re.fullmatch(DECIMAL, value):
                self.layer.z = float(value)
            elif key in {"time", "estimated printing time (normal mode)", "estimated printing time"}:
                r.seconds = duration(value) or r.seconds
            elif key == "time_elapsed":
                elapsed = duration(value)
                if elapsed and r.seconds:
                    self.left = max(0, r.seconds - elapsed)
                    self.pct = min(100, round(100 * elapsed / r.seconds, 1))
            elif key in {"flavor", "gcode_flavor", "g-code flavor"}:
                r.flavor = re.sub("klipper", "Klipper", file_name(value)[:48], flags=re.I)
                r.flavor = re.sub("marlin", "Marlin", r.flavor, flags=re.I)
            elif key in {"printer_model", "printer model"}:
                r.machine = file_name(value)[:64]
            elif key == "filament_type":
                r.materials = {
                    index: file_name(item.strip())[:34]
                    for index, item in enumerate(re.split("[,;]", value)[:64])
                    if item.strip()
                }
                r.material = ", ".join(dict.fromkeys(r.materials.values()))[:56]
            elif key in {"filament_colour", "filament_color"}:
                r.colours = {
                    index: item.strip()[:7].upper()
                    for index, item in enumerate(re.split("[,;]", value)[:64])
                    if re.fullmatch("#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", item.strip())
                }
            elif key in {"total filament used [g]", "filament used [g]", "total filament weight [g]"}:
                weights = {
                    index: float(item)
                    for index, item in enumerate(re.split("[,;]", value)[:64])
                    if re.fullmatch(DECIMAL, item.strip()) and 0 < float(item) <= 1e6
                }
                if key == "filament used [g]":
                    r.weights = weights
                grams = sum(weights.values())
                if 0 < grams <= 1e6:
                    r.grams = round(grams, 2)

    def motion(self, code, fields):
        self.moves = True
        x, y, e = self.x, self.y, self.e
        previous_z = self.z
        unit = 25.4 if self.inches else 1.0
        rel = self.relative and code != "G92"
        for axis, v in fields:
            distance = float(v) * unit
            if axis in "Xx":
                self.x = (self.x or 0) + distance if rel else distance
            elif axis in "Yy":
                self.y = (self.y or 0) + distance if rel else distance
            elif axis in "Zz":
                self.z = (self.z or 0) + distance if rel else distance
            elif axis in "Ee":
                self.e = (self.e or 0) + distance if self.relative_e and code != "G92" else distance
        if code == "G92":
            return
        if self.e is None or self.e <= (e or 0) or None in (x, y, self.x, self.y):
            return
        if (x, y) == (self.x, self.y) and code not in {"G2", "G3", "G02", "G03"}:
            return
        # For unmarked files group only sustained extrusion planes. Don't
        # count Z-hop travel, retraction, or each segment in a rising helix.
        if not self.layer or (
            self.report.inferred
            and self.z is not None
            and self.layer.z is not None
            and previous_z == self.z
            and abs(self.z - self.layer.z) >= 0.01
        ):
            if len(self.report.layers) >= MAX_LAYERS:
                self.report.partial = self.layer.partial = True
                return
            self.begin(len(self.report.layers) + 1, "inferred")
            self.report.inferred = True
        layer = self.layer
        if (
            max(map(abs, (x, y, self.x, self.y))) > 100000
            or len(layer.traces) >= 4 * MAX_PER_LAYER
            or self.report.segments >= MAX_SEGMENTS
        ):
            self.report.partial = layer.partial = True
            return
        if code in {"G2", "G3", "G02", "G03"}:
            offsets = {a.upper(): float(v) * unit for a, v in fields if a.upper() in "IJRP"}
            if self.absolute_centre:
                if "I" in offsets:
                    offsets["I"] -= x
                if "J" in offsets:
                    offsets["J"] -= y
            points = (
                arc_points(x, y, self.x, self.y, code in {"G2", "G02"}, offsets)
                if self.xy_plane and not offsets.get("P")
                else None
            )
            if (
                not points
                or len(layer.tools) + len(points) > MAX_PER_LAYER
                or self.report.segments + len(points) > MAX_SEGMENTS
            ):
                self.report.partial = layer.partial = True
                return
            layer.arcs += 1
            self.report.arcs += 1
        elif (x, y) != (self.x, self.y):
            points = ((self.x, self.y),)
        else:
            return
        if not layer.traces:
            if layer.z is None:
                layer.z = self.z
            layer.pct, layer.left = self.pct, self.left
        for u, v in points:
            layer.traces.extend((x, y, u, v))
            layer.tools.append(self.tool if self.tool is not None else UNKNOWN_TOOL)
            x, y = u, v
        self.report.segments += len(points)

    def line(self, text):
        if text.startswith(";"):
            if len(text) < 1024 and (
                "=" in text
                or ":" in text
                or text[1:]
                .lstrip()
                .lower()
                .startswith(
                    ("generated", "layer", "change_layer", "bambustudio ", "orcaslicer ", "prusaslicer ")
                )
            ):
                self.comment(text[1:].strip())
            return
        match = CODE.match(text)
        if not match:
            return
        code = match[1].upper()
        values = text[match.end() :].split(";", 1)[0].split("*", 1)[0]
        r = self.report
        if code in {"G0", "G1", "G2", "G3", "G00", "G01", "G02", "G03", "G92"}:
            if "(" in values:
                values = re.sub(r"\([^)]*(?:\)|$)", "", values)
            self.motion(code, AXIS.findall(values))
        elif code in {"G90", "G91"}:
            self.relative = code == "G91"
            if r.flavor.startswith("Marlin"):
                self.relative_e = self.relative
        elif code in {"G90.1", "G91.1"}:
            self.absolute_centre = code == "G90.1"
        elif code in {"G17", "G18", "G19"}:
            self.xy_plane = code == "G17"
        elif code in {"G20", "G21"}:
            self.inches = code == "G20"
        elif code in {"M82", "M83"}:
            self.relative_e = code == "M83"
        elif code == "M73":
            for k, v in AXIS.findall(values):
                n = float(v)
                if k.upper() == "P" and 0 <= n <= 100:
                    r.has_m73 = True
                    self.pct = n
                elif k.upper() == "R" and 0 <= n <= 525600:
                    self.left = round(n * 60)
                    if self.estimated is None and self.pct == 0:
                        self.estimated = self.left
        elif code == "SET_PRINT_STATS_INFO":
            r.klipper = True
            for key, number in STATS.findall(values):
                if key.upper() == "TOTAL_LAYER":
                    r.layer_count = int(number) or r.layer_count
                elif self.mark_source not in {"slicer", "cura", "numbered"}:
                    self.begin(int(number), "klipper")
        elif code.startswith("T") or code == "ACTIVATE_EXTRUDER":
            tool = re.search(r"\bEXTRUDER\s*=\s*extruder(\d{0,2})\b", values, re.I)
            if code.startswith("T"):
                n = int(code[1:])
            elif tool:
                n = int(tool[1] or 0)
                r.klipper = True
            else:
                return
            if 0 <= n < 64:
                self.tool = n
                r.tools.add(n)
                if self.layer and not self.layer.traces:
                    self.layer.tool = n

    def result(self):
        r = self.report
        if not self.moves and not (r.klipper or r.has_m73 or r.layers):
            raise ValueError("No motion or supported slicer markers found. " + TEXT_FILE)
        r.layer_count = r.layer_count or max((item.number for item in r.layers), default=0)
        r.seconds = r.seconds or self.estimated
        # A constant frame preserves XY alignment as the layer changes. Bound the
        # working set to a single layer, even for large files.
        bounds = []
        for layer in r.layers:
            if layer.traces:
                x, y = layer.traces[::2], layer.traces[1::2]
                bounds.append((min(x), min(y), max(x), max(y)))
        if bounds:
            left, bottom, right, top = zip(*bounds, strict=True)
            r.bounds = min(left), min(bottom), max(right), max(top)
        return r


def inspect_file(path, cancelled=lambda: False, progress=None, *, plate=None, catalog=None):
    """Scan once on a worker. Open only the selected plate in a project."""
    if cancelled():
        raise InterruptedError()
    with source(path, plate) as (stream, info):
        if catalog:
            catalog(info)
        return inspect_stream(Path(path).name, stream, info, cancelled, progress)


def inspect_stream(name, stream, info, cancelled, progress):
    """Share the same passive, bounded parser with explicit live job previews."""
    parser = Parser(file_name(name))
    parser.report.document = info
    for parser.byte_position, text in lines(stream, info, cancelled, progress):
        parser.line(text)
    if cancelled():
        raise InterruptedError()
    return parser.result()
