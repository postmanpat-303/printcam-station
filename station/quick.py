"""Hints for owner-supplied addresses, independent of discovery and printer credentials."""

import re
from contextlib import closing
from dataclasses import replace
from urllib.parse import urlsplit

from .catalog import GENERIC
from .devices import private
from .localname import local_host
from .transport import AccessRequired, Local, Unsupported


def is_address(value):
    """Treat URLs and IP-like input as local setup, never as online search text."""
    text = value.strip()
    return (
        "://" in text
        or bool(local_host(text))
        or bool(re.match(r"^(?:\d{1,3}\.){3}\d{1,3}(?:[:/?#]|$)", text))
    )


def parse_address(value):
    text = value.strip()
    if not text or len(text) > 512 or "\\" in text or any(ord(c) < 33 for c in text):
        return None
    try:
        parts = urlsplit(text if "://" in text else "//" + text)
        if (
            parts.scheme not in ("", "http", "https", "rtsp")
            or parts.username is not None
            or not (private(parts.hostname) or local_host(text))
            or parts.port == 0
            or parts.fragment
            or parts.netloc.endswith(":")
        ):
            return None
        return parts
    except ValueError:
        return None


def hint(value):
    p = parse_address(value)
    if not p:
        return ""
    if (
        p.scheme == "rtsp"
        or re.search(r"(?:\.jpe?g|\.mjpg|\.mjpeg|/(?:video|stream|mjpeg|snapshot))/?$", p.path, re.I)
        or re.search(r"(?:^|&)action=(?:stream|snapshot)(?:&|$)", p.query, re.I)
    ):
        return "camera"
    if not p.query:
        if p.port and 7125 <= p.port <= 7128:
            return "moon"
        if (
            re.search(r"/octo(?:print|pi)?(?:[0-9._-]+)?/?$", p.path, re.I)
            or p.port in (5000, 5001)
            or local_host(value) in ("octopi.local", "octoprint.local")
        ):
            return "octo"
    return ""


def already_on_wall(value, devices):
    """Offer a shortcut only for unambiguous saved targets. Do not edit or merge them."""
    p = parse_address(value)
    if not p or p.query or p.scheme not in ("", "http") or hint(value) == "camera":
        return None
    port = p.port or (80 if p.scheme else 0)
    path = p.path.removesuffix("/")
    items = [
        d
        for d in devices
        if d.ip == p.hostname and (not port or d.port == port) and (not path or d.prefix == path)
    ]
    return items[0] if len(items) == 1 else None


def can_recognize(d, key):
    return (
        not key
        and d.adapter in {"moon", "octo"}
        and GENERIC.get(d.model) == d.adapter
        and not d.automatic
        and not d.saved
        and not d.camera_slot
        and not d.identity
        and not d.pin
        and not d.serial
        and not d.prusa_user
        and private(d.ip)
    )


def alternate(d):
    """Read one standard status resource on the exact address already chosen by the owner.

    Called only by a user-initiated quick preview after an incompatible HTTP
    reply. No redirects, database lookups, version probes, logins or port changes.
    """
    if not can_recognize(d, ""):
        return
    other = "octo" if d.adapter == "moon" else "moon"
    model = next(k for k, v in GENERIC.items() if v == other)
    candidate = replace(
        d, model=model, adapter=other, name=model if d.name == d.model else d.name
    ).validation()
    try:
        with closing(Local(candidate)) as api:
            if other == "octo":
                data = api.json("/api/job")
                if not isinstance(data.get("progress"), dict) or not isinstance(data.get("job"), dict):
                    return
            else:
                data = api.json("/printer/objects/query?print_stats=state")["result"]["status"][
                    "print_stats"
                ]
            if isinstance(data.get("state"), str) and data["state"].strip():
                return candidate
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        Unsupported,
        AccessRequired,
    ):
        return
