"""Small bounded readers. No environment proxies, redirects, recording or cloud tokens."""

import io
import json
import re
import time
from contextlib import closing, contextmanager
from dataclasses import replace
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps

from .devices import camera_url, private
from .webcams import angles

MAX_JSON = 1_048_576
MAX_JPEG = 6_000_000
MAX_PIXELS = 12_000_000


class AccessRequired(Exception):
    """Stop reconnect attempts until the owner reviews the connection."""


class Unsupported(Exception):
    """An expected service is disabled, missing, or incompatible."""


def to_jpeg(image, rotate=0, flip=False):
    if not 0 < image.width * image.height <= MAX_PIXELS:
        raise ValueError("Invalid image dimensions.")
    image.thumbnail((1280, 800))
    if rotate:
        image = image.transpose(
            {
                90: Image.Transpose.ROTATE_270,
                180: Image.Transpose.ROTATE_180,
                270: Image.Transpose.ROTATE_90,
            }[rotate]
        )
    if flip:
        image = ImageOps.mirror(image)
    buf = io.BytesIO()
    image.convert("RGB").save(buf, "JPEG", quality=88)
    return buf.getvalue()


def decode(raw, d):
    if len(raw) > MAX_JPEG or raw[:2] != b"\xff\xd8":
        raise ValueError("Expected JPEG.")
    with Image.open(io.BytesIO(raw), formats=("JPEG",)) as img:
        return to_jpeg(img, d.rotate, d.flip)


def read_bounded(response, limit, seconds=8):
    size = int(response.headers.get("Content-Length", 0))
    if not 0 <= size <= limit:
        raise ValueError()
    output = bytearray()
    start = time.monotonic()
    # read1 returns pending bytes, so a trickling peer cannot defer the
    # elapsed-time check until a 16 KiB block has been completely filled.
    chunks = (
        live_chunks(response) if isinstance(response, requests.Response) else response.iter_content(16384)
    )
    for chunk in chunks:
        if len(output) + len(chunk) > limit or time.monotonic() - start > seconds:
            raise ValueError()
        output.extend(chunk)
    return bytes(output)


def live_chunks(response):
    """Return pending bytes without waiting for several small MJPEG frames."""
    from urllib3.exceptions import HTTPError

    read = getattr(getattr(response, "raw", None), "read1", None)
    if read is None:
        yield from response.iter_content(512)
        return
    try:
        while chunk := read(16384):
            yield chunk
    except HTTPError:
        raise ConnectionError("Interrupted local response") from None


JPEG_BOUNDARY = re.compile(rb"\xff([\xc0-\xcf\xd8-\xfe])")


def jpeg_chunks(chunks, stopped):
    """Split MJPEG from the JPEG markers, skipping EXIF thumbnails and comment payloads.

    Retain the cursor across reads. Scanning the full buffer every time is particularly
    expensive when the stream arrives a few bytes at a time.
    """
    buffer = bytearray()
    start = time.monotonic()
    cursor = 0
    for chunk in chunks:
        if stopped():
            return
        buffer.extend(chunk)
        if len(buffer) > MAX_JPEG or time.monotonic() - start > 15:
            raise ValueError("No complete frame.")
        while True:
            if not cursor:
                i = buffer.find(b"\xff\xd8")
                if i < 0:
                    # Preserve a possible split marker. Avoid repeatedly
                    # rescanning junk before the start of the next frame.
                    del buffer[:-1]
                    break
                if i:
                    del buffer[:i]
                cursor = 2
            match = JPEG_BOUNDARY.search(buffer, cursor)
            if not match:
                cursor = max(cursor, len(buffer) - 1)
                break
            pos = match.start()
            marker = buffer[pos + 1]
            if marker == 0xD9:
                frame = bytes(buffer[: pos + 2])
                del buffer[: pos + 2]
                cursor = 0
                start = time.monotonic()
                if stopped():
                    return
                yield frame
            elif marker == 0xD8:
                # A dropped tail need not make us discard the next usable frame.
                del buffer[:pos]
                cursor = 2
            elif pos + 4 > len(buffer):
                cursor = pos
                break
            else:
                size = int.from_bytes(buffer[pos + 2 : pos + 4], "big")
                if size < 2:
                    raise ValueError("Invalid JPEG segment.")
                cursor = pos + 2 + size


class Local:
    def __init__(self, device, key=""):
        self.d = device
        self.key = key
        self.http = requests.Session()
        self.orientations = {}
        self.thermal_due = 0.0
        self.temperatures = None
        self.http.trust_env = False
        self.digest = (
            requests.auth.HTTPDigestAuth(device.prusa_user, key)
            if device.adapter == "prusa" and device.prusa_user and key
            else None
        )
        self.base = f"http://{device.ip}" + (f":{device.port}" if device.port not in (0, 80) else "")
        self.origin = self.base
        self.base += device.prefix

    def close(self):
        self.http.close()

    @contextmanager
    def open(self, url, *, api=False, payload=None):
        target = urlsplit(url)
        if (
            not private(target.hostname)
            or target.scheme not in ("http", "https")
            or target.username is not None
            or target.fragment
        ):
            raise ValueError()
        if (api or payload is not None) and not url.startswith(self.base + "/"):
            raise ValueError()
        headers = {"Accept-Encoding": "identity"}
        if (
            self.key
            and api
            and not self.digest
            and self.d.adapter in {"moon", "qidi", "snap", "octo", "prusa"}
        ):
            headers["X-Api-Key"] = self.key
        if payload is not None and (self.d.adapter != "flash" or url != self.base + "/detail"):
            raise ValueError()
        self.http.cookies.clear()
        with self.http.request(
            "POST" if payload is not None else "GET",
            url,
            headers=headers,
            auth=self.digest if api else None,
            json=payload,
            timeout=(3, 5),
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code in (401, 403):
                if api and self.d.adapter == "prusa":
                    raise AccessRequired("Check the PrusaLink login type and credentials.")
                raise AccessRequired("Check the access key or local permissions.")
            if response.status_code in (404, 405, 410) or 300 <= response.status_code < 400:
                raise Unsupported("Service unavailable at this address.")
            if response.status_code not in (200, 204):
                raise ConnectionError()
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise Unsupported("Unsupported response encoding.")
            yield response

    def json(self, path, payload=None):
        if not path.startswith("/") or path.startswith("//"):
            raise ValueError()
        with self.open(self.base + path, api=True, payload=payload) as r:
            if r.status_code == 204:
                return {}
            result = json.loads(read_bounded(r, MAX_JSON))
            if not isinstance(result, dict):
                raise ValueError()
            if (result.get("error") or {}).get("code") in (401, 403):
                raise AccessRequired("Check your API key.")
            return result

    def picture(self, url, emit, stopped, api=False):
        camera_url(url)
        with self.open(url, api=api) as r:
            mime = r.headers.get("Content-Type", "").lower()
            stream_path = (
                urlsplit(url).path.lower().endswith(("/stream", "/video", "/mjpeg", ".mjpg", ".mjpeg"))
            )
            if "multipart/" in mime or (
                ("action=stream" in url or stream_path) and "Content-Length" not in r.headers
            ):
                last = -1
                damaged = 0
                for frame in jpeg_chunks(live_chunks(r), stopped):
                    if time.monotonic() - last > 0.28:
                        try:
                            emit(frame)
                        except (OSError, ValueError):
                            damaged += 1
                            if damaged >= 3:
                                raise Unsupported("Camera returned damaged frames.") from None
                            continue
                        damaged = 0
                        last = time.monotonic()
                return
            raw = read_bounded(r, MAX_JPEG)
            if not stopped():
                emit(raw)

    def orientation(self, url):
        if self.d.rotate or self.d.flip or not self.d.auto_orient:
            return self.d
        degrees, flip = self.orientations.get(url, (0, False))
        return replace(self.d, rotate=degrees, flip=flip) if degrees or flip else self.d

    def cameras(self):
        """Return named camera groups. A denied optional listing never blocks a known local feed."""
        self.orientations.clear()
        if self.d.adapter == "octo":
            # Never collect the broad OctoPrint settings document on discovery alone.
            if self.d.automatic or not self.d.confirmed:
                return ()
            path = "/api/settings"
        else:
            path = "/server/webcams/list"
        try:
            groups = angles(self.json(path), self.d, self.origin)
        except (
            Unsupported,
            AccessRequired,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OSError,
            RecursionError,
        ):
            return ()
        for entry in groups:
            for url in entry.urls:
                self.orientations[url] = entry.rotate, entry.flip
        return groups

    def listed_cameras(self):
        return [url for entry in self.cameras() for url in entry.urls]


@contextmanager
def websocket(host, port, path="/", timeout=5, *, slicer=False):
    import websocket as ws

    if not private(host):
        raise ValueError()
    with closing(
        ws.create_connection(
            f"ws://{host}:{port}{path}",
            timeout=timeout,
            # Some Creality releases accept the slicer protocol without
            # echoing the optional protocol name in the handshake.
            header=["Sec-WebSocket-Protocol: wsslicer"] if slicer else [],
            http_no_proxy=[host],
            redirect_limit=0,
            enable_multithread=True,
        )
    ) as conn:
        yield conn


def start_snap(d):
    try:
        with websocket(d.ip, d.port, "/websocket", 2) as ws:
            ws.send(
                json.dumps(
                    {
                        "id": 1,
                        "jsonrpc": "2.0",
                        "method": "camera.start_monitor",
                        "params": {"domain": "lan", "interval": 0},
                    }
                )
            )
            ws.recv()
    except Exception:
        # Some firmware already serves snapshots and omits the optional wake service.
        return
