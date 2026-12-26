"""Listen for printer advertisements. Never enumerate addresses or pair devices."""

import ipaddress
import json
import socket
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor


def private(host):
    try:
        addr = ipaddress.IPv4Address(host)
        return any(
            addr in ipaddress.ip_network(net)
            for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
        )
    except ValueError:
        return False


def bambu(data):
    if b"bambu" not in data.lower():
        return
    m = re.search(rb"(?im)^devmodel\.bambu\.com\.?[ \t]*:[ \t]*([a-z0-9-]+)", data)
    if m:
        return {b"N1": "A1 mini", b"N7": "P2S"}.get(m[1].upper())


def anycubic(data):
    return b"ac:3dprinter" in data.lower() and (
        b"20030" in data or b"kobra x" in data.lower()
    )


def listen(port, parse, report):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.settimeout(0.5)
        if port:
            sock.bind(("", port))
        else:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            packet = b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 2\r\nST: ac:3dprinter:20030\r\n\r\n'
            sock.sendto(packet, ("239.255.255.250", 1900))
        end = time.monotonic() + (13 if port else 4)
        while time.monotonic() < end:
            try:
                data, (host, _) = sock.recvfrom(4096)
            except socket.timeout:
                continue
            kind = parse(data)
            if kind:
                report(kind, host)


def snapmakers(report):
    from zeroconf import Zeroconf, ServiceBrowser, IPVersion, ServiceStateChange

    with Zeroconf(ip_version=IPVersion.V4Only) as z:

        def found(zeroconf, service_type, name, state_change):
            if state_change == ServiceStateChange.Removed:
                return
            info = z.get_service_info(service_type, name, 1500)
            if info:
                for host in info.parsed_addresses():
                    report("Snapmaker", host)

        browser = ServiceBrowser(z, "_snapmaker._tcp.local.", handlers=[found])
        time.sleep(6)
        browser.cancel()


def scan():
    devices = set()
    lock = threading.Lock()

    def report(kind, ip):
        if private(ip):
            with lock:
                devices.add((kind, ip))

    warnings = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = {
            "Snapmaker": pool.submit(snapmakers, report),
            "Bambu": pool.submit(listen, 2021, bambu, report),
            "Anycubic": pool.submit(
                listen, 0, lambda d: "Kobra X" if anycubic(d) else None, report
            ),
        }
        for name, f in jobs.items():
            try:
                f.result()
            except Exception:
                warnings.append(name)
    return dict(
        devices=[dict(kind=k, ip=h) for k, h in sorted(devices)], warnings=warnings
    )


if __name__ == "__main__":
    print(json.dumps(scan()))
