"""An independent compact viewer of the station's existing frames and reports."""

import time
import weakref
from dataclasses import dataclass

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPixmap, QShortcut
from PySide6.QtWidgets import QAbstractButton, QCheckBox, QGridLayout, QSizePolicy, QWidget

from .devices import expected_reports, expected_video
from .widgets import button, col, font, label, recolor, row


@dataclass(frozen=True)
class Caption:
    uid: str
    name: str
    badge: str
    empty: str
    state: str
    percent: float | None
    duration: str
    recording: bool


def describe(s, now, demo, recording):
    """Report camera and job freshness separately, without file names or addresses."""
    health = s.health(now) if not s.locked and expected_video(s.d) else ""
    job = s.recent_job(now) if not s.locked else None
    if s.d.adapter == "mirror":
        empty = "Slicer on main wall"
    elif s.locked or s.d.adapter == "identify":
        empty = "Setup needed"
    elif not expected_video(s.d):
        empty = "Status only"
    elif s.camera_error:
        empty = "Camera unavailable"
    else:
        empty = "Connecting…"
    badge = {"Current": "Live"}.get(health, health)
    if demo:
        badge = "Demo"
    if job:
        status = job.state
    elif s.locked:
        status = "Connect in Station"
    elif s.d.adapter == "identify":
        status = "Review in Station"
    elif not expected_reports(s.d):
        status = "Camera only" if s.d.adapter != "mirror" else "Slicer view"
    elif s.status_error or s.job:
        status = "Status unavailable"
    else:
        status = "Waiting for status"
    return Caption(
        s.d.uid,
        s.d.name,
        badge,
        empty,
        status,
        job.pct if job else None,
        job.duration if job else "",
        recording and not demo,
    )


class Preview(QAbstractButton):
    """Display one small frame, safely dropping references on page changes."""

    def __init__(self, wall):
        super().__init__(wall)
        self.wall = weakref.proxy(wall)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.toggle)
        self.clear()

    def clear(self):
        self.caption = self.picture = self.pix = None
        self.hide()

    def toggle(self):
        if self.caption:
            self.wall.select("" if self.wall.focus else self.caption.uid)

    def sync(self, state, now):
        owner = self.wall.owner
        meta = describe(state, now, owner.demo, state.d.uid in owner.media.live)
        # Window mirrors belong solely to the main wall. Never take a
        # desktop screenshot or start a second camera session here.
        pic = state.picture if owner.demo or (not state.locked and expected_video(state.d)) else None
        if self.caption == meta and self.picture is pic:
            return
        if self.caption != meta:
            self.caption = meta
            action = "Back to the mini wall" if self.wall.focus else "Enlarge in mini wall"
            self.setAccessibleName(f"{meta.name}, {meta.badge or meta.empty}, {meta.state}. {action}")
            self.setToolTip(f"{meta.name} · {meta.state}\n{action}")
        if self.picture is not pic:
            self.picture = pic
            self.pix = None
            if pic:
                # The full wall usually has the same frame decoded already.
                self.pix = next(
                    (t.view.pix for t in owner.tiles if t.view.last_jpg is pic.jpeg and t.view.pix), None
                )
                if self.pix is None:
                    decoded = QPixmap()
                    if decoded.loadFromData(pic.jpeg, "JPG"):
                        self.pix = decoded
        self.update()

    def paintEvent(self, _):
        if not (c := self.caption):
            return
        theme = self.wall.owner.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, 7, 7)
        p.setClipPath(path)
        p.fillPath(path, QColor(theme.panel))
        w, h = self.width(), self.height()
        wide = w >= 255
        pic = QRect(0, 0, w, max(1, h - (46 if wide else 41)))
        p.fillRect(pic, QColor("#070b10" if self.pix else theme.well))
        if self.pix:
            size = self.pix.size().scaled(pic.size(), Qt.AspectRatioMode.KeepAspectRatio)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(
                QRect(
                    (w - size.width()) // 2,
                    (pic.height() - size.height()) // 2,
                    size.width(),
                    size.height(),
                ),
                self.pix,
            )
            if c.badge == "Stale":
                p.fillRect(pic, QColor(0, 0, 0, 155))
        else:
            p.setFont(font(12, True))
            p.setPen(QColor(theme.muted))
            p.drawText(
                pic, Qt.AlignmentFlag.AlignCenter, p.fontMetrics().elidedText(c.empty, Qt.ElideRight, w - 8)
            )
        if c.badge and (self.pix or c.badge == "Demo"):
            p.setFont(font(10, True))
            value = c.badge.upper()
            width = p.fontMetrics().horizontalAdvance(value) + 22
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(3, 6, 12, 208))
            p.drawRoundedRect(QRectF(6, 6, width, 18), 4, 4)
            dot = "#6ef2c3" if c.badge == "Live" else "#b8d7ff" if c.badge == "Demo" else "#ffb965"
            p.setBrush(QColor(dot))
            p.drawEllipse(QRectF(12, 12, 6, 6))
            p.setPen(QColor("#ffffff"))
            p.drawText(22, 19, value)
        if c.recording:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#b01736"))
            p.drawRoundedRect(QRectF(w - 43, 6, 37, 18), 4, 4)
            p.setPen(QColor("#ffffff"))
            p.setFont(font(10, True))
            p.drawText(w - 35, 19, "REC")
        p.setFont(font(13 if wide else 12, True))
        p.setPen(QColor(theme.text))
        p.drawText(8, h - (28 if wide else 25), p.fontMetrics().elidedText(c.name, Qt.ElideRight, w - 16))
        warning = c.state in {"Paused", "Error", "Stopped", "Status unavailable", "Connect in Station"}
        ink = theme.warn if warning else theme.accent if c.percent is not None else theme.muted
        p.setPen(QColor(ink))
        p.setFont(font(12 if wide else 11, True))
        text = c.state
        if c.percent is not None:
            text += f"  {c.percent:g}%"
            p.fillRect(QRectF(0, h - 3, w * min(100, max(0, c.percent)) / 100, 3), QColor(ink))
        if c.duration and p.fontMetrics().horizontalAdvance(text + "   " + c.duration + " left") < w - 16:
            text += "   " + c.duration + " left"
        p.drawText(8, h - 9, p.fontMetrics().elidedText(text, Qt.ElideRight, w - 16))
        if self.hasFocus() or self.underMouse():
            p.setPen(QColor(theme.accent))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(path)
        p.end()


class MiniWall(QWidget):
    """A top-level window so minimising the full station leaves the mini wall visible."""

    def __init__(self, owner):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.owner = weakref.proxy(owner)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setObjectName("surface")
        self.setWindowTitle("PrintCam Station  ·  Mini wall" + ("  ·  DEMO" if owner.demo else ""))
        self.setMinimumSize(335, 219)
        self.focus = ""
        self.page = 0
        self.key = None
        self.last = 0
        main = col(self, 5, 7)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        main.addLayout(self.grid, 1)
        self.tiles = [Preview(self) for _ in range(4)]
        bar = row(gap=5)
        self.top = QCheckBox("On top")
        self.top.setFont(font(12))
        self.top.setChecked(True)
        self.top.setToolTip("Ask the desktop to keep this window above other apps")
        self.top.toggled.connect(self.pin)
        self.back = button("", lambda: self.select(""), "icon", "grid", "Show four cameras")
        self.prev = button("", lambda: self.move_by(-1), "icon", "left", "Previous camera or page")
        self.position = label("", 12, True, "muted")
        self.nxt = button("", lambda: self.move_by(1), "icon", "right", "Next camera or page")
        self.open = button("", self.open_station, "icon", "expand", "Return to PrintCam Station")
        bar.addWidget(self.top)
        bar.addStretch()
        for item in (self.prev, self.position, self.nxt):
            bar.addWidget(item)
        bar.addStretch()
        bar.addWidget(self.back)
        bar.addWidget(self.open)
        main.addLayout(bar)
        for key, action in (
            ("Right", lambda: self.move_by(1)),
            ("Left", lambda: self.move_by(-1)),
            ("Escape", self.leave),
            ("Ctrl+Shift+M", self.close),
        ):
            QShortcut(QKeySequence(key), self).activated.connect(action)
        self.recolor()

    def recolor(self):
        self.setWindowIcon(self.owner.windowIcon())
        recolor(self, self.owner.theme)
        for tile in self.tiles:
            tile.update()

    def pin(self, checked):
        rect = self.geometry()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, checked)
        self.setGeometry(rect)
        self.show()

    def leave(self):
        if self.focus and len(self.owner.current) > 1:
            self.select("")
        else:
            self.close()

    def open_station(self):
        if self.owner.isMinimized():
            self.owner.setWindowState(self.owner.windowState() & ~Qt.WindowState.WindowMinimized)
        self.owner.show()
        self.owner.raise_()
        self.owner.activateWindow()
        if self.focus:
            self.owner.focus_camera(self.focus)
        self.close()

    def select(self, uid="", start=None):
        self.focus = uid
        if start is not None:
            self.page = max(0, start // 4)
        self.refresh(time.monotonic(), force=True)

    def move_by(self, delta):
        uids = [state.d.uid for state in self.owner.current]
        if self.focus in uids:
            self.select(uids[(uids.index(self.focus) + delta) % len(uids)])
        elif uids:
            self.page = (self.page + delta) % ((len(uids) + 3) // 4)
            self.select("")

    def refresh(self, now, force=False):
        if not force and (now - self.last < 0.24 or self.isMinimized()):
            return
        self.last = now
        states = self.owner.current
        total = len(states)
        if not total:
            self.close()
            return
        index = next((i for i, s in enumerate(states) if s.d.uid == self.focus), None)
        pages = (total + 3) // 4
        if index is None or total == 1:
            self.focus = ""
            self.page = min(self.page, pages - 1)
            visible = states[4 * self.page : 4 * self.page + 4]
            current, count = self.page, pages
        else:
            self.page = index // 4
            visible = [states[index]]
            current, count = index, total
        n = len(visible)
        cols = 1 if n == 1 or (n == 2 and self.height() > self.width()) else 2
        key = (n, cols, current, count, bool(self.focus))
        if key != self.key:
            self.key = key
            self.back.setVisible(bool(self.focus))
            self.position.setText(f"{current + 1} / {count}")
            for item in self.prev, self.position, self.nxt:
                item.setVisible(count > 1)
            for i, tile in enumerate(self.tiles):
                self.grid.removeWidget(tile)
                if i < n:
                    self.grid.addWidget(tile, i // cols, i % cols, 1, 2 if n == 3 and i == 2 else 1)
                    tile.show()
                else:
                    tile.clear()
            for i in range(2):
                self.grid.setRowStretch(i, int(i == 0 or n > cols))
                self.grid.setColumnStretch(i, int(i < cols))
        for tile, state in zip(self.tiles, visible, strict=False):
            tile.sync(state, now)

    def closeEvent(self, event):
        for tile in self.tiles:
            tile.clear()
        if self.owner.mini is self:
            self.owner.mini = None
        super().closeEvent(event)
