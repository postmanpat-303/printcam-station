"""A camera tile separates feed freshness, telemetry freshness and user actions."""

import time
import weakref

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QFrame, QMenu, QProgressBar, QSizePolicy, QWidget

from .devices import expected_video
from .lens import MAX_ZOOM, Lens
from .mirror import WINDOWS, Mirror
from .state import State as State
from .widgets import CutLabel, button, col, font, glyph, label, row


class View(QWidget):
    def __init__(self, card):
        super().__init__()
        # A view and its tile must not hold one another alive between pages.
        self.card = weakref.proxy(card)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setMinimumHeight(72)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Enlarge " + card.state.d.name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pix = None
        self.badge = ""
        self.note = ""
        self.symbol = "cam"
        self.last_jpg = None
        self.action = button("", self.open_settings, "primary")
        self.action.setParent(self)
        self.action.hide()
        self.action.setMinimumHeight(32)
        self.hover = False
        self.mirroring = False
        self.target = False
        self.lens = Lens()
        self.grab_point = None
        self.suppress_toggle = False

    def open_settings(self):
        self.card.owner.edit(self.card.state.d.uid)

    def resizeEvent(self, event):
        self.arrange_action()
        super().resizeEvent(event)

    def arrange_action(self):
        if self.action.isHidden():
            return
        self.action.adjustSize()
        self.action.move(
            (self.width() - self.action.width()) // 2,
            max((self.height() - self.action.height()) // 2, self.height() // 2 + 2),
        )

    def apply(self, badge, note, symbol, action, picture):
        jpg = picture.jpeg if picture else None
        dirty = (self.badge, self.note, self.symbol, self.action.text()) != (badge, note, symbol, action)
        if self.last_jpg is not jpg:
            self.pix = None
            self.last_jpg = jpg
            if jpg:
                p = QPixmap()
                if p.loadFromData(jpg, "JPG"):
                    self.pix = p
            dirty = True
        if not dirty:
            return
        self.badge, self.note, self.symbol = badge, note, symbol
        self.action.setText(action)
        self.action.setVisible(bool(action))
        self.arrange_action()
        self.setToolTip(note if not picture or badge == "Stale" else self.view_tip())
        self.update()

    def paintEvent(self, event):
        t = self.card.owner.theme
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 8, 8)
        p.setClipPath(path)
        w, h = self.width(), self.height()
        p.fillPath(path, QColor("#06080c" if self.pix or self.mirroring else t.well))
        if self.mirroring:
            p.end()
            return
        if self.pix:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            frame = self.lens.bounds(self.size(), self.pix.size())
            shown = frame.intersected(QRectF(self.rect()))
            if frame.isValid() and shown.isValid():
                # Crop the source rectangle before scaling, even on a 4K monitor.
                factor = self.pix.width() / frame.width()
                p.drawPixmap(
                    shown,
                    self.pix,
                    QRectF(
                        (shown.x() - frame.x()) * factor,
                        (shown.y() - frame.y()) * factor,
                        shown.width() * factor,
                        shown.height() * factor,
                    ),
                )
            if self.badge == "Stale":
                p.fillRect(self.rect(), QColor(0, 0, 0, 108))
            p.setPen(Qt.PenStyle.NoPen)
            p.setFont(font(11, True))
            value = self.badge.upper()
            width = p.fontMetrics().horizontalAdvance(value) + 29
            p.setBrush(QColor(3, 6, 12, 188))
            p.drawRoundedRect(QRectF(11, 10, width, 23), 6, 6)
            dot = (
                "#ffb965"
                if value in ("STALE", "UNCHANGED")
                else "#afccff"
                if value == "DEMO"
                else "#67efbf"
            )
            p.setBrush(QColor(dot))
            p.drawEllipse(QRectF(20, 18, 7, 7))
            p.setPen(QColor("#ffffff"))
            p.drawText(33, 26, value)
            if self.card.state.d.uid in self.card.owner.media.live:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#812337"))
                p.drawRoundedRect(QRectF(16 + width, 10, 47, 23), 6, 6)
                p.setPen(QColor("#ffffff"))
                p.drawText(28 + width, 26, "REC")
            if self.hover or self.hasFocus() or self.card.owner.zoom:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(3, 6, 12, 205))
                p.drawRoundedRect(QRectF(w - 41, 9, 32, 31), 7, 7)
                p.drawPixmap(
                    w - 34, 16, glyph("restore" if self.card.owner.zoom else "expand", "#ffffff", 18)
                )
        elif self.note:
            icon_size = 30
            offset = h // 2 - (32 if self.action.isVisible() else 9)
            if h >= 135:
                p.drawPixmap((w - icon_size) // 2, offset - 20, glyph(self.symbol, t.muted, icon_size))
                offset += 12
            p.setFont(font(13, True))
            p.setPen(QColor(t.muted))
            text = p.fontMetrics().elidedText(self.note, Qt.TextElideMode.ElideRight, w - 22)
            p.drawText(QRect(8, offset, w - 16, 20), Qt.AlignmentFlag.AlignCenter, text)
        p.end()

    def enterEvent(self, e):
        self.hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hover = False
        self.update()
        super().leaveEvent(e)

    def view_tip(self):
        if not self.card.owner.zoom:
            return "Click to enlarge"
        if self.lens.factor == 1:
            return "Scroll to zoom in. Click to return to the wall."
        return "Drag to pan. Double-click to fit. Esc returns to the wall."

    def closeup(self):
        return bool(self.card.owner.zoom and self.pix and not self.mirroring)

    def magnify(self, factor, point=None):
        if not self.closeup():
            return
        self.lens.scale(self.size(), self.pix.size(), factor, point)
        self.grab_point = None
        self.setCursor(Qt.OpenHandCursor if self.lens.factor > 1 else Qt.PointingHandCursor)
        self.setToolTip(self.view_tip())
        self.card.zoom_buttons()
        self.update()

    def reset_lens(self):
        self.lens = Lens()
        self.grab_point = None
        self.setCursor(Qt.PointingHandCursor)
        self.update()

    def wheelEvent(self, e):
        if not self.closeup() or not e.angleDelta().y():
            super().wheelEvent(e)
            return
        delta = max(-4, min(4, e.angleDelta().y() / 120))
        self.magnify(1.25**delta, e.position())
        e.accept()

    def mousePressEvent(self, e):
        self.suppress_toggle = False
        if (
            e.button() == Qt.LeftButton
            and self.lens.factor > 1
            and self.closeup()
            and not QRect(self.width() - 41, 9, 32, 31).contains(e.position().toPoint())
        ):
            self.grab_point = e.position()
            self.setCursor(Qt.ClosedHandCursor)
            self.suppress_toggle = True
        e.accept()

    def mouseMoveEvent(self, e):
        if self.grab_point is not None and e.buttons() & Qt.LeftButton and self.closeup():
            self.lens.pan(self.size(), self.pix.size(), e.position() - self.grab_point)
            self.grab_point = e.position()
            self.update()
        else:
            super().mouseMoveEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton and self.lens.factor > 1:
            self.suppress_toggle = True
            self.magnify(0)
            e.accept()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.grab_point = None
            if self.lens.factor > 1:
                self.setCursor(Qt.OpenHandCursor)
            if not self.suppress_toggle:
                self.card.toggle()
            self.suppress_toggle = False

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.card.toggle()
        elif e.key() == Qt.Key.Key_D and not e.modifiers():
            self.card.details()
        else:
            super().keyPressEvent(e)


class Card(QFrame):
    def __init__(self, owner, state, index):
        super().__init__()
        self.owner = owner
        self.state = state
        self.mirror = Mirror()
        self.mirror_error = "Waiting for slicer"
        self.setObjectName("card")
        body = col(self, gap=7, margin=(12, 7, 12, 10))
        line = row(gap=9)
        self.number = label(f"{index + 1:02}", 13, True, "accent", mono=True)
        line.addWidget(self.number)
        self.name = CutLabel(16, True)
        self.name.setText(state.d.name)
        self.name.setAccessibleName(state.d.name)
        line.addWidget(self.name, 1)
        self.zoom_tools = QWidget()
        controls = row(self.zoom_tools, 3)
        self.smaller = button("", lambda: self.view.magnify(0.8), "icon", "smaller", "Zoom out  ·  -")
        self.fit = button("1×", lambda: self.view.magnify(0), "quiet", "", "Fit the camera  ·  0")
        self.fit.setFixedWidth(61)
        self.bigger = button("", lambda: self.view.magnify(1.25), "icon", "bigger", "Zoom in  ·  +")
        for control in self.smaller, self.fit, self.bigger:
            controls.addWidget(control)
        self.zoom_tools.hide()
        line.addWidget(self.zoom_tools)
        self.pill = label("", 12, True)
        line.addWidget(self.pill)
        self.insights = button(
            "", self.details, "icon", "activity", "Printer details and temperatures  ·  D", 18
        )
        line.addWidget(self.insights)
        self.capture_button = button(
            "", self.capture, "icon", "video", "Photo and time-lapse  ·  Ctrl+S", 18
        )
        line.addWidget(self.capture_button)
        self.angle_button = button("", self.angle_menu, "icon", "cam", "Choose camera angle", 17)
        line.addWidget(self.angle_button)
        self.angle_button.hide()
        if owner.demo:
            self.options = button(
                "",
                self.toggle,
                "icon",
                "restore" if owner.zoom else "expand",
                "Back to wall" if owner.zoom else "Enlarge camera",
                16,
            )
        else:
            self.options = button("", self.menu, "icon", "dots", "Printer options")
        line.addWidget(self.options)
        body.addLayout(line)
        self.view = View(self)
        body.addWidget(self.view, 1)
        self.footer = QWidget()
        foot = col(self.footer, gap=4)
        self.jobtext = CutLabel(14, True)
        primary = row(gap=8)
        primary.addWidget(self.jobtext, 1)
        self.pct = label("", 14, True, "accent", mono=True)
        primary.addWidget(self.pct)
        foot.addLayout(primary)
        self.metrics = CutLabel(12, False, "muted")
        foot.addWidget(self.metrics)
        self.bar = QProgressBar()
        self.bar.setFixedHeight(4)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 1000)
        foot.addWidget(self.bar)
        body.addWidget(self.footer)
        if state.d.adapter == "mirror":
            self.footer.setMinimumHeight(78 if owner.zoom else 56)
        self.details_width = 0
        self.refresh(time.monotonic())

    def retire(self):
        self.mirror.close()
        self.hide()
        # Drop decoded camera memory now, without waiting for Qt's deferred
        # widget deletion or Python's periodic cyclic garbage collection.
        self.view.pix = None
        self.view.last_jpg = None
        self.deleteLater()

    def position(self, index):
        self.number.setText(f"{index + 1:02}")
        self.name.setText(self.state.d.name)
        self.name.setAccessibleName(self.state.d.name)
        back = bool(self.owner.zoom)
        self.insights.setAccessibleName("Printer details for " + self.state.d.name)
        tip = "Back to wall" if back else "Enlarge camera"
        self.view.setAccessibleName("Back to wall" if back else "Enlarge " + self.state.d.name)
        if not back:
            self.view.reset_lens()
        if self.view.pix:
            self.view.setToolTip(self.view.view_tip())
        if self.owner.demo:
            self.options.setProperty("glyph", "restore" if back else "expand")
            self.options.setToolTip(tip)
            self.options.setAccessibleName(tip)
        if self.state.d.adapter == "mirror":
            self.footer.setMinimumHeight(78 if back else 56)
        self.view.update()

    def toggle(self):
        self.owner.toggle(self.state.d.uid)

    def zoom_buttons(self):
        visible = self.view.closeup()
        self.zoom_tools.setVisible(visible)
        if not visible:
            if self.view.lens.factor > 1:
                self.view.reset_lens()
            return
        value = self.view.lens.factor
        self.fit.setText(f"{value:.2f}".rstrip("0").rstrip(".") + "×")
        self.smaller.setEnabled(value > 1)
        self.bigger.setEnabled(value < MAX_ZOOM)

    def details(self):
        self.owner.show_details(self.state.d.uid)

    def capture(self):
        self.owner.capture(self.state.d.uid)

    def populate_angles(self, menu):
        state = self.state
        current = dict(state.angles).get(state.active_slot)
        first = "Automatic" + (" · " + current if current and not state.d.camera_slot else "")
        for slot, title in (("", first), *state.angles):
            option = menu.addAction(title)
            option.setCheckable(True)
            option.setChecked(slot == state.d.camera_slot)
            option.triggered.connect(
                lambda checked=False, choice=slot: self.owner.set_angle(state.d.uid, choice)
            )

    def angle_menu(self):
        m = QMenu(self)
        self.populate_angles(m)
        m.exec(self.angle_button.mapToGlobal(QPoint(0, self.angle_button.height())))
        m.deleteLater()

    def menu(self):
        m = QMenu(self)
        t = self.owner.theme
        uid = self.state.d.uid
        actions = [
            (
                "restore" if self.owner.zoom else "expand",
                "Return to wall" if self.owner.zoom else "Enlarge",
                self.toggle,
            ),
            ("activity", "Printer details", self.details),
            ("panel", "Open in mini wall", lambda: self.owner.mini_wall(uid)),
            ("settings", "Settings", lambda: self.owner.edit(uid)),
            ("retry", "Reconnect", lambda: self.owner.reconnect(uid)),
        ]
        if self.state.d.model in self.owner.model_names and not self.state.d.profile.brand:
            actions.append(("print", "Choose model", lambda: self.owner.pick(uid)))
        if expected_video(self.state.d) and not self.owner.offline:
            actions.insert(2, ("video", "Photo and time-lapse…", self.capture))
            if len(self.owner.current) > 1:
                actions.insert(3, ("grid", "Save wall photo…", self.owner.wall_photo))
        if self.state.d.hint and self.state.d.adapter != "identify":
            actions.append(
                ("search", "Model details", lambda: self.owner.find_model(self.state.d.hint, self.state.d))
            )
        if len(self.owner.current) > 1 and not self.owner.offline:
            actions.append(("grid", "Arrange cameras…", lambda: self.owner.arrange(uid)))
        actions.append(("trash", "Remove", lambda: self.owner.remove(uid)))
        for icon, text, fn in actions:
            m.addAction(QIcon(glyph(icon, t.text, 17)), text, fn)
            if icon in ("expand", "restore") and (self.state.angles or self.state.d.camera_slot):
                submenu = m.addMenu(QIcon(glyph("cam", t.text, 17)), "Camera angle")
                self.populate_angles(submenu)
        m.exec(self.options.mapToGlobal(QPoint(0, self.options.height())))
        m.deleteLater()

    def sync_mirror(self, handle, video=None):
        if self.state.d.adapter != "mirror":
            return
        owner = self.owner
        if not (owner.isVisible() and self.isVisible()) or owner.isMinimized() or owner.has_modal():
            self.mirror.close()
            return
        scale = owner.devicePixelRatioF()
        regions = []
        for target in (self.view, self.footer):
            pos = target.mapTo(owner, QPoint(0, 0))
            regions.append(
                tuple(round(i * scale) for i in [pos.x(), pos.y(), target.width(), target.height()])
            )
        d = self.state.d
        x, y, a, b = regions[1]
        # Use the space beside the readout for its source and a reminder that
        # this is a live window crop, without freshness or job detection.
        desired = 4 if d.profile.vendor == "Anycubic" else 7
        width = min(a, round(desired * b))
        gap = a - width
        if gap < round(152 * scale):
            gap = 0
        regions[1] = (x + gap, y, a - gap, b)
        self.details_width = round(gap / scale)
        self.mirror_error = self.mirror.update(
            handle, int(owner.winId()), d.profile.vendor, regions, video, (d.view_area, d.status_area)
        )
        self.footer.layout().setContentsMargins(
            0,
            0,
            self.footer.width() - self.details_width + 6
            if self.details_width and not self.mirror_error
            else 0,
            0,
        )
        self.view.mirroring = not self.mirror_error
        self.view.update()

    def refresh(self, now):
        state = self.state
        d = state.d
        t = self.owner.theme
        job = state.recent_job(now)
        badge = state.health(now)
        mirror = d.adapter == "mirror"
        if self.owner.demo:
            badge = "Demo"
        elif badge == "Current":
            badge = "Live"
        note = "Waiting for video"
        symbol = "cam"
        action = ""
        headline = d.model
        metrics = d.link.label
        label_text = "Connecting"
        color = t.muted
        if mirror:
            note = self.mirror_error
            symbol = "screen"
            label_text = "Slicer view" if not note else "Slicer needed"
            headline = "" if not note else d.model
            metrics = "" if not note else "Choose an open window in settings"
            if not note and self.details_width:
                headline = "Anycubic Slicer Next" if d.profile.vendor == "Anycubic" else "Bambu Studio"
                metrics = (
                    "Workbench  ·  View only"
                    if d.profile.vendor == "Anycubic"
                    else "If paused, play in Studio"
                )
            action = "Set up" if note else ""
        elif d.adapter == "identify":
            result = self.owner.assistant.results.get(d.hint)
            fact = result.facts if result else None
            note = fact.name if fact else "Check this printer model"
            action = "Review"
            label_text = "New printer"
            symbol = "search"
            headline = fact.description if fact and fact.description else d.hint
            metrics = (
                "Finding a profile…"
                if d.hint in self.owner.assistant.pending
                else "Waiting for a connection choice"
            )
        elif state.locked:
            note = state.locked
            label_text = "Setup needed"
            color = t.warn
            action = "Connect"
            symbol = "lock"
            headline = d.ip or d.model
            metrics = "Verify the printer address before connecting"
            if WINDOWS and d.profile.brand == "Bambu Lab":
                metrics = "Use a LAN access code or an open Bambu Studio window"
        elif job:
            label_text = job.state
            color = (
                t.good
                if label_text in {"Printing", "Complete"}
                else t.warn
                if label_text in {"Paused", "Pausing", "Stopped", "Attention"}
                else t.bad
                if label_text == "Error"
                else t.muted
            )
            headline = job.name or ("Ready for the next print" if label_text == "Idle" else d.model)
            data = []
            if job.layer is not None:
                data.append("Layer " + str(job.layer) + (f" / {job.layers}" if job.layers else ""))
            if job.duration:
                data.append(("~" if job.estimated else "") + job.duration + " left")
            if job.nozzle is not None:
                prefix = "Nozzle" if job.tool is None else f"Nozzle {job.tool}"
                data.append(f"{prefix} {job.nozzle:.0f}°")
            if job.bed is not None:
                data.append(f"Bed {job.bed:.0f}°")
            metrics = "   ·   ".join(data) or d.link.label
        elif d.adapter == "camera":
            label_text = "Camera only"
            metrics = "No print data"
        elif state.status_error or now - state.started > 16:
            label_text = "No status"
            metrics = state.status_error or "Waiting for a fresh printer report"
            color = t.warn
        if d.uid in self.owner.moves:
            metrics = "New address found. Review it in settings."
        if not mirror and not state.locked:
            if state.camera_error:
                note = state.camera_error
                symbol = "off"
            if (
                not state.picture
                and (state.camera_error or now - state.started > 15)
                and not self.owner.demo
            ):
                action = "Settings"
        if badge == "Stale":
            metrics = (
                "Last image " + str(max(0, int(now - state.picture.received))) + "s ago   ·   " + metrics
            )
        if badge == "Unchanged":
            metrics = "Image unchanged   ·   " + metrics
        allow_angles = bool((len(state.angles) > 1 or d.camera_slot) and d.video and not self.owner.demo)
        self.angle_button.setVisible(allow_angles)
        self.insights.setVisible(bool(self.owner.zoom) or self.width() >= (500 if allow_angles else 435))
        self.capture_button.setVisible(
            bool(self.owner.zoom) and not self.owner.offline and not self.owner.demo and expected_video(d)
        )
        if allow_angles:
            selected = dict(state.angles).get(state.active_slot or d.camera_slot, "")
            tip = "Choose camera angle" + (" · " + selected if selected else "")
            if self.angle_button.toolTip() != tip:
                self.angle_button.setToolTip(tip)
                self.angle_button.setAccessibleName(tip)
            if selected and self.owner.zoom:
                metrics = selected + "   ·   " + metrics
            if d.camera_slot and not state.picture and state.camera_error:
                note = "Camera angle unavailable"
                action = "Settings"
        self.jobtext.setText(headline)
        self.metrics.setText(metrics)
        if self.pill.text() != label_text or self.pill.property("ink") != color:
            self.pill.setText(label_text)
            self.pill.setProperty("ink", color)
            c = QColor(color)
            self.pill.setStyleSheet(
                f"QLabel {{color:{color}; background-color:rgba({c.red()},{c.green()},{c.blue()},25); border-radius:6px; padding:3px 8px;}}"
            )
        pct = job.pct if job and not state.locked else None
        self.pct.setText(f"{pct:g}%" if pct is not None else "")
        self.bar.setValue(int(10 * pct) if pct is not None else 0)
        self.bar.setVisible(pct is not None)
        self.view.apply(badge, note, symbol, action, state.picture)
        self.zoom_buttons()
