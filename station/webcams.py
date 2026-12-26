"""Named print-server cameras. Only URLs local to the configured printer are considered.

The saved selection is an opaque reference to one camera. A missing selection must
never fall back to another view of a different printer on a shared server.
"""

import re
from collections import Counter
from dataclasses import dataclass
from urllib.parse import urlsplit

from .devices import camera_url, token


@dataclass(frozen=True)
class Angle:
    slot: str
    name: str
    urls: tuple[str, ...]
    rotate: int = 0
    flip: bool = False


def endpoint(value, device, origin):
    """Expand relative and printer-local camera addresses, never routing through this computer."""
    if not isinstance(value, str) or not value or len(value) > 512 or value.startswith("//"):
        return ""
    if any(ord(c) < 33 for c in value) or "\\" in value:
        return ""
    try:
        parts = urlsplit(value)
        if not parts.netloc:
            if parts.scheme or not parts.path:
                return ""
            if device.adapter in {"moon", "qidi"} and device.port in range(7125, 7129):
                origin = "http://" + device.ip
            if not value.startswith("/"):
                value = device.prefix + "/" + value
            value = origin + value
        elif parts.hostname in ("127.0.0.1", "localhost") and parts.username is None:
            # The server's loopback address is never the viewer's loopback address.
            value = parts._replace(
                netloc=device.ip + (f":{parts.port}" if parts.port is not None else "")
            ).geturl()
        return camera_url(value, device.ip, automatic=True, prefix=device.prefix)
    except ValueError:
        return ""


def _title(raw, fallback):
    if not isinstance(raw, str) or not re.fullmatch(r"[\w .()+-]{1,48}", raw.strip()):
        return fallback
    return " ".join(raw.split()) or fallback


def _moon(data):
    result = data.get("result")
    entries = result.get("webcams") if isinstance(result, dict) else None
    for row in entries[:12] if isinstance(entries, list) else ():
        if not isinstance(row, dict) or row.get("enabled", True) is not True:
            continue
        r = row.get("rotation")
        deg = r if type(r) is int and r in (0, 90, 180, 270) else 0
        hor = row.get("flip_horizontal") is True
        vert = row.get("flip_vertical") is True
        yield (
            row.get("name"),
            row.get("uid"),
            (row.get("snapshot_url"), row.get("stream_url")),
            (deg + 180 * vert) % 360,
            hor != vert,
        )


def _octo(data):
    webcam = data.get("webcam") or {}
    if not isinstance(webcam, dict):
        webcam = {}
    entries = webcam.get("webcams")
    if isinstance(entries, dict):
        entries = list(entries.values())[:12]
    if isinstance(entries, list) and entries:
        rows = [row for row in entries[:12] if isinstance(row, dict)]
        default = webcam.get("defaultWebcam")
        rows.sort(key=lambda row: row.get("name") != default)
    else:
        rows = [webcam]
        old = data.get("plugins")
        classic = old.get("classicwebcam") if isinstance(old, dict) else None
        if isinstance(classic, dict):
            rows.append(classic)
    for row in rows:
        if row.get("enabled", True) is not True:
            continue
        if isinstance(row.get("config"), dict):
            row = row["config"]
            if row.get("enabled", True) is not True:
                continue
        compat = row.get("compat")
        urls = compat if isinstance(compat, dict) else row
        # OctoPrint applies flips before a 90 degree counter-clockwise rotation.
        hor = row.get("flipH") is True
        vert = row.get("flipV") is True
        rotate = row.get("rotate90") is True
        if rotate:
            hor, vert = vert, hor
        yield (
            row.get("displayName") or row.get("name"),
            row.get("name"),
            (urls.get("snapshot") or urls.get("snapshotUrl"), urls.get("stream") or urls.get("streamUrl")),
            (270 * rotate + 180 * vert) % 360,
            hor != vert,
        )


def angles(data, device, origin):
    """Parse only bounded display metadata and local video paths, discarding the original response."""
    if not isinstance(data, dict):
        return ()
    raw = _octo(data) if device.adapter == "octo" else _moon(data)
    valid = []
    seen = set()
    for name, uid, paths, deg, flip in raw:
        urls = []
        for path in paths:
            url = endpoint(path, device, origin)
            if url and url not in seen:
                urls.append(url)
                seen.add(url)
        if urls:
            valid.append((_title(name, "Camera"), _title(uid, ""), tuple(urls), deg, flip))
    uids = Counter(row[1] for row in valid)
    titles = Counter(row[0] for row in valid)
    result = []
    for i, (name, uid, urls, rotate, flip) in enumerate(valid, 1):
        key = "id:" + uid if uid and uids[uid] == 1 else "url:" + urls[0]
        if titles[name] > 1:
            name = f"{name} · {i}"
        result.append(Angle(token(device.adapter, key), name, urls, rotate, flip))
    return tuple(result)


def candidates(d, base, sources):
    """Return ordered (URL, angle ID) pairs. An explicit selection only uses its own feeds."""
    if d.camera:
        return [(d.camera, "")]
    if d.adapter == "snap":
        return [(base + "/server/files/camera/monitor.jpg", "")]
    if d.adapter not in {"moon", "octo", "qidi"}:
        return [(f"http://{d.ip}" + d.link.sample, "")]
    result = {}
    for entry in sources:
        if not d.camera_slot or entry.slot == d.camera_slot:
            for path in entry.urls:
                result.setdefault(path, entry.slot)
    if d.camera_slot or sources:
        return list(result.items())
    # Conventional endpoints are useful when the print server has an empty list.
    # Honor the instance path to avoid falling back to another printer's proxy.
    if d.prefix or d.adapter == "octo":
        fallback = base + "/webcam/?action=snapshot"
    else:
        fallback = f"http://{d.ip}" + (d.link.sample or "/webcam/?action=snapshot")
    result.setdefault(fallback, "")
    result.setdefault(fallback.replace("action=snapshot", "action=stream"), "")
    return list(result.items())
