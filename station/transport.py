"""Small bounded readers. No environment proxies, redirects, recording or cloud tokens."""

import io
import json
import time
from contextlib import closing, contextmanager
from dataclasses import replace
from urllib.parse import urlsplit

import requests
from PIL import Image, ImageOps

from .devices import camera_url, private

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
    if size > limit:
        raise ValueError()
    output = bytearray()
    start = time.monotonic()
    for chunk in response.iter_content(16384):
        if len(output) + len(chunk) > limit or time.monotonic() - start > seconds:
            raise ValueError()
        output.extend(chunk)
    return bytes(output)


def live_chunks(response):
    """Return pending bytes without waiting for several small MJPEG frames."""
    read = getattr(response.raw, "read1", None)
    if read is None:
        yield from response.iter_content(512)
        return
    while chunk := read(16384):
        yield chunk


def jpeg_chunks(chunks, stopped):
    """Find complete JPEGs even with split boundaries or an absent Content-Length."""
    buffer = bytearray()
    start = time.monotonic()
    offset = 2
    for chunk in chunks:
        if stopped():
            return
        buffer.extend(chunk)
        if len(buffer) > MAX_JPEG or time.monotonic() - start > 15:
            raise ValueError("No complete frame.")
        while True:
            i = buffer.find(b"\xff\xd8")
            if i < 0:
                break
            j = buffer.find(b"\xff\xd9", max(i + 2, offset))
            if j < 0:
                if i:
                    del buffer[:i]
                offset = max(2, len(buffer) - 1)
                break
            yield bytes(buffer[i : j + 2])
            start = time.monotonic()
            del buffer[: j + 2]
            offset = 2


class Local:
    def __init__(self, device, key=""):
        self.d = device
        self.key = key
        self.http = requests.Session()
        self.orientations = {}
        self.http.trust_env = False
        self.base = f"http://{device.ip}" + (f":{device.port}" if device.port not in (0, 80) else "")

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
        if self.key and api and self.d.adapter in {"moon", "qidi", "snap", "octo", "prusa"}:
            headers["X-Api-Key"] = self.key
        if payload is not None and (self.d.adapter != "flash" or url != self.base + "/detail"):
            raise ValueError()
        self.http.cookies.clear()
        with self.http.request(
            "POST" if payload is not None else "GET",
            url,
            headers=headers,
            json=payload,
            timeout=(3, 5),
            allow_redirects=False,
            stream=True,
        ) as response:
            if response.status_code in (401, 403):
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
            if "multipart/" in mime or ("action=stream" in url and "image/jpeg" not in mime):
                last = 0
                for frame in jpeg_chunks(live_chunks(r), stopped):
                    if time.monotonic() - last > 0.28:
                        emit(frame)
                        last = time.monotonic()
                return
            emit(read_bounded(r, MAX_JPEG))

    def orientation(self, url):
        if self.d.rotate or self.d.flip or not self.d.auto_orient:
            return self.d
        degrees, flip = self.orientations.get(url, (0, False))
        return replace(self.d, rotate=degrees, flip=flip) if degrees or flip else self.d

    def listed_cameras(self):
        found = []
        try:
            cameras = self.json("/server/webcams/list")["result"]["webcams"]
            for row in cameras[:12]:
                if not isinstance(row, dict) or not row.get("enabled", True):
                    continue
                for prop in ("snapshot_url", "stream_url"):
                    value = row.get(prop)
                    if not value or not isinstance(value, str):
                        continue
                    if value.startswith("/") and not value.startswith("//"):
                        # Moonraker often advertises paths relative to its web frontend.
                        value = (
                            f"http://{self.d.ip}" if self.d.port in range(7125, 7129) else self.base
                        ) + value
                    try:
                        safe = camera_url(value, self.d.ip, automatic=True)
                        if safe not in found:
                            found.append(safe)
                            degrees = row.get("rotation", 0)
                            if type(degrees) is not int or degrees not in {0, 90, 180, 270}:
                                degrees = 0
                            horizontal = row.get("flip_horizontal") is True
                            vertical = row.get("flip_vertical") is True
                            self.orientations[safe] = (
                                (degrees + 180 * vertical) % 360,
                                horizontal != vertical,
                            )
                    except ValueError:
                        continue
        except (Unsupported, ValueError, TypeError, KeyError, AttributeError):
            pass
        return found


@contextmanager
def websocket(host, port, path="/", timeout=5):
    import websocket as ws

    if not private(host):
        raise ValueError()
    with closing(
        ws.create_connection(
            f"ws://{host}:{port}{path}",
            timeout=timeout,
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
