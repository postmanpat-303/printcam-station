"""Continuous printer service discovery. No IP range enumeration or automatic pairing."""

import json
import re
import socket
import struct
import threading
import time

from .catalog import CODES, PROFILES, UNKNOWN
from .devices import Found, private, route_prefix, token

SERVICES = [
    "_snapmaker._tcp.local.",
    "_moonraker._tcp.local.",
    "_octoprint._tcp.local.",
    "_prusalink._tcp.local.",
    "_ultimaker._tcp.local.",
]
SERVICES_PTR = "_services._dns-sd._udp.local."
MDNS = ("224.0.0.251", 5353)
FLASH = ("225.0.0.9", 19000)
FLASH_MODELS = {
    0x0023: "Adventurer 5M",
    0x0024: "Adventurer 5M Pro",
    0x0026: "AD5X",
    0x0028: "Creator 5",
    0x0029: "Creator 5 Pro",
}
SSDP = ("239.255.255.250", 1900)
TYPES = {"20025": "Anycubic Kobra S1", "20030": "Anycubic Kobra X"}


def hint_text(value, brand=""):
    """Model fields only. An instance name or a serial is never a search term."""
    if isinstance(value, bytes):
        value = value.decode("utf8", "ignore")
    if not isinstance(value, str):
        return ""
    v = " ".join(value.split())
    if not v or not re.fullmatch(r"[\w .()+-]{1,64}", v):
        return ""
    if brand and not v.casefold().startswith(brand.casefold()):
        v = brand + " " + v
    return v if len(v) <= 64 else ""


def header(data, name):
    text = data[:8192].decode("ascii", "replace")
    match = re.search(r"(?im)^" + re.escape(name) + r"\.?[ \t]*:[ \t]*([^\r\n]{1,160})", text)
    return match[1].strip() if match else ""


def bambu(data):
    title = CODES.get(header(data, "DevModel.bambu.com").upper())
    if title and PROFILES[title].brand == "Bambu Lab":
        return PROFILES[title].model


def anycubic(data):
    for key in ("ST", "NT"):
        m = re.fullmatch(r"(?:urn:)?ac:3dprinter:(\d+)", header(data, key), re.I)
        if m and m[1] in TYPES:
            return TYPES[m[1]]


def sdcp(data, host):
    try:
        rsp = json.loads(data[:8192])["Data"]
        if not str(rsp["ProtocolVersion"]).lower().startswith(("v3.", "3.")):
            return
        if rsp.get("MainboardIP", host) != host:
            return
        identity = str(rsp["MainboardID"])
        if not re.fullmatch(r"[\w-]{6,80}", identity):
            return
        machine = str(rsp["MachineName"]).casefold().replace("elegoo", "").strip()
        match = next(
            (
                k
                for k, p in PROFILES.items()
                if p.adapter == "sdcp" and p.brand and p.model.casefold() == machine
            ),
            "SDCP 3 printer",
        )
        hint = hint_text(rsp["MachineName"]) if match == "SDCP 3 printer" else ""
        return Found(match, host, 3030, token("sdcp", identity), hint=hint)
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        return


def flashforge(data, host):
    """Recognise modern Flashforge replies by their product fields, not mutable nicknames."""
    if not 276 <= len(data) <= 512:
        return
    vid, pid, _, family, http = struct.unpack_from("!5H", data, 0x86)
    if vid != 0x2B71 or pid not in FLASH_MODELS or family != 0x5A02 or http != 8898:
        return
    raw = data[0x92:0x112].partition(b"\0")[0]
    if not re.fullmatch(rb"[A-Za-z0-9_-]{6,64}", raw):
        return
    serial = raw.decode("ascii")
    return Found("Flashforge " + FLASH_MODELS[pid], host, http, token("flash", serial), flash_serial=serial)


def service_question():
    """Standard DNS-SD service type question for Creality's per-device UDP type."""
    from zeroconf import DNSOutgoing, DNSQuestion

    packet = DNSOutgoing(0, multicast=False)
    packet.add_question(DNSQuestion(SERVICES_PTR, 12, 1))
    return packet.packets()[0]


def creality(data, host):
    """A responder may be a proxy. Offer a review tile and never contact it automatically."""
    from zeroconf import DNSIncoming, DNSPointer

    if not 12 <= len(data) <= 8192:
        return
    try:
        msg = DNSIncoming(data)
        if not msg.valid or not msg.is_response() or not 1 <= msg.num_answers <= 128:
            return
        identities = {
            entry.alias.casefold()
            for entry in msg.answers()
            if isinstance(entry, DNSPointer)
            and entry.ttl > 0
            and entry.name.casefold() == SERVICES_PTR
            and re.fullmatch(r"_creality-[a-f0-9]{12,16}\._udp\.local\.", entry.alias, re.I | re.ASCII)
        }
    except (ValueError, TypeError, IndexError, AttributeError, OverflowError, struct.error):
        return
    if len(identities) == 1:
        return Found("Creality LAN printer", host, 9999, token("creality", identities.pop()))


def datagram(kind, data, host):
    if not private(host):
        return
    if kind == "Creality":
        return creality(data, host)
    if kind == "Flashforge":
        return flashforge(data, host)
    if kind == "SDCP":
        return sdcp(data, host)
    if kind == "Bambu":
        model = bambu(data)
        if b"ssdp:byebye" in data.lower():
            return
        if not model:
            code = header(data, "DevModel.bambu.com")
            if (
                re.fullmatch(r"[a-zA-Z0-9_-]{2,18}", code)
                and header(data, "USN")
                and header(data, "NTS").lower() in {"ssdp:alive", "ssdp:update"}
            ):
                return Found(
                    UNKNOWN,
                    host,
                    identity=token("bambu-status", header(data, "USN").split("::")[0]),
                    hint="Bambu Lab " + code,
                )
            return
        title = "Bambu Lab " + model
    elif kind == "Anycubic":
        title = anycubic(data)
        if not title:
            code = re.fullmatch(r"(?:urn:)?ac:3dprinter:(\d{4,6})", header(data, "ST"), re.I)
            if code and header(data, "USN"):
                return Found(
                    UNKNOWN,
                    host,
                    identity=token("kobra", header(data, "USN").split("::")[0]),
                    hint="Anycubic " + code[1],
                )
            return
    else:
        return
    uid = header(data, "USN").split("::")[0]
    return Found(title, host, identity=token(PROFILES[title].adapter, uid))


def bonjour(service, name, host, port, props):
    if not private(host):
        return
    friendly = ""
    hint = ""
    prefix = ""
    if service == SERVICES[0]:
        family = (props.get(b"machine_type") or b"").lower().strip()
        if family not in (b"snapmaker u1", b"u1"):
            hint = hint_text(props.get(b"machine_type"), "Snapmaker")
            if hint:
                return Found(UNKNOWN, host, identity=token("snap", name), hint=hint)
            return
        # The Snapmaker record advertises the link service, not its HTTP port.
        model = "Snapmaker U1"
        alias = (props.get(b"device_name") or b"").decode("utf8", "ignore").strip()
        if re.fullmatch(r"[\w .()+-]{1,36}", alias):
            friendly = alias
        port = 80
        uid = (props.get(b"sn") or b"").decode("utf8", "ignore") or name
    elif service == SERVICES[4]:
        # A Cura cluster can expose several machines. Keep one-to-one
        # camera attribution by only taking a standalone printer here.
        if port != 80 or props.get(b"type") != b"printer" or props.get(b"cluster_size", b"1") != b"1":
            return
        return Found("UltiMaker LAN printer", host, port, token("ulti", name))
    elif service == SERVICES[3]:
        # Buddy advertises PrusaLink on TCP 80. The service alone tells us
        # neither the exact printer model nor its owner's choice of login.
        if port != 80:
            return
        return Found("PrusaLink", host, port, token("prusa", name))
    elif service in SERVICES[1:3]:
        model = "Klipper / Moonraker" if service == SERVICES[1] else "OctoPrint"
        # A reverse proxy can serve several printer instances at one IP and port.
        raw = props.get(b"route_prefix" if service == SERVICES[1] else b"path") or b""
        try:
            path = raw.decode("ascii") if isinstance(raw, bytes) else raw
            prefix = route_prefix(path, PROFILES[model].adapter)
        except ValueError:
            return
        # OctoPrint's "model" TXT property describes its host computer.
        fields = (b"printer_model", b"machine_type")
        if service == SERVICES[1]:
            fields += (b"model", b"ty")
        for field in fields:
            hint = hint_text(props.get(field))
            if hint:
                break
        uid = (props.get(b"uuid") or b"").decode("utf8", "ignore") or name
    else:
        return
    return Found(model, host, port, token(PROFILES[model].adapter, uid), friendly, hint, prefix)


class Discovery:
    def __init__(self, report, warn):
        self.report = report
        self.warn = warn
        self.stopped = threading.Event()
        self.seen = {}
        self.lock = threading.Lock()

    def start(self):
        for name, fn in (
            ("Bonjour", self.mdns),
            ("Bambu", self.listen),
            ("Anycubic", self.listen),
            ("SDCP", self.listen),
            ("Flashforge", self.listen),
            ("Creality", self.listen),
        ):
            threading.Thread(
                target=self.supervise, args=(name, fn), daemon=True, name="Discover " + name
            ).start()

    def stop(self):
        self.stopped.set()

    def supervise(self, name, fn):
        while not self.stopped.is_set():
            try:
                fn(name)
            except Exception:
                if not self.stopped.is_set():
                    self.warn(name + " discovery unavailable. You can still add a printer by address.")
                if self.stopped.wait(35):
                    return

    def send(self, d):
        if not d or self.stopped.is_set():
            return
        try:
            d.validate()
        except ValueError:
            return
        with self.lock:
            now = time.monotonic()
            if now - self.seen.get(d.alias, -1000) < 45:
                return
            self.seen = {k: t for k, t in self.seen.items() if now - t < 90}
            if len(self.seen) >= 64:
                return
            self.seen[d.alias] = now
        self.report(d)

    def mdns(self, name):
        from zeroconf import IPVersion, ServiceBrowser, ServiceStateChange, Zeroconf

        with Zeroconf(ip_version=IPVersion.V4Only) as z:

            def found(zeroconf, service_type, name, state_change):
                if state_change == ServiceStateChange.Removed or self.stopped.is_set():
                    return
                info = zeroconf.get_service_info(service_type, name, 1500)
                if info:
                    for host in info.parsed_addresses():
                        d = bonjour(service_type, name, host, info.port, info.properties)
                        if d:
                            self.send(d)
                            break

            browser = ServiceBrowser(z, SERVICES, handlers=[found])
            try:
                self.stopped.wait(300)
            finally:
                browser.cancel()

    def listen(self, name):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.75)
            if name == "Bambu":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("", 2021))
            elif name == "SDCP":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            else:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            next_send = 0
            while not self.stopped.is_set():
                if time.monotonic() >= next_send:
                    next_send = time.monotonic() + 60
                    if name == "SDCP":
                        sock.sendto(b"M99999", ("255.255.255.255", 3000))
                    elif name == "Flashforge":
                        sock.sendto(b"DISCOVER", FLASH)
                    elif name == "Creality":
                        sock.sendto(service_question(), MDNS)
                    elif name == "Anycubic":
                        for device_type in TYPES:
                            msg = (
                                'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: ac:3dprinter:'
                                + device_type
                                + "\r\n\r\n"
                            )
                            sock.sendto(msg.encode("ascii"), SSDP)
                try:
                    data, (host, port) = sock.recvfrom(8192)
                except TimeoutError:
                    continue
                if name == "Creality" and port != 5353:
                    continue
                self.send(datagram(name, data, host))
