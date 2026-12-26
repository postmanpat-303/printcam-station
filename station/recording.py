"""Capture controls for direct image feeds. Never capture the desktop or a mirrored window."""

import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QMenu

from .capture import Plan, Recorder, Result, can_layer, fresh, snapshot
from .devices import expected_reports
from .diagnostics import duration
from .widgets import CutLabel, Dialog, button, col, label, panel, row


class Recordings:
    def __init__(self, owner):
        self.owner = owner
        self.live = {}
        self.targets = {}
        self.last = {}
        self.folder = None
        self.closing = False

    def choose(self, parent, title):
        path = self.folder or QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
        selected = QFileDialog.getExistingDirectory(parent, title, str(path))
        if selected:
            self.folder = Path(selected)
            return self.folder
        return None

    def event(self, uid, kind):
        if uid in self.owner.states:
            self.owner.activity.record(uid, kind, time.monotonic(), datetime.now())

    def number(self, uid):
        return next(i for i, d in enumerate(self.owner.wall.devices, 1) if d.uid == uid)

    def start(self, uid, folder, plan):
        w = self.owner
        if w.demo or w.offline or uid not in w.states or uid in self.live or self.closing:
            return False
        rec = Recorder(folder, self.number(uid), plan)
        rec.start(w.states[uid], time.monotonic())
        self.live[uid] = rec
        self.targets[uid] = w.states[uid].d
        self.last.pop(uid, None)
        self.event(uid, "recording")
        self.indicator()
        return True

    def photo(self, uid, parent=None):
        w = self.owner
        if w.demo or w.offline or uid not in w.states or self.closing:
            return
        state = w.states[uid]
        if not fresh(state, time.monotonic()):
            w.message("Wait for a live image to save a photo.")
            return
        jpeg = state.picture.jpeg
        number = self.number(uid)
        folder = self.choose(parent or w, "Choose a folder for this photo")
        if not folder:
            return
        try:
            path = snapshot(jpeg, folder, number)
        except (ValueError, OSError):
            result = Result(None, 0, "Could not save this photo. Check the folder and free space.", True)
        else:
            result = Result(path, 1, "Photo saved")
        self.last[uid] = result
        self.event(uid, "photo" if not result.error else "capture_error")
        w.message(self.summary(result))

    @staticmethod
    def summary(result):
        if not result.path or result.error:
            return result.message
        return result.message + "   ·   " + result.path.name

    def stop(self, uid, reason):
        if uid in self.live:
            self.live[uid].finish(reason)

    def tick(self, now):
        failed = False
        for uid, rec in tuple(self.live.items()):
            state = self.owner.states.get(uid)
            if not state:
                rec.finish("Printer removed")
            elif not rec.done.is_set():
                rec.sample(state, now)
            if rec.done.is_set():
                del self.live[uid]
                target = self.targets.pop(uid, None)
                result = rec.result
                if not result:
                    result = Result(None, 0, "The video writer exited early.", True)
                if state and target and state.d.same_secret_target(target):
                    self.last[uid] = result
                    self.event(uid, "capture_error" if result.error else "recorded")
                if result.error:
                    failed = True
                self.owner.message(self.summary(result), 14)
                self.indicator()
        return failed

    def indicator(self):
        w = self.owner
        count = len(self.live)
        w.rec_button.setText(f"REC  {count}")
        w.rec_button.setAccessibleName(f"Manage {count} active time-lapse recordings")
        w.rec_button.setVisible(bool(count))
        for tile in w.tiles:
            tile.view.update()
        w.layout_wall()

    def manage(self):
        if not self.live:
            return
        w = self.owner
        if w.demo and not w.offline:
            w.toggle_demo()
        ids = [uid for uid in self.live if uid in w.states]
        if not ids:
            return
        if len(ids) == 1:
            w.capture(ids[0])
            return
        menu = QMenu(w)
        for uid in ids:
            name = w.states[uid].d.name.replace("&", "&&")
            menu.addAction(f"{self.number(uid):02}   {name}", lambda checked=False, key=uid: w.capture(key))
        menu.exec(w.rec_button.mapToGlobal(QPoint(0, w.rec_button.height())))
        menu.deleteLater()

    def wait_on_close(self):
        if not self.live:
            return False
        self.closing = True
        for rec in self.live.values():
            rec.finish("App closed")
        stop = time.monotonic() + 0.35
        for rec in self.live.values():
            rec.done.wait(max(0, stop - time.monotonic()))
        if self.tick(time.monotonic()):
            self.closing = False
            self.owner.setEnabled(True)
            self.owner.message("A recording could not be saved. Check Activity before closing.", 30)
            return True
        if self.live:
            self.owner.setEnabled(False)
            self.owner.message("Finishing your recordings before closing…")
            QTimer.singleShot(200, self.owner.close)
            return True
        return False


class CaptureDialog(Dialog):
    def __init__(self, owner, uid):
        super().__init__(owner, "Photo and time-lapse", 575, 698)
        self.uid = uid
        self.media = owner.media
        self.view = owner.states[uid]
        self.last_frame = None
        self.head.addWidget(label(f"CAM {self.media.number(uid):02}", 13, True, "accent", mono=True))
        self.photo = label("", 14, False, "muted")
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setFixedHeight(204)
        self.photo.setStyleSheet("background:#080e14;color:#abc0d0;border-radius:10px;")
        self.content.addWidget(self.photo)
        line = row()
        name = CutLabel(16, True)
        name.setText(self.view.d.name)
        line.addWidget(name, 1)
        self.save = button("Save photo", self.take_photo, "small", "cam", "Save this image as a JPEG", 16)
        line.addWidget(self.save)
        self.content.addLayout(line)
        self.settings = panel()
        stack = col(self.settings, 10, 14)
        caption = row()
        caption.addWidget(label("MP4 time-lapse", 15, True))
        caption.addStretch()
        self.status = label("", 13, True, "warn")
        caption.addWidget(self.status)
        stack.addLayout(caption)
        setup = row()
        self.every = QComboBox()
        for seconds in (1, 2, 5, 10, 15, 30, 60):
            self.every.addItem("Every 1 sec" if seconds == 1 else f"Every {seconds} sec", seconds)
        self.every.addItem("Each layer", 0)
        self.every.setToolTip("Each layer is available during prints that report layer numbers.")
        self.speed = QComboBox()
        for rate in (12, 24, 30):
            self.speed.addItem(f"{rate} fps", rate)
        self.limit = QComboBox()
        for hours in (1, 2, 4, 8, 12, 24, 48):
            self.limit.addItem(f"{hours} hr", hours)
        rec = self.media.live.get(uid)
        plan = rec.plan if rec else Plan()
        for text, control, value in (
            ("Capture", self.every, plan.interval),
            ("Playback", self.speed, plan.fps),
            ("Time limit", self.limit, plan.hours),
        ):
            item = col(gap=5)
            item.addWidget(label(text, 12, True, "muted"))
            control.setCurrentIndex(control.findData(value))
            control.setAccessibleName(text)
            item.addWidget(control)
            setup.addLayout(item, 1)
        stack.addLayout(setup)
        self.end = QCheckBox("Finish when the printer reports the print has ended")
        self.end.setChecked(plan.stop_on_end and expected_reports(self.view.d))
        self.end.setVisible(expected_reports(self.view.d))
        stack.addWidget(self.end)
        self.detail = label("", 13, False, "muted", True)
        stack.addWidget(self.detail)
        self.content.addWidget(self.settings)
        self.saved = CutLabel(13, False, "accent")
        self.content.addWidget(self.saved)
        self.notes = label("", 13, False, "muted", True)
        self.content.addWidget(self.notes)
        self.folder = button("Open folder", self.open_folder, "quiet", "external", size=15)
        self.actions.addWidget(self.folder)
        self.actions.addStretch()
        self.actions.addWidget(button("Close", self.reject))
        self.go = button("Start time-lapse", self.begin, "primary", "video")
        self.stop = button("Stop and save", self.finish, "", "save")
        self.actions.addWidget(self.go)
        self.actions.addWidget(self.stop)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(420)
        self.every.currentIndexChanged.connect(self.refresh)
        self.speed.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def plan(self):
        return Plan(
            self.every.currentData(),
            self.speed.currentData(),
            self.limit.currentData(),
            self.end.isChecked(),
        )

    def take_photo(self):
        self.media.photo(self.uid, self)
        self.refresh()

    def open_folder(self):
        result = self.media.last.get(self.uid)
        rec = self.media.live.get(self.uid)
        folder = rec.folder if rec else result.path.parent if result and result.path else None
        if folder and folder.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def begin(self):
        folder = self.media.choose(self, "Choose a folder for the MP4 time-lapse")
        if not folder:
            return
        try:
            if self.media.start(self.uid, folder, self.plan()):
                self.refresh()
        except ValueError as ex:
            self.media.last[self.uid] = Result(None, 0, str(ex), True)
            self.refresh()

    def finish(self):
        self.media.stop(self.uid, "Time-lapse saved")
        self.refresh()

    def refresh(self, *_):
        now = time.monotonic()
        available = fresh(self.view, now)
        layer = can_layer(self.view, now)
        rec = self.media.live.get(self.uid)
        if not available:
            self.last_frame = None
            self.photo.setText("Waiting for a fresh camera image")
        elif self.view.picture.jpeg is not self.last_frame:
            self.last_frame = self.view.picture.jpeg
            pix = QPixmap()
            if pix.loadFromData(self.last_frame, "JPG"):
                self.photo.setPixmap(pix.scaled(493, 204, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.save.setEnabled(available)
        self.every.model().item(self.every.findData(0)).setEnabled(bool(layer or rec))
        for control in (self.every, self.limit, self.speed, self.end):
            control.setEnabled(not rec)
        self.go.setVisible(not rec)
        self.go.setEnabled(available and bool(self.every.currentData() or layer))
        self.stop.setVisible(bool(rec))
        self.stop.setEnabled(bool(rec and not rec.stopping.is_set()))
        last = self.media.last.get(self.uid)
        self.saved.setVisible(bool(last))
        self.saved.setText(self.media.summary(last) if last else "")
        self.folder.setVisible(bool(rec or (last and last.path)))
        if rec:
            seconds = rec.frames / rec.plan.fps
            status = (
                "Finishing…" if rec.stopping.is_set() else "Recording" if available else "Waiting for video"
            )
            self.status.setText(status)
            extra = f"   ·   {rec.skipped} skipped" if rec.skipped else ""
            self.detail.setText(
                f"{duration(now - rec.started)} elapsed   ·   {rec.frames} frames   ·   {seconds:.1f}s of video"
                + extra
            )
            self.notes.setText(
                "You can close this panel and keep watching. The red REC button brings you back. Closing the app or changing the camera finishes the file."
            )
        else:
            self.status.setText("")
            self.detail.setText(
                self.plan().description()
                if self.every.currentData() or layer
                else "Wait for a print with live layer numbers or choose a timed interval."
            )
            self.notes.setText(
                "Choose a folder when saving. Only the camera image is included. PrintCam skips stale frames and finishes after ten minutes without a fresh image."
            )

    def done(self, result):
        self.timer.stop()
        self.last_frame = None
        super().done(result)
