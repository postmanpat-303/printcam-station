"""One set of profiles drives the application, discovery and the published list."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS = json.loads((ROOT / "docs" / "verification.json").read_text(encoding="utf-8-sig"))


@dataclass(frozen=True)
class Adapter:
    label: str
    port: int
    guidance: str
    key: str = ""
    required: bool = False
    discover: str = ""
    sample: str = ""


BAMBU = ("LAN access code", True, "Bambu LAN")
BAMBU_INFO = "Check the address and enter the LAN access code from the printer. "
MOON = "Enter the IP of any Klipper printer or its print server. Moonraker uses port 7125 by default. A configured webcam can appear automatically."
STREAM = ":8080/?action=stream"
UNKNOWN = "Unidentified printer"
WINDOW_MODES = {"Anycubic Slicer Next": "Anycubic", "Bambu Studio": "Bambu Lab"}
ADAPTERS = {
    "identify": Adapter("Identify printer", 0, "Review the model before choosing a service."),
    "snap": Adapter(
        "Snapmaker LAN",
        80,
        "The U1 supplies camera snapshots and progress over your local network. No slicer needed.",
        "API key",
        False,
        "Bonjour",
    ),
    "bambu-jpeg": Adapter(
        "Bambu LAN", 8883, BAMBU_INFO + "The camera sends stills at a low frame rate.", *BAMBU
    ),
    "bambu-rtsp": Adapter(
        "Bambu LAN", 8883, BAMBU_INFO + "Live view must be available on the printer.", *BAMBU
    ),
    "bambu-status": Adapter(
        "Bambu status",
        8883,
        BAMBU_INFO + "Status support is experimental. Supply a separate camera URL for video.",
        *BAMBU,
    ),
    "moon": Adapter("Klipper / Moonraker", 7125, MOON, "API key", False, "Bonjour"),
    "qidi": Adapter(
        "QIDI / Moonraker",
        10088,
        "Use the local Fluidd address. Check the port if you use a custom setup.",
        "API key",
        False,
        "",
        ":8080/?action=snapshot",
    ),
    "octo": Adapter(
        "OctoPrint",
        80,
        "Use the OctoPrint server address and a read-only app key. This also works with a Marlin printer connected to OctoPrint.",
        "API key",
        False,
        "Bonjour",
        "/webcam/?action=snapshot",
    ),
    "prusa": Adapter(
        "PrusaLink",
        80,
        "Use your printer’s PrusaLink login or its existing API key. Add a separate local camera for video.",
        "API key",
        True,
        "Bonjour",
    ),
    "creality": Adapter(
        "Creality LAN",
        9999,
        "Status uses a local WebSocket. A fitted camera needs a working MJPEG stream.",
        discover="DNS-SD",
        sample=STREAM,
    ),
    "creality2": Adapter(
        "Creality LAN",
        9999,
        "Status uses a local WebSocket. Newer firmware may restrict video. Add an external camera if needed.",
        discover="DNS-SD",
        sample=":8000/?action=stream",
    ),
    "sdcp": Adapter(
        "SDCP 3",
        3030,
        "Use the printer's local WebSocket. Video requires an available MJPEG stream. Camera settings stay unchanged.",
        discover="SDCP",
        sample=":3031/video",
    ),
    "flash": Adapter(
        "Flashforge LAN",
        8898,
        "The stock LAN interface uses a serial number and check code for status. A camera can work separately.",
        "Check code",
        False,
        "Flashforge LAN",
        STREAM,
    ),
    "ulti": Adapter(
        "UltiMaker LAN",
        80,
        "Use the printer's local API. Some firmware limits camera access.",
        discover="Bonjour",
        sample=STREAM,
    ),
    "kobra": Adapter(
        "Anycubic LAN",
        0,
        "Use this option only if LAN Mode is already on. Enabling it disconnects Anycubic Cloud and remote mobile control.",
        discover="SSDP",
    ),
    "camera": Adapter(
        "Camera only",
        0,
        "Use a local JPEG, MJPEG or RTSP feed without a login. RTSP needs H.264 over TCP. Camera-only views have no print status.",
    ),
    "mirror": Adapter(
        "Slicer window",
        0,
        "Choose a visible Device tab and keep it open. Use a wide window. Mirroring cannot detect a frozen video.",
    ),
    "marlin": Adapter(
        "Marlin reports",
        0,
        "Use an existing read-only TCP report stream. Enter IP:port. This reads temperature and SD progress messages without sending commands. Add a camera URL for video.",
    ),
    "rrf": Adapter(
        "Duet / RepRapFirmware",
        80,
        "Enter the address of a standalone RepRapFirmware 3 controller with an open local object model. Add a separate camera URL for video. Password-protected and SBC connections are unsupported.",
    ),
}
GENERIC = {
    "Klipper / Moonraker": "moon",
    "OctoPrint": "octo",
    "Marlin report stream": "marlin",
    "PrusaLink": "prusa",
    "Duet / RepRapFirmware": "rrf",
    "Network camera": "camera",
    "SDCP 3 printer": "sdcp",
    "Creality LAN printer": "creality",
}


@dataclass(frozen=True)
class Profile:
    brand: str
    model: str
    adapter: str
    camera: str = ""
    volume: tuple = ()
    source: str = ""
    codes: tuple = ()
    note: str = ""
    process: str = "FDM"

    @property
    def title(self):
        return f"{self.brand} {self.model}".strip()

    @property
    def size(self):
        return " × ".join(str(v) for v in self.volume) + " mm" if self.volume else ""

    @property
    def tier(self):
        if self.adapter == "mirror":
            return "Windows slicer view"
        result = CHECKS.get(self.title, {})
        if result.get("camera") == result.get("progress") == "Verified":
            return "Direct camera and status verified"
        if result.get("mirror") == "Verified":
            return "Windows slicer view verified"
        if result.get("discovery") == "Verified":
            return "Discovery verified"
        if self.adapter == "camera":
            return "External camera only"
        if self.adapter == "octo":
            return "Print server required"
        if self.adapter == "bambu-status":
            return "Experimental status"
        return "Experimental"

    @property
    def evidence(self):
        test = CHECKS.get(self.title)
        if not test:
            return "No hardware report yet. Use Check to test a direct connection before saving."
        date = test["date"]
        firmware = "Firmware unknown" if test["firmware"] == "Unknown" else "Firmware " + test["firmware"]
        return f"{date}  ·  {test['platform']}  ·  {firmware}\n{test['summary']}"

    @property
    def vendor(self):
        return self.brand or WINDOW_MODES.get(self.model, "")

    def choices(self, windows=False):
        if self.adapter == "mirror":
            return ["mirror"] if windows else []
        result = [self.adapter]
        if self.brand and self.process == "FDM":
            for alt in ["moon", "octo"]:
                if alt not in result:
                    result.append(alt)
        if self.adapter != "camera":
            result.append("camera")
        if windows and self.brand in {"Bambu Lab", "Anycubic"}:
            result.append("mirror")
        return result


def _profiles():
    for row in json.loads((ROOT / "docs" / "printers.json").read_text(encoding="utf-8-sig")):
        yield Profile(**{**row, "volume": tuple(row["volume"]), "codes": tuple(row.get("codes", []))})
    for name, adapter in GENERIC.items():
        yield Profile("", name, adapter, process="")


PROFILES = {p.title: p for p in _profiles()}
# Keep camera-only tiles created by the original release readable.
OLD_CAMERA = "JPEG / MJPEG camera"
PROFILES[OLD_CAMERA] = Profile("", OLD_CAMERA, "camera", process="")
# Existing readers can be offered for future catalogue rows. A download
# cannot register a new driver, URL, command, port or login requirement.
UNLISTED = {
    "bambu-jpeg": "Bambu LAN · JPEG",
    "bambu-rtsp": "Bambu LAN · RTSPS",
    "bambu-status": "Bambu LAN · status",
    "snap": "Snapmaker LAN printer",
    "kobra": "Anycubic LAN printer",
    "creality2": "Creality LAN printer · alternate camera",
    "qidi": "QIDI / Moonraker printer",
    "flash": "Flashforge LAN printer",
    "ulti": "UltiMaker LAN printer",
}
for key, title in UNLISTED.items():
    PROFILES[title] = Profile("", title, key, process="")
PROFILES[UNKNOWN] = Profile("", UNKNOWN, "identify", process="")
for title in WINDOW_MODES:
    PROFILES[title] = Profile("", title, "mirror", process="")
CODES = {code.upper(): p.title for p in PROFILES.values() for code in p.codes}
MODEL_COUNT = sum(bool(p.brand) for p in PROFILES.values())
DEFAULT = "Snapmaker U1"


def match(text, model):
    """Tolerate A1mini, ender 3 and punctuation in family names."""

    def clean(s):
        return re.sub(r"[^\w+]", "", s.casefold())

    title = clean(model)
    return all(
        (
            re.search(r"\b" + re.escape(piece.casefold()), model.casefold()) is not None
            if len(piece) == 1 and piece.isalpha()
            else clean(piece) in title
        )
        for piece in text.split()
    )


def matches(text):
    """Keep printer families together. Prioritise named connection types on search."""

    def rank(item):
        title, model = item
        if not text.strip():
            return 0

        def simple(s):
            return re.sub(r"[\W_]+", "", s.casefold())

        if simple(text) in {simple(title), simple(model.model)}:
            return 0
        return 2 if model.brand else 1

    for title, p in sorted(PROFILES.items(), key=rank):
        if title in (UNKNOWN, OLD_CAMERA) or title in WINDOW_MODES or title in UNLISTED.values():
            continue
        aliases = (
            " webcam ip camera jpg mjpg jpeg mjpeg rtsp h264"
            if not p.brand and p.adapter == "camera"
            else ""
        )
        if not p.brand and p.adapter == "moon":
            aliases += " klipper mainsail fluidd IP"
        if not p.brand and p.adapter == "octo":
            aliases += " marlin octopi"
        if match(text, " ".join((title, ADAPTERS[p.adapter].label, *p.codes)) + aliases):
            yield title, p
