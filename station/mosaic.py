"""An explicit, local wall photo assembled only from current direct camera frames.

Build a frozen preview first. No grabs of windows or desktop content, no camera
addresses, file paths, printer names or arbitrary firmware text in the overlay.
"""

import math
import time
from dataclasses import dataclass

from PySide6.QtCore import QBuffer, QIODevice, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QCheckBox, QComboBox

from .activity import MODES
from .capture import fresh, snapshot
from .widgets import Dialog, button, font, icon_mark, label, row

PER_SHEET = 9


@dataclass(frozen=True)
class Shot:
    number: int
    jpeg: bytes
    mode: str = ""
    percent: float | None = None
    layer: int | None = None

    @property
    def caption(self):
        items = [self.mode] if self.mode else []
        if self.layer is not None:
            items.append(f"Layer {self.layer:d}")
        if self.percent is not None:
            items.append(f"{self.percent:g}%")
        return "   ·   ".join(items)


def freeze(owner, now):
    if owner.demo or owner.offline:
        return ()
    result = []
    for index, state in enumerate(owner.current, 1):
        if not fresh(state, now):
            continue
        job = state.recent_job(now)
        if job and job.state in MODES:
            shot = Shot(index, state.picture.jpeg, job.state, job.pct, job.layer)
        else:
            shot = Shot(index, state.picture.jpeg)
        result.append(shot)
    return tuple(result)


def compose(shots, theme, progress=True):
    """Render one sheet at photo resolution. Never crop or colour the source pixels."""
    n = len(shots)
    if not 1 <= n <= PER_SHEET:
        raise ValueError("Choose between one and nine cameras.")
    columns = 1 if n == 1 else 2 if n <= 4 else 3
    rows = math.ceil(n / columns)
    tile = {1: 1280, 2: 800, 3: 640}[columns]
    frame = tile * 9 // 16
    gutter, edge = 18, 30
    height = frame + 64
    width = edge * 2 + columns * tile + (columns - 1) * gutter
    canvas = QImage(width, 98 + rows * height + (rows - 1) * gutter + edge, QImage.Format_RGB32)
    canvas.fill(QColor(theme.bg))
    p = QPainter(canvas)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(edge, 24, icon_mark(theme, 48))
        p.setFont(font(32, True))
        p.setPen(QColor(theme.text))
        p.drawText(edge + 64, 59, "PrintCam Station")
        p.setFont(font(20, True))
        p.setPen(QColor(theme.muted))
        heading = "1 camera" if n == 1 else f"{n} cameras"
        p.drawText(QRect(edge, 24, width - edge * 2, 48), Qt.AlignRight | Qt.AlignVCenter, heading)
        for i, shot in enumerate(shots):
            r, c = divmod(i, columns)
            count = min(columns, n - r * columns)
            x = edge + (columns - count) * (tile + gutter) // 2 + c * (tile + gutter)
            y = 98 + r * (height + gutter)
            pix = QImage.fromData(shot.jpeg, "JPG")
            if pix.isNull():
                raise ValueError("A camera image could not be decoded. Capture again.")
            size = pix.size().scaled(tile, frame, Qt.KeepAspectRatio)
            p.save()
            rounded = QPainterPath()
            rounded.addRoundedRect(QRectF(x, y, tile, height), 16, 16)
            p.setClipPath(rounded)
            p.fillPath(rounded, QColor(theme.panel))
            p.fillRect(x, y, tile, frame, QColor("#070b10"))
            p.drawImage(
                QRect(
                    x + (tile - size.width()) // 2,
                    y + (frame - size.height()) // 2,
                    size.width(),
                    size.height(),
                ),
                pix,
            )
            p.setPen(QColor(theme.accent))
            p.setFont(font(21, True, mono=True))
            p.drawText(x + 21, y + frame + 40, f"CAM {shot.number:02d}")
            if progress:
                p.setPen(QColor(theme.text))
                p.setFont(font(22, True))
                box = QRect(x + 160, y + frame, tile - 182, 63)
                caption = p.fontMetrics().elidedText(shot.caption, Qt.ElideRight, box.width())
                p.drawText(box, Qt.AlignRight | Qt.AlignVCenter, caption)
                if shot.percent is not None:
                    p.fillRect(x, y + frame, tile, 4, QColor(theme.line))
                    p.fillRect(x, y + frame, round(tile * shot.percent / 100), 4, QColor(theme.accent))
            p.restore()
    finally:
        p.end()
    return canvas


def encode(canvas):
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not canvas.save(buf, "JPEG", 95):
        raise ValueError("Could not encode photo.")
    return bytes(buf.data())


class WallPhoto(Dialog):
    def __init__(self, owner):
        super().__init__(owner, "Wall photo", 780, 712)
        self.shots = ()
        self.canvas = None
        self.keys = {}
        self.excluded = set()
        self.again = button("Capture again", self.take, "small", "retry", size=16)
        self.head.addWidget(self.again)
        self.preview = label("", 16, True)
        self.preview.setFixedHeight(392)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumWidth(0)
        self.preview.setStyleSheet("background:#080e14;color:#abc0d0;border-radius:10px;")
        self.content.addWidget(self.preview)
        controls = row()
        self.pages = QComboBox()
        self.pages.setAccessibleName("Camera group")
        self.pages.currentIndexChanged.connect(self.change_page)
        controls.addWidget(self.pages)
        self.progress = QCheckBox("Include print progress")
        self.progress.setChecked(True)
        self.progress.toggled.connect(self.render)
        controls.addWidget(self.progress)
        controls.addStretch()
        self.count = label("", 13, True, "muted")
        controls.addWidget(self.count)
        self.content.addLayout(controls)
        self.include = []
        selection = row(gap=8)
        selection.addWidget(label("Include", 13, True, "muted"))
        for _ in range(PER_SHEET):
            checkbox = QCheckBox()
            checkbox.toggled.connect(self.include_changed)
            self.include.append(checkbox)
            selection.addWidget(checkbox)
        selection.addStretch()
        self.content.addLayout(selection)
        self.note = label(
            "Only fresh, direct camera images are shown. Printer names, filenames and desktop windows stay out. Check the preview for anything visible in the workshop.",
            14,
            False,
            "muted",
            True,
        )
        self.content.addWidget(self.note)
        self.actions.addStretch()
        self.actions.addWidget(button("Cancel", self.reject))
        self.save = button("Save JPEG…", self.write, "primary", "save")
        self.actions.addWidget(self.save)
        self.take()

    def take(self):
        current = self.pages.currentIndex()
        self.shots = freeze(self.owner, time.monotonic())
        self.keys = {n: state.d.uid for n, state in enumerate(self.owner.current, 1)}
        self.pages.blockSignals(True)
        self.pages.clear()
        for start in range(0, len(self.shots), PER_SHEET):
            self.pages.addItem(f"Group {1 + start // PER_SHEET}")
        self.pages.setCurrentIndex(max(0, min(current, self.pages.count() - 1)))
        self.pages.setVisible(self.pages.count() > 1)
        self.pages.blockSignals(False)
        self.change_page()

    def group(self):
        start = max(0, self.pages.currentIndex()) * PER_SHEET
        return self.shots[start : start + PER_SHEET]

    def change_page(self, *_):
        group = self.group()
        for i, check in enumerate(self.include):
            check.blockSignals(True)
            check.setVisible(i < len(group))
            if i < len(group):
                check.setText(f"{group[i].number:02d}")
                check.setAccessibleName(f"Include camera {group[i].number}")
            check.setChecked(i < len(group) and self.keys[group[i].number] not in self.excluded)
            check.blockSignals(False)
        self.render()

    def include_changed(self, *_):
        for shot, check in zip(self.group(), self.include, strict=False):
            key = self.keys[shot.number]
            if check.isChecked():
                self.excluded.discard(key)
            else:
                self.excluded.add(key)
        self.render()

    def render(self, *_):
        shots = [s for s, check in zip(self.group(), self.include, strict=False) if check.isChecked()]
        self.canvas = None
        total = len(self.owner.current)
        self.count.setText(f"{len(self.shots)} of {total} cameras available")
        if not shots:
            self.preview.setText(
                "Select at least one camera" if self.shots else "No fresh direct images. Try Capture again."
            )
        else:
            try:
                self.canvas = compose(shots, self.t, self.progress.isChecked())
            except ValueError as ex:
                self.preview.setText(str(ex))
            else:
                self.preview.setPixmap(
                    QPixmap.fromImage(self.canvas).scaled(
                        714, 392, Qt.KeepAspectRatio, Qt.SmoothTransformation
                    )
                )
        self.save.setEnabled(self.canvas is not None)

    def write(self):
        if self.canvas is None:
            return
        folder = self.owner.media.choose(self, "Choose a folder for the wall photo")
        if not folder:
            return
        try:
            path = snapshot(encode(self.canvas), folder, None)
        except (ValueError, OSError):
            self.note.setText("Could not save this photo. Check the chosen folder and available space.")
        else:
            self.owner.message(f"Wall photo saved   ·   {path.name}")
            self.accept()

    def done(self, result):
        self.canvas = None
        self.shots = ()
        self.keys.clear()
        self.excluded.clear()
        self.preview.clear()
        super().done(result)
