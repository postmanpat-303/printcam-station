"""Resolve one owner-entered .local name over IPv4 mDNS, without system or public DNS.

A lookup suggests numeric LAN addresses. The user must choose one, inspect it
and then check or save as usual. A hostname can never redirect a stored login.
"""

import re
from urllib.parse import urlsplit

from .devices import private

HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local\.?", re.ASCII | re.I)


def local_host(value):
    text = value.strip()
    if not text or len(text) > 512 or "\\" in text or any(ord(c) < 33 for c in text):
        return ""
    try:
        parts = urlsplit(text if "://" in text else "//" + text)
        if (
            parts.scheme in ("", "http", "https", "rtsp")
            and parts.username is None
            and not parts.fragment
            and not parts.netloc.endswith(":")
            and parts.port != 0
            and HOST.fullmatch(parts.hostname or "")
        ):
            return parts.hostname.removesuffix(".")
    except ValueError:
        pass
    return ""


def with_ip(value, name, ip):
    """Replace only the host. Normal service and camera validation still applies."""
    if not name or local_host(value) != name or not private(ip):
        raise ValueError("Check the local address again.")
    text = value.strip()
    prefix = text.index("://") + 3 if "://" in text else 0
    start = prefix + len(name)
    if text[start : start + 1] == ".":
        start += 1
    return text[:prefix] + ip + text[start:]


def resolve(name):
    if not HOST.fullmatch(name):
        return ()
    from zeroconf import AddressResolverIPv4, IPVersion, Zeroconf

    record = AddressResolverIPv4(name.removesuffix(".") + ".")
    with Zeroconf(ip_version=IPVersion.V4Only) as client:
        if not record.request(client, 2800):
            return ()
        return tuple(sorted({ip for ip in record.parsed_addresses(IPVersion.V4Only) if private(ip)}))[:12]


def lookup(name, result):
    try:
        result.put(resolve(name))
    except Exception:
        result.put(())
