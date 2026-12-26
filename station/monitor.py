"""Independent cancellable readers. The UI only ever receives the newest state and frame."""

import json
import threading
import time
from contextlib import closing, suppress
from dataclasses import dataclass

from . import klipper
from . import telemetry as tm
from .devices import ROUTED, expected_video, private
from .transport import MAX_JSON, AccessRequired, Local, Unsupported, decode, start_snap, websocket
from .webcams import candidates


@dataclass(frozen=True)
class Picture:
    jpeg: bytes
    received: float
    changed: float
    cadence: float

    def health(self, now):
        threshold = max(8, min(35, self.cadence * 4))
        if now - self.received > threshold:
            return "Stale"
        if now - self.changed > max(25, threshold * 2):
            return "Unchanged"
        return "Current"


def polling(api):
    d = api.d
    if d.adapter in {"moon", "qidi", "snap"}:
        return klipper.report(api)
    if d.adapter == "rrf":
        from .duet import report as duet_report

        return duet_report(api)
    if d.adapter == "octo":
        report = api.json("/api/job")
        # OctoPrint splits these resources. A denied or missing optional
        # temperature request must never block the next job update.
        n = time.monotonic()
        if n >= getattr(api, "thermal_due", 0):
            try:
                details = api.json("/api/printer?exclude=sd,state")
                api.temperatures = details.get("temperature")
                api.thermal_due = n + 5
            except (Unsupported, AccessRequired):
                api.temperatures = None
                api.thermal_due = n + 300
            except (OSError, ValueError, TypeError, AttributeError):
                api.temperatures = None
                api.thermal_due = n + 15
        return tm.octo(report, getattr(api, "temperatures", None))
    if d.adapter == "prusa":
        data = api.json("/api/v1/status")
        detail = None
        if data.get("job"):
            with suppress(Unsupported, AccessRequired, ValueError, OSError):
                detail = api.json("/api/v1/job")
        return tm.prusa(data, detail)
    if d.adapter == "flash":
        data = api.json("/detail", {"serialNumber": d.serial, "checkCode": api.key})
        if str(data.get("code")) != "0":
            raise AccessRequired("Check the serial number and check code.")
        return tm.flash(data)
    if d.adapter == "ulti":
        try:
            data = api.json("/api/v1/print_job")
        except Unsupported:
            data = {}
        if not data:
            return tm.job(api.json("/api/v1/printer")["status"])
        return tm.ulti(data)
    raise Unsupported("Choose a supported connection.")


class Monitor:
    def __init__(self, d, key="", clock=time.monotonic):
        self.d = d
        self.key = key
        self.now = clock
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.events = {}
        self.last_frame = None
        self.previous = None
        self.frame_options = None
        self.current_slot = ""
        self.last_transform = None
        self.bambu_ready = threading.Event()
        self.fingerprint = d.pin
        self.context = None
        self.stream = None
        self.url_version = 0
        self.active = {}

    def stop(self):
        self.done.set()

    def post(self, **changes):
        with self.lock:
            if not self.done.is_set():
                self.events.update(changes)

    def drain(self):
        with self.lock:
            events = self.events
            self.events = {}
            return events

    def start(self):
        d = self.d
        if not d.ready(self.key):
            self.post(locked="Connect to start monitoring.")
            return
        if d.adapter == "mirror":
            return
        if d.adapter != "camera":
            if not private(d.ip):
                self.post(locked="Check the LAN address.")
                return
            if d.adapter == "flash" and not (self.key and d.serial):
                self.post(status_error="Add a serial and check code for status.")
            else:
                self.spawn("status", self.status)
        if expected_video(d):
            self.spawn("camera", self.video)
        elif d.video:
            self.post(camera_error="Add a camera URL for video.")
        else:
            self.post(camera_error="Video off")

    def spawn(self, channel, fn):
        threading.Thread(
            target=self.supervise, args=(channel, fn), name="Station " + channel, daemon=True
        ).start()

    def supervise(self, channel, fn):
        delay = 2
        failures = 0
        while not self.done.is_set():
            t = self.now()
            self.post(**{channel + "_retry": 0})
            try:
                fn()
                if self.done.is_set():
                    return
            except AccessRequired as ex:
                self.post(**{channel + "_error": str(ex)})
                if channel == "status":
                    self.post(locked=str(ex))
                return
            except Unsupported as ex:
                self.post(**{channel + "_error": str(ex)})
            except Exception:
                self.post(
                    **{
                        channel + "_error": "Camera unavailable"
                        if channel == "camera"
                        else "Printer unavailable"
                    }
                )
            else:
                self.post(
                    **{channel + "_error": "Waiting for video" if channel == "camera" else "Reconnecting"}
                )
            last_ok = self.active.get(channel)
            if self.now() - t > 20 or (last_ok is not None and last_ok >= t):
                delay = 2
                failures = 0
            elif last_ok is not None and self.now() - last_ok < 90:
                # Recover quickly after a brief outage, back off for long-offline devices.
                delay = min(delay, 4)
            failures += 1
            self.post(**{channel + "_retry": self.now() + delay, channel + "_failures": failures})
            if self.done.wait(delay):
                return
            delay = min(45, delay * 2)

    def job(self, value):
        self.active["status"] = self.now()
        self.post(
            job=value, updated=self.now(), status_error="", locked="", status_retry=0, status_failures=0
        )

    def frame(self, raw, converted=False):
        now = self.now()
        previous = self.last_frame
        current = self.frame_options or self.d
        transform = (current.rotate, current.flip, converted)
        same = previous is not None and self.previous == raw and self.last_transform == transform
        jpeg = previous.jpeg if same else raw if converted else decode(raw, current)
        self.last_transform = transform
        interval = 1
        if previous is not None:
            interval = 0.8 * previous.cadence + 0.2 * min(8, max(0.1, now - previous.received))
        self.previous = raw
        self.last_frame = Picture(jpeg, now, previous.changed if same else now, interval)
        self.active["camera"] = now
        self.post(
            picture=self.last_frame,
            camera_error="",
            camera_retry=0,
            camera_failures=0,
            active_slot=self.current_slot,
        )

    def status(self):
        a = self.d.adapter
        if a == "marlin":
            from .marlin import listen

            listen(self)
            return
        if a.startswith("bambu"):
            from .bambu import start

            try:
                start(self)
            finally:
                self.bambu_ready.clear()
            return
        if a == "kobra":
            import asyncio

            from .kobra import start

            try:
                asyncio.run(start(self))
            finally:
                self.set_stream(None)
            return
        if a in {"creality", "creality2", "sdcp"}:
            self.socket_status()
            return
        with closing(Local(self.d, self.key)) as api:
            while not self.done.is_set():
                self.job(polling(api))
                if self.done.wait(3.0):
                    break

    def socket_status(self):
        d = self.d
        sdcp = d.adapter == "sdcp"
        combined = {}
        with websocket(d.ip, d.port, "/websocket" if sdcp else "/", timeout=15) as ws:
            while not self.done.is_set():
                raw = ws.recv()
                if not raw or len(raw) > MAX_JSON:
                    raise ValueError()
                report = json.loads(raw)
                if sdcp:
                    if isinstance(report.get("Status"), dict) and "PrintInfo" in report["Status"]:
                        self.job(tm.sdcp(report))
                    continue
                if "result" in report and isinstance(report["result"], dict):
                    report = report["result"]
                if not any(
                    k in report
                    for k in (
                        "state",
                        "deviceState",
                        "printProgress",
                        "printLeftTime",
                        "layer",
                        "printFileName",
                    )
                ):
                    continue
                if "printFileName" in report and report["printFileName"] != combined.get("printFileName"):
                    combined = {k: v for k, v in combined.items() if k in ("state", "deviceState")}
                combined.update(report)
                if "state" in combined or "deviceState" in combined:
                    self.job(tm.creality(combined))

    def set_stream(self, url):
        if self.stream != url:
            self.stream = url
            self.url_version += 1

    def wait_ready(self):
        while not self.done.is_set():
            if self.bambu_ready.wait(0.5):
                return True
        return False

    def video(self):
        d = self.d
        if d.camera.lower().startswith("rtsp://"):
            from .rtsp import local_stream

            local_stream(self)
            return
        if d.adapter.startswith("bambu") and not d.camera:
            if self.wait_ready():
                from .bambu import camera

                camera(self)
            return
        if d.adapter == "kobra" and not d.camera:
            from .kobra import video

            while not self.done.is_set():
                if self.stream:
                    video(self)
                    return
                if self.done.wait(1):
                    break
            return
        with closing(Local(d, self.key)) as api:
            snap = d.adapter == "snap" and not d.camera
            sources = api.cameras() if d.adapter in ROUTED and not d.camera else ()
            options = candidates(d, api.base, sources)
            self.post(angles=tuple((s.slot, s.name) for s in sources))
            if not options:
                raise Unsupported("Selected angle unavailable. Choose Automatic or another camera.")
            wake = 0
            index = 0
            while not self.done.is_set():
                if snap and self.now() >= wake:
                    wake = self.now() + 9
                    start_snap(d)
                try:
                    before = self.last_frame
                    # The key is only available to the fixed, known Snapmaker endpoint.
                    url, self.current_slot = options[index]
                    self.frame_options = api.orientation(url)
                    api.picture(url, self.frame, self.done.is_set, api=snap)
                    if self.last_frame is before and not self.done.is_set():
                        raise Unsupported("No camera frames received.")
                except AccessRequired:
                    # The automatic angle choices never carry credentials. A protected
                    # feed should not hide another public view provided by the server.
                    if d.adapter not in ROUTED or d.camera or index + 1 == len(options):
                        raise AccessRequired(
                            "Camera access denied. Check local video permissions."
                        ) from None
                    index += 1
                    continue
                except Exception:
                    index += 1
                    if index >= len(options):
                        raise
                    continue
                if self.done.wait(1):
                    break
