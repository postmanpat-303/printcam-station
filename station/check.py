"""A short, user-initiated test using the same adapters as the wall. It never writes settings."""

import time
from dataclasses import replace
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap

from .cards import State
from .monitor import Monitor
from .widgets import Dialog, badge, button, glyph, label, panel, row


def results(state, now, finished):
    """Treat the video endpoint and printer as independent, including for external cameras."""
    d = state.d
    picture = state.picture and state.health(now) == "Current"
    job = state.recent_job(now)
    waiting = ("wait", "Checking…") if not finished else ("bad", "No response")
    reports = d.adapter != "camera" and not (d.adapter == "flash" and not d.serial)
    video = d.video and (d.adapter not in {"prusa", "marlin", "bambu-status"} or d.camera)
    same_camera = not d.camera or urlsplit(d.camera).hostname == d.ip
    if d.adapter == "camera":
        service = ("muted", "Camera only")
    elif job or (picture and same_camera):
        service = ("good", "Responding")
    elif state.locked:
        service = ("warn", "Check access")
    else:
        service = waiting
    if not reports:
        data = ("muted", "Not configured")
    elif job:
        data = ("good", job.state + (f" · {job.pct:g}%" if job.pct is not None else ""))
    elif state.locked:
        data = ("warn", "Check permissions")
    else:
        data = waiting
    if not video:
        image = ("muted", "Video off" if not d.video else "Add camera URL")
    elif picture:
        image = ("good", "Image received")
    elif state.picture:
        image = ("warn", "Stale image")
    else:
        image = waiting
    lines = [service, image, data]
    complete = bool((job or not reports) and (picture or not video) and (job or picture))
    if state.locked:
        hint = state.locked
    elif complete:
        hint = (
            "Ready to add. Watch the preview to check the angle."
            if picture
            else "Print status is available. You can add a separate camera in settings."
        )
    elif state.camera_error and (job or not reports) and video:
        hint = state.camera_error + ". Check the camera URL or choose a separate JPEG or MJPEG feed."
    elif finished or state.status_error:
        if d.adapter in {"moon", "qidi", "snap"}:
            hint = "Check the Moonraker address and port. Use the print server address if it runs on a separate device."
        elif d.adapter == "marlin":
            hint = "Check that your report bridge is sending plain text. You can also connect through OctoPrint."
        elif picture:
            hint = "The camera works. Check the printer address, service and permissions for status."
        else:
            hint = (
                "Check the address and port. The printer and this computer need access to the same network."
            )
    else:
        hint = "Testing this connection without saving it. You can go back at any time."
    return lines, hint, complete


class Check(Dialog):
    def __init__(self, parent, device, key):
        super().__init__(parent, "Connection check", 502, 586)
        self.device = device
        self.state = State(device)
        self.worker = Monitor(device, key)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.content.addWidget(label(device.name, 16, True, wrap=True))
        self.photo = label("Waiting for camera", 14, False, "muted")
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setFixedHeight(181)
        self.photo.setStyleSheet("background:#080e14;color:#abc0d0;border-radius:10px;")
        self.content.addWidget(self.photo)
        self.listing = []
        for title, icon in [("Printer service", "lan"), ("Camera", "cam"), ("Print status", "layers")]:
            box = panel()
            line = row(box, 8, (12, 10, 12, 10))
            line.addWidget(badge(glyph(icon, self.t.muted, 18)))
            line.addWidget(label(title, 14, True), 1)
            outcome = label("", 13, True)
            line.addWidget(outcome)
            self.listing.append(outcome)
            self.content.addWidget(box)
        self.hint = label("", 13, False, "muted", True)
        self.content.addWidget(self.hint)
        self.actions.addWidget(button("Back", self.reject, "", "left"))
        self.actions.addStretch()
        self.use = button("Connect", self.accept, "primary", "check")
        self.actions.addWidget(self.use)
        self.began = time.monotonic()
        self.worker.start()
        self.timer.start(140)
        self.refresh()

    def refresh(self):
        now = time.monotonic()
        events = self.worker.drain()
        if events.get("pin"):
            self.device = replace(self.device, pin=events["pin"])
        self.state.update(events)
        if events.get("picture"):
            pix = QPixmap()
            if pix.loadFromData(self.state.picture.jpeg, "JPG"):
                self.photo.setPixmap(pix.scaled(400, 181, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        expired = now - self.began >= 15
        values, hint, complete = results(self.state, now, expired)
        for out, (color, text) in zip(self.listing, values, strict=True):
            out.setText(text)
            out.setStyleSheet("color:" + getattr(self.t, color, self.t.muted))
        if not self.state.picture:
            self.photo.setText(values[1][1] if values[1][0] != "wait" else "Waiting for camera")
        self.hint.setText(hint)
        self.use.setEnabled(
            bool(complete or self.state.picture or self.state.recent_job(now)) and not self.state.locked
        )
        if expired:
            self.timer.stop()
            self.worker.stop()
            if self.state.picture:
                self.hint.setText("Check complete. The last image is shown. " + hint)

    def done(self, result):
        self.timer.stop()
        self.worker.stop()
        super().done(result)
