"""Read H.264 RTP on one interleaved TCP session.

An owner-specified, private RTSP camera never receives a password or a printer
credential. Bambu live view runs on its separate certificate-checked TLS socket.
Only elementary video bytes reach the decoder. No URLs or external tracks.
"""

import base64
import io
import re
import select
import socket
import struct
import time
import urllib.request as http
from contextlib import suppress
from urllib.parse import urlsplit

from .devices import camera_url
from .transport import MAX_PIXELS, AccessRequired, Unsupported, to_jpeg

START = b"\0\0\0\1"
LIMIT = 6_000_000


class Video:
    """H.264 single NAL, STAP-A and FU-A packets, RFC 6184."""

    def __init__(self, payload=None):
        self.payload = payload
        self.fragment = None
        self.sequence = None
        self.frame_id = None

    def packets(self, p):
        if len(p) < 13 or p[0] >> 6 != 2 or (self.payload is not None and (p[1] & 127) != self.payload):
            return
        seq = int.from_bytes(p[2:4], "big")
        frame = p[4:12]  # RTP timestamp and source identifier
        if self.sequence is not None and ((self.sequence + 1) & 65535 != seq or frame != self.frame_id):
            self.fragment = None
        self.sequence = seq
        self.frame_id = frame
        header = 12 + 4 * (p[0] & 15)
        if p[0] & 16:
            if len(p) < header + 4:
                return
            header += 4 + 4 * int.from_bytes(p[header + 2 : header + 4], "big")
        if p[0] & 32:
            if not 0 < p[-1] < len(p) - header:
                self.fragment = None
                return
            p = p[: -p[-1]]
        body = p[header:]
        if not body or body[0] & 128:
            self.fragment = None
            return
        kind = body[0] & 31
        if kind != 28:
            self.fragment = None
        if 1 <= kind <= 23:
            yield START + body
        elif kind == 24:
            at = 1
            while at + 2 <= len(body):
                size = int.from_bytes(body[at : at + 2], "big")
                at += 2
                if size == 0 or at + size > len(body) or not 1 <= body[at] & 31 <= 23:
                    return
                yield START + body[at : at + size]
                at += size
        elif kind == 28 and len(body) > 2:
            flags = body[1]
            nal = (body[0] & 224) | (flags & 31)
            if not 1 <= nal & 31 <= 23 or flags & 192 == 192:
                self.fragment = None
                return
            if flags & 128:
                self.fragment = bytearray(START + bytes([nal]))
            if self.fragment is None or self.fragment[4] != nal:
                self.fragment = None
                return
            self.fragment.extend(body[2:])
            if len(self.fragment) > LIMIT:
                self.fragment = None
                raise ValueError("Video fragment too large")
            if flags & 64:
                yield bytes(self.fragment)
                self.fragment = None


def h264(description):
    """Match the H.264 payload and parameter sets on the same video track."""
    for track in re.split(r"(?im)^m=", description)[1:17]:
        title, *_ = track.splitlines() or [""]
        fields = title.split()
        if len(fields) < 4 or fields[0].lower() != "video":
            continue
        payloads = [int(x) for x in fields[3:] if x.isdecimal() and len(x) <= 3 and int(x) <= 127]
        maps = re.findall(r"(?im)^a=rtpmap:(\d{1,3})[ \t]+h264(?:/90000(?:/1)?)?[ \t]*\r?$", track)
        chosen = next((int(x) for x in maps if int(x) in payloads), None)
        if chosen is None:
            continue
        control = re.search(r"(?im)^a=control:([^\r\n]+)", track)
        fmt = re.search(rf"(?im)^a=fmtp:{chosen}[ \t]+([^\r\n]+)", track)
        params = []
        if fmt:
            result = re.search(r"(?:^|;)\s*sprop-parameter-sets\s*=\s*([A-Za-z0-9+,=/]+)", fmt[1], re.I)
            if result:
                for raw in result[1].split(",")[:8]:
                    param = base64.b64decode(raw + "=" * (-len(raw) % 4), validate=True)
                    if param and param[0] & 31 in (7, 8):
                        params.append(param)
        return chosen, control[1].strip() if control else "track1", params
    raise Unsupported("Choose an H.264 camera stream over RTSP/TCP.")


def target(uri, origin):
    """SDP may name a track on this origin. Never move a login or follow a redirect."""
    if not uri.isascii() or any(ord(c) < 33 or ord(c) > 126 for c in uri) or "\\" in uri or len(uri) > 1500:
        raise ValueError("Invalid local track")
    p, base = urlsplit(uri), urlsplit(origin)
    default = 322 if base.scheme == "rtsps" else 554
    if (
        p.scheme != base.scheme
        or p.hostname != base.hostname
        or p.username is not None
        or p.fragment
        or p.port == 0
        or (p.port or default) != (base.port or default)
        or p.netloc.endswith(":")
    ):
        raise Unsupported("The camera advertised a different network address.")
    return uri


def track_url(origin, base, part):
    if not part or part == "*":
        return origin
    if part.startswith("//"):
        raise ValueError("Invalid local track")
    if part.lower().startswith(("rtsp://", "rtsps://")):
        return target(part, origin)
    if not re.fullmatch(r"[a-zA-Z0-9._~=/+-]{1,256}", part) or ".." in part.split("/"):
        raise ValueError("Invalid local track")
    location = urlsplit(target(base or origin, origin))
    path = part if part.startswith("/") else location.path.rstrip("/") + "/" + part
    return target(location._replace(path=path, query="").geturl(), origin)


class Session:
    def __init__(self, conn, reader, host, code="", *, uri=None):
        self.conn = conn
        self.reader = reader
        self.host = host
        self.direct = uri is not None
        self.uri = uri if self.direct else f"rtsps://{host}:322/streaming/live/1"
        self.seq = 0
        self.session = ""
        self.auth = http.HTTPDigestAuthHandler()
        self.challenge = None
        self.code = "" if self.direct else code
        self.headers = {}
        self.payload = None
        self.rtp, self.rtcp = 0, 1
        self.interval = 24

    def send(self, method, uri, extras=()):
        target(uri, self.uri)
        self.seq += 1
        lines = [f"{method} {uri} RTSP/1.0", f"CSeq: {self.seq}", "User-Agent: PrintCamStation", *extras]
        if self.session:
            lines.append("Session: " + self.session)
        if not self.direct and self.challenge:
            # Only compute the Digest header. Request is never opened by urllib.
            req = http.Request(uri, method=method)  # noqa: S310
            req.selector = uri
            self.auth.add_password(self.challenge["realm"], uri, "bblp", self.code)
            value = self.auth.get_authorization(req, self.challenge)
            if not value:
                raise AccessRequired("Camera authentication unavailable.")
            lines.append("Authorization: Digest " + value)
        if any("\r" in s or "\n" in s or len(s) > 4096 for s in lines):
            raise ValueError()
        self.conn.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))

    def read_response(self, prefix=b""):
        status = (prefix + self.reader.readline(4096)).split()
        if len(status) < 2 or status[0] != b"RTSP/1.0":
            raise ValueError("Invalid RTSP response")
        headers = {}
        for _ in range(64):
            raw = self.reader.readline(4096)
            if not raw.endswith(b"\n"):
                raise ValueError("Invalid RTSP header")
            line = raw.decode("ascii", "replace").strip()
            if not line:
                break
            key, _, value = line.partition(":")
            headers[key.strip().lower()] = value.strip()
        else:
            raise ValueError("Too many RTSP headers")
        size = int(headers.get("content-length", 0))
        if not 0 <= size <= 65536:
            raise ValueError("Invalid RTSP body length")
        data = self.reader.read(size)
        if len(data) != size:
            raise ConnectionError()
        self.headers = headers
        return status[1], data.decode("ascii", "replace")

    def request(self, method, uri, extras=(), retry=False):
        self.send(method, uri, extras)
        status, data = self.read_response()
        if status in (b"401", b"403"):
            if self.direct:
                raise AccessRequired(
                    "This RTSP feed requires its own login. Choose a feed that allows local viewing."
                )
            challenge = self.headers.get("www-authenticate", "")
            if retry or not challenge.lower().startswith("digest "):
                raise AccessRequired("Check the LAN live view permission.")
            self.challenge = http.parse_keqv_list(http.parse_http_list(challenge[7:]))
            if "realm" not in self.challenge or "nonce" not in self.challenge:
                raise ValueError()
            return self.request(method, uri, extras, True)
        if status == b"461":
            raise Unsupported("This feed does not support RTSP over TCP.")
        if status != b"200":
            raise Unsupported("LAN live view not available.")
        if "session" in self.headers:
            session = self.headers["session"]
            self.session = session.split(";")[0].strip()
            seconds = re.search(r"timeout\s*=\s*(\d{1,5})", session, re.I)
            if seconds:
                self.interval = max(3, min(24, int(seconds[1]) // 2))
        return data

    def play(self):
        description = self.request("DESCRIBE", self.uri, ["Accept: application/sdp"])
        self.payload, part, params = h264(description)
        base = self.headers.get("content-base", "") if self.direct else ""
        track = track_url(self.uri, base, part)
        self.request("SETUP", track, ["Transport: RTP/AVP/TCP;unicast;interleaved=0-1"])
        transport = self.headers.get("transport", "")
        if transport:
            channels = re.search(r"interleaved\s*=\s*(\d{1,3})-(\d{1,3})", transport, re.I)
            if not channels and "/tcp" not in transport.lower():
                raise Unsupported("This feed requires RTSP over TCP.")
            if channels:
                self.rtp, self.rtcp = map(int, channels.groups())
                if self.rtp == self.rtcp or max(self.rtp, self.rtcp) > 255:
                    raise ValueError()
        self.request("PLAY", self.uri)
        return params

    def receive(self):
        packet = self.reader.read(4)
        if packet == b"RTSP":
            status, _ = self.read_response(packet)
            if status not in (b"200", b"405", b"501"):
                raise ConnectionError()
            return None
        if len(packet) != 4 or packet[0] != 36:
            raise ConnectionError()
        size = struct.unpack_from(">H", packet, 2)[0]
        data = self.reader.read(size)
        if len(data) != size:
            raise ConnectionError()
        return data if packet[1] == self.rtp else None


class CameraSocket(io.RawIOBase):
    """Check cancellation during silent reads, including partial RTSP headers.

    The socket belongs to the reader thread. Socket shutdown from another
    thread does not reliably wake a waiting recv on all Windows versions.
    """

    def __init__(self, conn, stopped, timeout=12):
        super().__init__()
        self.conn = conn
        self.stopped = stopped
        self.timeout = timeout

    def readable(self):
        return True

    def readinto(self, buffer):
        deadline = time.monotonic() + self.timeout
        while not self.stopped():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Camera stopped sending frames")
            if select.select([self.conn], [], [], min(0.25, remaining))[0]:
                return self.conn.recv_into(buffer)
        return 0


def local_stream(worker):
    """Owner-entered camera only. An RTSP feed has no access to the printer key."""
    uri = camera_url(worker.d.camera)
    p = urlsplit(uri)
    if p.scheme != "rtsp":
        raise ValueError("Expected local RTSP camera")
    with socket.create_connection((p.hostname, p.port or 554), 5) as conn:
        conn.settimeout(12)
        stream(conn, worker, uri=uri)


def stream(conn, worker, *, uri=None):
    import av

    source = (
        conn.makefile("rb") if uri is None else io.BufferedReader(CameraSocket(conn, worker.done.is_set))
    )
    with source as reader:
        if uri is None:
            session = Session(conn, reader, worker.d.ip, worker.key)
        else:
            session = Session(conn, reader, urlsplit(uri).hostname, uri=uri)
        decoder = av.CodecContext.create("h264", "r")
        decoder.thread_count = 2
        decoder.options = {"max_pixels": str(MAX_PIXELS)}
        try:
            for param in session.play():
                decoder.parse(START + param)
            video = Video(session.payload)
            started = worker.now()
            last = started - 1
            last_report = started - 12
            last_check = started
            received = 0
            while not worker.done.is_set() and (session.direct or worker.bambu_ready.is_set()):
                packet = session.receive()
                now = worker.now()
                if now - last > 18 or received > LIMIT * 2:
                    raise Unsupported("No decodable camera image. Check the H.264 stream.")
                if session.direct and now - last_check >= session.interval:
                    session.send("OPTIONS", session.uri)
                    last_check = now
                if now - last_report >= 12:
                    # An empty RTCP Receiver Report keeps the live session active.
                    conn.sendall(bytes([36, session.rtcp]) + b"\x00\x08\x80\xc9\x00\x01PCS1")
                    last_report = now
                if not packet:
                    continue
                received += len(packet)
                for nal in video.packets(packet):
                    for encoded in decoder.parse(nal):
                        try:
                            frames = decoder.decode(encoded)
                        except av.error.InvalidDataError:
                            continue
                        for frame in frames:
                            if frame.width * frame.height > MAX_PIXELS:
                                raise ValueError("Camera image exceeds pixel limit.")
                            received = 0
                            if now - last >= 0.36:
                                worker.frame(
                                    to_jpeg(frame.to_image(), worker.d.rotate, worker.d.flip),
                                    converted=True,
                                )
                                last = now
        finally:
            if session.direct and session.session:
                with suppress(OSError, ValueError):
                    conn.settimeout(0.75)
                    session.send("TEARDOWN", session.uri)
