"""Validation and changes to a wall. A discovery record is never an authority for a key."""

import hashlib
import re
import uuid
from dataclasses import dataclass, field, replace
from ipaddress import IPv4Address, IPv4Network
from urllib.parse import parse_qsl, urlsplit

from .alerts import AlertOptions
from .catalog import ADAPTERS, PROFILES

LAN = tuple(map(IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
CAM_PORTS = {
    80,
    443,
    8080,
    8081,
    8082,
    8083,
    8084,
    8085,
    8086,
    8087,
    8088,
    8089,
    7125,
    10088,
    4408,
    3031,
    8000,
}
MAX_AUTO = 24


def private(host):
    try:
        return isinstance(host, str) and any(IPv4Address(host) in network for network in LAN)
    except ValueError:
        return False


ROUTED = frozenset({"moon", "qidi", "octo"})


def route_prefix(value, adapter):
    """Keep distinct local print services on a shared host separate."""
    if not isinstance(value, str):
        raise ValueError("Check the service path.")
    if value in ("", "/"):
        return ""
    if (
        adapter not in ROUTED
        or len(value) > 112
        or not re.fullmatch(r"(?:/[a-zA-Z0-9][a-zA-Z0-9._~-]{0,47}){1,4}/?", value)
    ):
        raise ValueError("Use a simple path such as /octoprint, without queries or credentials.")
    return value.removesuffix("/")


def service_location(value, adapter, default_port):
    """Accept an IP, IP:port or an HTTP print server with an optional route prefix."""
    value = value.strip()
    if private(value) and adapter != "marlin":
        return value, default_port, ""
    try:
        supplied = "://" in value
        url = urlsplit(value if supplied else "//" + value)
        if (
            (
                supplied
                and (
                    url.scheme != "http"
                    or adapter not in {"moon", "octo", "qidi", "snap", "prusa", "ulti", "flash", "rrf"}
                )
            )
            or url.username is not None
            or url.password is not None
            or url.fragment
            or url.query
            or "\\" in value
            or "?" in value
            or "#" in value
            or not private(url.hostname)
            or url.port == 0
            or url.netloc.endswith(":")
            or any(ord(c) < 33 for c in value)
        ):
            raise ValueError()
        port = url.port or (80 if supplied else default_port)
        if adapter == "marlin" and not port:
            raise ValueError()
        if (adapter.startswith("bambu") or adapter == "kobra") and port != default_port:
            raise ValueError()
        return url.hostname, port, route_prefix(url.path, adapter)
    except ValueError:
        if adapter == "marlin":
            raise ValueError(
                "Enter the IP and port of your existing report stream, for example 192.168.1.50:5001."
            ) from None
        raise ValueError(
            "Enter a private IPv4 address or a local server address such as 192.168.1.50:7125. Leave out passwords, queries and fragments."
        ) from None


def camera_url(url, host="", automatic=False, prefix=""):
    """No URLs with credentials, authorities supplied by another printer, or secrets in queries."""
    if not isinstance(url, str) or len(url) > 512 or any(ord(c) < 33 for c in url) or "\\" in url:
        raise ValueError("Check the camera address.")
    p = urlsplit(url)
    rtsp = p.scheme == "rtsp"
    if (
        p.scheme not in ("http", "https", "rtsp")
        or (rtsp and automatic)
        or p.username is not None
        or not private(p.hostname)
        or p.fragment
        or (host and p.hostname != host)
        or p.port == 0
        or p.netloc.endswith(":")
    ):
        raise ValueError("Use a private IPv4 camera URL without logins or fragments.")
    if automatic and p.port and p.port not in CAM_PORTS:
        raise ValueError("Specify this camera port manually.")
    allowed = {"camera": None, "cam": None, "channel": None}
    if rtsp:
        if (
            not url.isascii()
            or not re.fullmatch(r"[a-zA-Z0-9._~+/-]*", p.path)
            or ".." in p.path.split("/")
            or "%" in p.query
        ):
            raise ValueError("Use a plain RTSP path such as /stream1, without credentials.")
        allowed.update({"subtype": None, "stream": None})
    else:
        allowed["action"] = {"snapshot", "stream"}
    for key, value in parse_qsl(p.query, keep_blank_values=True, strict_parsing=True):
        if key not in allowed or (
            value not in allowed[key] if allowed[key] else not re.fullmatch(r"\d{1,3}", value)
        ):
            raise ValueError("Use a plain stream URL with no tokens or keys.")
    path = p.path or "/"
    if prefix and path.startswith(prefix + "/"):
        path = path[len(prefix) :]
    if automatic and not re.fullmatch(
        r"/(?:(?:webcam|camera)\d*|(?:(?:webcam|camera)\d*/)?(?:video|stream|mjpeg|snapshot(?:\.jpg)?|(?:video|stream)\.mjpg|snap\.jpg)?)",
        path,
        re.I,
    ):
        raise ValueError("Specify this camera path manually.")
    return url


def expected_video(device):
    return (
        device.video
        and device.adapter not in {"mirror", "identify"}
        and (device.adapter not in {"bambu-status", "marlin", "prusa", "rrf"} or bool(device.camera))
    )


def expected_reports(device):
    return device.adapter not in {"camera", "mirror", "identify"} and not (
        device.adapter == "flash" and not device.serial
    )


def token(adapter, identity):
    if not identity:
        return ""
    return hashlib.sha256(f"{adapter}/{identity}".encode()).hexdigest()


def validate_pin(value):
    return not value or bool(re.fullmatch(r"[a-f0-9]{64}", value))


@dataclass(frozen=True)
class Found:
    model: str
    ip: str
    port: int = 0
    identity: str = ""
    friendly: str = ""
    hint: str = ""
    prefix: str = ""
    flash_serial: str = field(default="", repr=False)

    # Only open, compatible adapters receive an automatic read-only connection.
    @property
    def autorun(self):
        return PROFILES[self.model].adapter in {"moon", "octo", "snap", "sdcp", "ulti", "flash"}

    @property
    def alias(self):
        port = self.port or ADAPTERS[PROFILES[self.model].adapter].port
        return f"{self.model}@{self.ip}:{port}{self.prefix}"

    def validate(self):
        if self.model not in PROFILES or not private(self.ip) or not validate_pin(self.identity):
            raise ValueError("Invalid discovery record.")
        if self.friendly and not re.fullmatch(r"[\w .()+-]{1,36}", self.friendly):
            raise ValueError("Invalid local display name.")
        if self.hint and not re.fullmatch(r"[\w .()+-]{1,64}", self.hint):
            raise ValueError("Invalid printer model.")
        adapter = PROFILES[self.model].adapter
        if self.flash_serial and (
            adapter != "flash"
            or not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", self.flash_serial)
            or token("flash", self.flash_serial) != self.identity
        ):
            raise ValueError("Invalid printer identity.")
        if route_prefix(self.prefix, adapter) != self.prefix:
            raise ValueError("Invalid service path.")
        default = ADAPTERS[adapter].port
        if self.port not in {0, default} and self.port not in {
            80,
            5000,
            5001,
            7125,
            7126,
            7127,
            7128,
            8080,
            4408,
            10088,
        }:
            raise ValueError("Unrecognised advertised port.")
        return self


def check_area(area):
    """A slicer rectangle is saved in ten-thousandths of the source window."""
    if not isinstance(area, (tuple, list)):
        raise ValueError("Invalid slicer area.")
    if area:
        if len(area) != 4 or not all(type(v) is int and v >= 0 for v in area):
            raise ValueError("Invalid slicer area.")
        x, y, w, h = area
        if min(w, h) < 100 or max(x + w, y + h) > 10000:
            raise ValueError("Select an area within the slicer window.")
    return tuple(area)


@dataclass(frozen=True)
class Device:
    name: str
    model: str
    ip: str
    adapter: str
    port: int = 0
    camera: str = ""
    source: str = ""
    serial: str = ""
    uid: str = field(default_factory=lambda: uuid.uuid4().hex)
    identity: str = ""
    pin: str = ""
    confirmed: bool = True
    saved: bool = False
    rotate: int = 0
    flip: bool = False
    video: bool = True
    automatic: bool = False
    view_area: tuple = ()
    status_area: tuple = ()
    auto_orient: bool = True
    hint: str = ""
    prefix: str = ""
    camera_slot: str = ""
    prusa_user: str = ""

    def __post_init__(self):
        object.__setattr__(self, "view_area", check_area(self.view_area))
        object.__setattr__(self, "status_area", check_area(self.status_area))

    @classmethod
    def found(cls, f):
        f.validate()
        adapter = PROFILES[f.model].adapter
        name = f.friendly.strip() or f.hint or f.model
        return cls(
            name,
            f.model,
            f.ip,
            adapter,
            port=f.port or ADAPTERS[adapter].port,
            identity=f.identity,
            confirmed=f.autorun,
            automatic=True,
            hint=f.hint,
            prefix=f.prefix,
        )

    @property
    def profile(self):
        return PROFILES[self.model]

    @property
    def link(self):
        return ADAPTERS[self.adapter]

    @property
    def access_label(self):
        if self.adapter == "prusa":
            return "PrusaLink login"
        return self.link.key

    @property
    def service(self):
        base = self.ip, self.adapter, self.port or self.link.port
        # Retain exactly the same OS credential identifiers for unprefixed 1.0 connections.
        return (*base, self.prefix) if self.prefix else base

    def validation(self, windows=False):
        if self.model not in PROFILES or self.adapter not in self.profile.choices(windows):
            raise ValueError("Select a model and a compatible connection.")
        if not all(
            isinstance(s, str)
            for s in (
                self.name,
                self.ip,
                self.serial,
                self.camera,
                self.source,
                self.uid,
                self.pin,
                self.identity,
                self.hint,
                self.prefix,
                self.camera_slot,
                self.prusa_user,
            )
        ):
            raise ValueError("Invalid device fields.")
        if not all(
            isinstance(b, bool)
            for b in (self.confirmed, self.saved, self.flip, self.video, self.automatic, self.auto_orient)
        ):
            raise ValueError("Invalid device options.")
        if (
            not re.fullmatch(r"[a-f0-9]{32}", self.uid)
            or not validate_pin(self.pin)
            or not validate_pin(self.identity)
        ):
            raise ValueError("Invalid local device record.")
        if not self.name.strip() or len(self.name) > 64 or any(ord(c) < 32 for c in self.name):
            raise ValueError("Use a name between 1 and 64 characters.")
        if (
            self.rotate not in (0, 90, 180, 270)
            or not isinstance(self.port, int)
            or not 0 <= self.port <= 65535
        ):
            raise ValueError("Check the port and camera orientation.")
        if (self.link.port or self.adapter == "marlin") and not self.port:
            raise ValueError("Enter a port between 1 and 65535.")
        if (self.adapter not in ("mirror", "camera") or self.ip) and not private(self.ip):
            raise ValueError("Enter a private IPv4 address, for example 192.168.1.50.")
        if self.adapter == "mirror" and not self.source:
            raise ValueError("Choose an open slicer window.")
        if self.hint and not re.fullmatch(r"[\w .()+-]{1,64}", self.hint):
            raise ValueError("Invalid printer model.")
        if self.prefix != route_prefix(self.prefix, self.adapter):
            raise ValueError("Invalid service path.")
        if not validate_pin(self.camera_slot) or (
            self.camera_slot and (self.adapter not in ROUTED or self.camera)
        ):
            raise ValueError("Check the selected camera or choose Automatic.")
        if self.serial and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", self.serial):
            raise ValueError("Check the serial number.")
        if self.prusa_user and (
            self.adapter != "prusa"
            or not re.fullmatch(r"[a-zA-Z0-9_@.+ -]{1,96}", self.prusa_user)
            or not self.prusa_user.strip()
        ):
            raise ValueError("Check your PrusaLink username.")
        if self.camera or self.adapter == "camera":
            camera_url(self.camera)
        if self.adapter == "camera" and not self.video:
            raise ValueError("Camera-only views need video.")
        return self

    def ready(self, key):
        return self.adapter != "identify" and self.confirmed and (not self.link.required or bool(key))

    def same_secret_target(self, other):
        return (
            self.uid == other.uid
            and self.service == other.service
            and self.model == other.model
            and self.serial == other.serial
            and self.prusa_user == other.prusa_user
        )


def same_endpoint(a, b):
    if a.adapter == "mirror" or b.adapter == "mirror":
        return a.adapter == b.adapter and a.source == b.source
    if a.adapter == "camera" or b.adapter == "camera":
        return a.adapter == b.adapter and a.camera == b.camera
    return a.service == b.service


def aliases(d):
    """Snapmaker and its default Moonraker instance describe a single device."""
    if not d.ip:
        return set()
    result = {Found(d.model, d.ip, d.port, prefix=d.prefix).alias}
    if d.prefix:
        if d.adapter in {"moon", "qidi", "octo"}:
            generic = "OctoPrint" if d.adapter == "octo" else "Klipper / Moonraker"
            result.add(Found(generic, d.ip, d.port, prefix=d.prefix).alias)
        return result
    if d.adapter == "snap" or (d.adapter == "moon" and d.port in (80, 7125)):
        result.update(
            {"Snapmaker U1@" + d.ip + ":80", *(f"Klipper / Moonraker@{d.ip}:{port}" for port in (80, 7125))}
        )
    elif d.adapter == "moon":
        result.add(f"Klipper / Moonraker@{d.ip}:{d.port}")
    elif d.adapter == "octo":
        result.add(f"OctoPrint@{d.ip}:{d.port}")
    elif d.adapter in {"creality", "creality2"}:
        result.add(f"Creality LAN printer@{d.ip}:{d.port or d.link.port}")
    elif d.adapter == "ulti":
        result.add(f"UltiMaker LAN printer@{d.ip}:{d.port or d.link.port}")
    elif d.adapter == "prusa":
        result.add(f"PrusaLink@{d.ip}:{d.port or d.link.port}")
    return result


PAGE_INTERVALS = (0, 15, 30, 60)


@dataclass
class Wall:
    devices: list = field(default_factory=list)
    hidden: set = field(default_factory=set)
    scan: bool = True
    theme: str = "Standard Dark"
    capacity: int = 4
    lookup: bool | None = None
    alerts: AlertOptions = field(default_factory=AlertOptions)
    cycle_seconds: int = 0

    def reorder(self, uids):
        """Only change positions. Keep printers discovered while the list was open."""
        existing = {d.uid: d for d in self.devices}
        ordered = [existing.pop(uid) for uid in uids if uid in existing]
        self.devices[:] = [*ordered, *existing.values()]

    def forget(self, d):
        self.devices.remove(d)
        if d.ip:
            self.hidden.update(aliases(d))
            if d.identity:
                self.hidden.add(d.identity)

    def set_device(self, d):
        if any(s.uid != d.uid and same_endpoint(s, d) for s in self.devices):
            raise ValueError("This connection already has a tile. Edit it on the wall.")
        for i, current in enumerate(self.devices):
            if current.uid == d.uid:
                self.devices[i] = d
                break
        else:
            self.devices.append(d)
        self.hidden.difference_update(aliases(d))
        self.hidden.discard(d.identity)

    def discover(self, f, protected=()):
        """Return (event, device). Never retarget an authenticated or manually entered device."""
        f.validate()
        if f.alias in self.hidden or (f.identity and f.identity in self.hidden):
            return "hidden", None
        incoming = Device.found(f)
        for i, d in enumerate(self.devices):
            if f.identity and f.identity == d.identity:
                if d.ip != f.ip:
                    # An announcement is only a hint. Require owner review before moving.
                    return "moved", d
                return "known", d
            if f.ip != d.ip:
                continue
            if d.model == f.model and d.adapter == "mirror" and d.prefix == f.prefix:
                return "known", d
            if same_endpoint(d, incoming) or (
                d.adapter in ("snap", "moon", "creality", "creality2") and f.alias in aliases(d)
            ):
                if (
                    d.automatic
                    and not d.saved
                    and d.uid not in protected
                    and not d.pin
                    and not d.camera
                    and not d.camera_slot
                    and not d.prefix
                    and d.model == "Klipper / Moonraker"
                    and incoming.adapter == "snap"
                ):
                    # Only refine an untouched, unauthenticated automatic tile.
                    change = replace(incoming, uid=d.uid)
                    self.devices[i] = change
                    return "upgraded", change
                if f.identity and not d.identity and d.model == f.model:
                    self.devices[i] = replace(d, identity=f.identity)
                    return "identified", self.devices[i]
                return "known", d
        if len(self.devices) >= MAX_AUTO:
            return "limit", None
        if any(other.name == incoming.name for other in self.devices):
            hint = incoming.prefix or f"{incoming.ip}:{incoming.port}"
            incoming = replace(incoming, name=f"{incoming.name[:38]} · {hint[-22:]}")
        self.devices.append(incoming)
        return "added", incoming
