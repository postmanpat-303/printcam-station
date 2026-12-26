"""A short, user-initiated test using the same adapters as the wall. It never writes settings."""

import time
from dataclasses import replace
from urllib.parse import urlsplit

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QComboBox, QWidget

from .devices import expected_reports, expected_video
from .monitor import Monitor
from .quick import alternate, can_recognize
from .state import State
from .transport import Unsupported
from .widgets import Dialog, badge, button, glyph, label, panel, row


def results(state, now, finished):
    """Treat the video endpoint and printer as independent, including for external cameras."""
    d = state.d
    picture = state.picture and state.health(now) == "Current"
    job = state.recent_job(now)
    waiting = ("wait", "Checking…") if not finished else ("bad", "No response")
    reports = expected_reports(d)
    video = expected_video(d)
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
        hint = state.camera_error.rstrip(".") + ". Check the camera URL and local access settings."
    elif finished or state.status_error:
        if d.adapter in {"moon", "qidi", "snap"}:
            hint = "Check the Moonraker address and port. Use the print server address if it runs on a separate device."
        elif d.adapter == "marlin":
            hint = "Check that your report bridge is sending plain text. You can also connect through OctoPrint."
        elif d.adapter == "rrf":
            hint = "Check that this is a standalone RepRapFirmware 3 controller with a public local object model. You can use Camera only if status is unavailable."
        elif picture:
            hint = "The camera works. Check the printer address, service and permissions for status."
        else:
            hint = (
                "Check the address and port. The printer and this computer need access to the same network."
            )
    else:
        hint = "Testing this connection without saving it. You can go back at any time."
    return lines, hint, complete


class PreviewMonitor(Monitor):
    """Only a manual quick preview can look for a compatible alternative."""

    def __init__(self, d, key, recognize):
        super().__init__(d, key)
        self.recognize = recognize and can_recognize(d, key)

    def status(self):
        try:
            super().status()
        except (Unsupported, ValueError, KeyError, TypeError, AttributeError):
            if self.recognize and "status" not in self.active and not self.done.is_set():
                self.recognize = False
                match = alternate(self.d)
                if match is not None:
                    self.post(alternative=match)
                    self.done.wait(2)
                    return
            raise


class Check(Dialog):
    def __init__(self, parent, device, key, *, detect=False):
        super().__init__(parent, "Connection check", 525, 618)
        self.device = device
        self.recognize = detect and can_recognize(device, key)
        self.switched = False
        self.key = key
        self.worker = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.heading = label(device.name, 16, True, wrap=True)
        self.content.addWidget(self.heading)
        self.service_note = label("", 13, True, "accent", True)
        self.content.addWidget(self.service_note)
        self.service_note.hide()
        self.photo = label("Waiting for camera", 14, False, "muted")
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setFixedHeight(181)
        self.photo.setStyleSheet("background:#080e14;color:#abc0d0;border-radius:10px;")
        self.content.addWidget(self.photo)
        self.angles = QWidget()
        line = row(self.angles, 12)
        line.addWidget(label("Camera", 13, True))
        self.source = QComboBox()
        self.source.setAccessibleName("Camera angle")
        self.source.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.source.activated.connect(self.select_angle)
        line.addWidget(self.source, 1)
        self.content.addWidget(self.angles)
        self.angles.hide()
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
        self.repeat = button("Test again", self.begin, "quiet", "retry")
        self.actions.addWidget(self.repeat)
        self.actions.addStretch()
        self.use = button("Connect", self.accept, "primary", "check")
        self.actions.addWidget(self.use)
        self.begin()

    def begin(self):
        if self.worker:
            self.worker.stop()
        self.repeat.hide()
        self.photo.clear()
        self.state = State(self.device)
        if self.source.count():
            index = self.source.findData(self.device.camera_slot)
            self.source.setCurrentIndex(max(0, index))
            self.source.setItemText(0, "Automatic")
        elif self.device.camera_slot:
            self.populate()
        self.worker = PreviewMonitor(self.device, self.key, self.recognize)
        self.began = time.monotonic()
        self.worker.start()
        self.timer.start(140)
        self.refresh()

    def select_angle(self, index):
        slot = self.source.itemData(index)
        if slot is not None and slot != self.device.camera_slot:
            self.device = replace(self.device, camera_slot=slot)
            self.begin()

    def populate(self):
        selected = self.device.camera_slot
        self.source.clear()
        self.source.addItem("Automatic", "")
        for slot, name in self.state.angles:
            self.source.addItem(name, slot)
        index = self.source.findData(selected)
        if index < 0:
            self.source.addItem("Previous angle unavailable", selected)
            index = self.source.count() - 1
        self.source.setCurrentIndex(index)
        self.angles.setVisible(bool(selected or self.state.angles))

    def refresh(self):
        now = time.monotonic()
        events = self.worker.drain()
        if self.recognize and "alternative" in events:
            self.recognize = False
            self.switched = True
            self.device = events["alternative"]
            self.heading.setText(self.device.name)
            self.service_note.setText(
                self.device.link.label + " answered on this address. Check the preview before connecting."
            )
            self.service_note.show()
            self.angles.hide()
            self.source.clear()
            self.begin()
            return
        if events.get("pin"):
            self.device = replace(self.device, pin=events["pin"])
        self.state.update(events)
        if "angles" in events:
            self.populate()
        if (
            ("active_slot" in events or "angles" in events)
            and not self.device.camera_slot
            and self.source.count()
        ):
            name = dict(self.state.angles).get(self.state.active_slot)
            text = "Automatic" + (" · " + name if name else "")
            if self.source.itemText(0) != text:
                self.source.setItemText(0, text)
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
            bool(complete or self.state.health(now) == "Current" or self.state.recent_job(now))
            and not self.state.locked
        )
        if expired:
            self.timer.stop()
            self.worker.stop()
            self.repeat.show()
            if self.state.picture:
                self.hint.setText("Check complete. The last image is shown. " + hint)

    def done(self, result):
        self.timer.stop()
        self.worker.stop()
        self.key = ""
        super().done(result)
