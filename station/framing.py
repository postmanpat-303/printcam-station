"""Adjust the two read-only DWM clips for non-standard slicer layouts.
Windows composites the source. PrintCam never acquires the window pixels.
"""

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QComboBox, QDialog, QWidget

from . import mirror
from .widgets import button, col, label, recolor, row

WHOLE = (0, 0, 10000, 10000)


def bounds(box, start, finish):
    x, y, a, b = box

    def point(p):
        return [
            max(0, min(10000, round((p.x() - x) * 10000 / a))),
            max(0, min(10000, round((p.y() - y) * 10000 / b))),
        ]

    x1, y1 = point(start)
    x2, y2 = point(finish)
    if min(abs(x2 - x1), abs(y2 - y1)) < 100:
        return None
    return (min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1))


class Canvas(QWidget):
    def __init__(self, parent):
        super().__init__()
        self.dialog = parent
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMinimumSize(260, 145)
        self.box = None
        self.start = None
        self.setAccessibleName("Drag over the part of the slicer to display")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#07090c"))
        if self.box:
            x, y, a, b = self.box
            x0, y0, w, h = self.dialog.current()
            rect = QRect(
                round(x + x0 * a / 10000),
                round(y + y0 * b / 10000),
                round(w * a / 10000),
                round(h * b / 10000),
            )
            painter.fillRect(rect, QColor("#303e48"))
            painter.setPen(QPen(QColor("#54ffd2"), 5))
            painter.drawRect(rect)
        painter.end()

    def mousePressEvent(self, event):
        if self.box and event.button() == Qt.MouseButton.LeftButton:
            p = event.position().toPoint()
            if QRect(*self.box).contains(p):
                self.start = p

    def mouseMoveEvent(self, event):
        if self.box and self.start is not None:
            area = bounds(self.box, self.start, event.position().toPoint())
            if area:
                self.dialog.areas[self.dialog.mode.currentIndex()] = area
                self.dialog.render_preview()
                self.update()

    def mouseReleaseEvent(self, event):
        self.mouseMoveEvent(event)
        self.start = None


class Areas(QDialog):
    def __init__(self, owner, brand, title, areas):
        super().__init__(owner)
        self.setWindowTitle("Adjust slicer areas · PrintCam Station")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.brand = brand
        self.title = title
        self.original = mirror.defaults(brand)
        self.areas = list(areas)
        self.source = mirror.Mirror()
        self.start_handle = mirror.windows(brand).get(title)
        layout = col(self, gap=12, margin=18)
        header = row()
        header.addWidget(label("Adjust slicer areas", 20, True))
        header.addStretch()
        self.mode = QComboBox()
        self.mode.addItems(["Camera", "Status strip"])
        header.addWidget(self.mode)
        layout.addLayout(header)
        layout.addWidget(
            label(
                "Drag a box over the camera, then switch to Status strip and select the readings you want. The preview below updates as you drag.",
                13,
                False,
                "muted",
                True,
            )
        )
        self.canvas = Canvas(self)
        layout.addWidget(self.canvas, 4)
        line = row(gap=14)
        line.addWidget(label("Preview", 14, True))
        self.preview = QWidget()
        self.preview.setMinimumHeight(72)
        line.addWidget(self.preview, 1)
        layout.addLayout(line, 1)
        self.message = label("", 13, False, "warn", True)
        layout.addWidget(self.message)
        buttons = row()
        buttons.addWidget(button("Defaults", self.reset, "small", "retry"))
        buttons.addStretch()
        buttons.addWidget(button("Cancel", self.reject))
        self.save = button("Use areas", self.accept, "primary", "check")
        buttons.addWidget(self.save)
        layout.addLayout(buttons)
        self.mode.currentIndexChanged.connect(self.render_preview)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.render_preview)
        self.timer.start(450)
        self.finished.connect(self.stop)
        screen = owner.screen().availableGeometry()
        self.resize(min(1020, screen.width() - 55), min(830, screen.height() - 75))
        recolor(self, owner.t)

    def stop(self, *_):
        self.timer.stop()
        self.source.close()

    def current(self):
        i = self.mode.currentIndex()
        return self.areas[i] or self.original[i]

    def reset(self):
        self.areas = [(), ()]
        self.render_preview()

    def unavailable(self):
        self.source.close()
        self.canvas.box = None
        self.canvas.update()
        self.save.setEnabled(False)
        self.message.setText("Open the selected slicer window and leave it unminimised.")

    def render_preview(self, *_):
        if not self.isVisible() or self.isMinimized():
            self.source.close()
            return
        main = self.start_handle
        if not main or not mirror.WINDOWS or mirror.user.IsIconic(main):
            return self.unavailable()
        if self.canvas.start is None and mirror.windows(self.brand).get(self.title) != main:
            return self.unavailable()
        if not self.source.attach((main, main), int(self.winId())):
            return self.unavailable()
        size = self.source.size(0)
        if not size:
            return self.unavailable()
        scale = self.devicePixelRatioF()

        def region(target):
            pos = target.mapTo(self, QPoint(0, 0))
            return tuple(round(v * scale) for v in (pos.x(), pos.y(), target.width(), target.height()))

        box = mirror.fit((0, 0, self.canvas.width(), self.canvas.height()), (0, 0, size.cx, size.cy))
        self.canvas.box = (box.left, box.top, max(1, box.right - box.left), max(1, box.bottom - box.top))
        self.canvas.update()
        if not all(
            mirror.show_region(h, region(target), size, area, opacity)
            for h, target, area, opacity in (
                (self.source.handles[0], self.canvas, WHOLE, 171),
                (self.source.handles[1], self.preview, self.current(), 255),
            )
        ):
            return self.unavailable()
        need_both = abs(size.cx / size.cy / 1.875 - 1) > 0.075 and not all(self.areas)
        self.save.setEnabled(not need_both)
        self.message.setText(
            "Adjust both areas for this screen shape."
            if need_both
            else "A detached full-screen Bambu camera takes priority over the camera crop."
            if self.brand == "Bambu Lab"
            else "Only the window title and area positions are saved. Keep Workbench open on your printer."
        )
