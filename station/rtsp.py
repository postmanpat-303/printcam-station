"""Minimal interleaved H.264 reader on the existing, verified camera TLS socket.

Uses the standard library's Digest client. No secondary connections or redirects.
The codec receives elementary video bytes rather than a URL with credentials.
"""

import base64
import re
import struct
import urllib.request as http
from urllib.parse import urlsplit

from .transport import MAX_PIXELS, AccessRequired, Unsupported, to_jpeg

START = b"\0\0\0\1"
LIMIT = 6_000_000


class Video:
    def __init__(self):
        self.fragment = None
        self.sequence = None

    def packets(self, p):
        if len(p) < 13 or p[0] >> 6 != 2:
            return
        seq = int.from_bytes(p[2:4], "big")
        if self.sequence is not None and (self.sequence + 1) & 65535 != seq:
            self.fragment = None
        self.sequence = seq
        header = 12 + 4 * (p[0] & 15)
        if p[0] & 16:
            if len(p) < header + 4:
                return
            header += 4 + 4 * int.from_bytes(p[header + 2 : header + 4], "big")
        if p[0] & 32 and p[-1]:
            p = p[: -p[-1]]
        body = p[header:]
        if not body:
            return
        kind = body[0] & 31
        if 1 <= kind <= 23:
            yield START + body
        elif kind == 24:
            at = 1
            while at + 2 <= len(body):
                size = int.from_bytes(body[at : at + 2], "big")
                at += 2
                if size == 0 or at + size > len(body):
                    return
                yield START + body[at : at + size]
                at += size
        elif kind == 28 and len(body) > 2:
            flags = body[1]
            if flags & 128:
                self.fragment = bytearray(START + bytes([(body[0] & 224) | (flags & 31)]))
            if self.fragment is None:
                return
            self.fragment.extend(body[2:])
            if len(self.fragment) > LIMIT:
                raise ValueError()
            if flags & 64:
                yield bytes(self.fragment)
                self.fragment = None


class Session:
    def __init__(self, conn, reader, host, code):
        self.conn = conn
        self.reader = reader
        self.host = host
        self.uri = f"rtsps://{host}:322/streaming/live/1"
        self.seq = 0
        self.session = ""
        self.auth = http.HTTPDigestAuthHandler()
        self.challenge = None
        self.code = code

    def request(self, method, uri, extras=(), retry=False):
        self.seq += 1
        lines = [f"{method} {uri} RTSP/1.0", f"CSeq: {self.seq}", "User-Agent: PrintCamStation", *extras]
        if self.session:
            lines.append("Session: " + self.session)
        if self.challenge:
            # Only compute the Digest header. Request is never opened by urllib.
            if urlsplit(uri).scheme not in {"rtsp", "rtsps"} or urlsplit(uri).hostname != self.host:
                raise ValueError()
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
        status = self.reader.readline(4096).split()
        if len(status) < 2 or status[0] != b"RTSP/1.0":
            raise ValueError()
        headers = {}
        for _ in range(64):
            line = self.reader.readline(4096).decode("ascii", "replace").strip()
            if not line:
                break
            key, _, value = line.partition(":")
            headers[key.strip().lower()] = value.strip()
        size = int(headers.get("content-length", 0))
        if not 0 <= size <= 65536:
            raise ValueError()
        data = self.reader.read(size).decode("ascii", "replace")
        if status[1] in (b"401", b"403"):
            challenge = headers.get("www-authenticate", "")
            if retry or not challenge.lower().startswith("digest "):
                raise AccessRequired("Check the LAN live view permission.")
            self.challenge = http.parse_keqv_list(http.parse_http_list(challenge[7:]))
            if "realm" not in self.challenge or "nonce" not in self.challenge:
                raise ValueError()
            return self.request(method, uri, extras, True)
        if status[1] != b"200":
            raise Unsupported("LAN live view not available.")
        if "session" in headers:
            self.session = headers["session"].split(";")[0]
        return data

    def play(self):
        description = self.request("DESCRIBE", self.uri, ["Accept: application/sdp"])
        track = re.search(r"(?ims)^m=video[^\n]*\n(.+?)(?=^m=|\Z)", description)
        if not track or "h264" not in track[1].casefold():
            raise Unsupported("This view needs an H.264 camera.")
        control = re.search(r"(?im)^a=control:([^\r\n]+)", track[1])
        part = control[1].strip() if control else "track1"
        if part.startswith(("rtsp://", "rtsps://")):
            address = urlsplit(part)
            if address.hostname != self.host or address.username is not None:
                raise ValueError()
            uri = part
        else:
            if not re.fullmatch(r"[a-zA-Z0-9._=/+-]{1,128}", part):
                raise ValueError()
            uri = self.uri + "/" + part
        self.request("SETUP", uri, ["Transport: RTP/AVP/TCP;unicast;interleaved=0-1"])
        self.request("PLAY", self.uri)
        result = re.search(r"sprop-parameter-sets=([A-Za-z0-9+,=/]+)", track[1])
        return [base64.b64decode(x, validate=True) for x in result[1].split(",")] if result else []


def stream(conn, worker):
    import av

    with conn.makefile("rb") as reader:
        session = Session(conn, reader, worker.d.ip, worker.key)
        decoder = av.CodecContext.create("h264", "r")
        decoder.thread_count = 2
        for param in session.play():
            decoder.parse(START + param)
        video = Video()
        last = last_report = 0
        while not worker.done.is_set() and worker.bambu_ready.is_set():
            packet = reader.read(4)
            if len(packet) != 4 or packet[0] != 36:
                raise ConnectionError()
            size = struct.unpack_from(">H", packet, 2)[0]
            p = reader.read(size)
            if packet[1] != 0 or len(p) != size:
                continue
            if worker.now() - last_report > 12:
                # An empty RTCP Receiver Report keeps the live session active.
                conn.sendall(b"$\x01\x00\x08\x80\xc9\x00\x01PCS1")
                last_report = worker.now()
            for nal in video.packets(p):
                for encoded in decoder.parse(nal):
                    for frame in decoder.decode(encoded):
                        if frame.width * frame.height > MAX_PIXELS:
                            raise ValueError()
                        if worker.now() - last >= 0.36:
                            worker.frame(
                                to_jpeg(frame.to_image(), worker.d.rotate, worker.d.flip), converted=True
                            )
                            last = worker.now()
