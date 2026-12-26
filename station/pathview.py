"""Zoomable XY tool paths. Only one selected layer and one optional context layer live in Qt."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .gcode import UNKNOWN_TOOL
from .widgets import font

DARK_INKS = ("#69e7c7", "#ffba62", "#ce9aff", "#72b7ff", "#ff829c", "#e7ea69", "#78dbff", "#e9c2a8")
LIGHT_INKS = ("#047e70", "#b2530c", "#7546bb", "#1a62b9", "#c8295f", "#687000", "#097997", "#83482c")


def paths(layer, mono=False):
    """Build continuous strokes per tool without bridging travel or retraction gaps."""
    result = {}
    if not layer:
        return result
    points = layer.traces
    previous = None
    target = None
    end = None
    for i in range(0, len(points), 4):
        tool = layer.tools[i // 4] if layer.tools and not mono else UNKNOWN_TOOL
        if previous != tool:
            previous = tool
            target = result.setdefault(tool, QPainterPath())
            end = None
        start = (points[i], -points[i + 1])
        if start != end:
            target.moveTo(*start)
        end = (points[i + 2], -points[i + 3])
        target.lineTo(*end)
    return result


class Traces(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.bed = None
        self.mode = "tools"
        self.colours = {}
        self.only = None
        self.strokes = {}
        self.ghost = {}
        self.last = self.behind = None
        self.zoom = 1.0
        self.pan = QPointF()
        self.drag = None
        self.setMinimumSize(250, 110)
        self.setAccessibleName("Top view of XY extrusion moves")
        self.setToolTip(
            "Scroll to zoom in at the pointer. Drag to pan. Double-click to fit the entire print."
        )
        self.empty = "Reading G-code…"

    @property
    def path(self):
        return next(iter(self.strokes.values()), QPainterPath())

    def display(self, layer=None, empty="No extrusion moves in this layer", previous=None):
        self.empty = empty
        if layer is not self.last:
            self.strokes = paths(layer)
            self.last = layer
        if previous is not self.behind:
            self.ghost = paths(previous, True)
            self.behind = previous
        self.update()

    def fit(self):
        self.pan = QPointF()
        self.zoom = 1.0
        self.drag = None
        self.unsetCursor()
        self.update()

    def magnify(self, factor, cursor=None):
        if self.bed is None:
            return
        old = self.zoom
        self.zoom = min(32.0, max(1.0, self.zoom * factor))
        if self.zoom <= 1.0:
            self.fit()
            return
        center = QPointF(self.width() / 2, self.height() / 2)
        offset = (cursor if cursor is not None else center) - center
        self.pan = offset - (offset - self.pan) * (self.zoom / old)
        self.setCursor(Qt.OpenHandCursor)
        self.clamp()

    def clamp(self):
        limit_x = (self.zoom - 1) * self.width() * 0.5
        limit_y = (self.zoom - 1) * self.height() * 0.5
        self.pan.setX(max(-limit_x, min(limit_x, self.pan.x())))
        self.pan.setY(max(-limit_y, min(limit_y, self.pan.y())))
        self.update()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if self.bed is not None and delta:
            self.magnify(1.25 ** max(-8, min(8, delta / 120)), event.position())
            event.accept()
        else:
            super().wheelEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.zoom > 1:
            self.drag = event.position()
            self.setCursor(Qt.ClosedHandCursor)
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            self.pan += event.position() - self.drag
            self.drag = event.position()
            self.clamp()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = None
            if self.zoom > 1:
                self.setCursor(Qt.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.fit()
        else:
            super().mouseDoubleClickEvent(event)

    def colour(self, tool):
        theme = self.owner.theme
        if self.mode == "file" and tool in self.colours:
            return self.colours[tool]
        if tool == UNKNOWN_TOOL or self.mode == "mono":
            return theme.accent
        inks = LIGHT_INKS if theme.light else DARK_INKS
        return inks[tool % len(inks)]

    def paintEvent(self, event):
        t = self.owner.theme
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.rect())
            w, h = self.width(), self.height()
            clip = QPainterPath()
            clip.addRoundedRect(r, 11, 11)
            p.setClipPath(clip)
            p.fillPath(clip, QColor(t.well))
            p.setPen(QPen(QColor(t.line), 0.65))
            for x in range(w // 2 % 24, w, 24):
                p.drawLine(x, 0, x, h)
            for y in range(h // 2 % 24, h, 24):
                p.drawLine(0, y, w, y)
            present = sorted(n for n in self.strokes if self.only is None or n == self.only)
            if not present and not self.ghost:
                p.setPen(QColor(t.muted))
                p.setFont(font(14, True))
                message = (
                    f"T{self.only} has no extrusion on this layer" if self.only is not None else self.empty
                )
                p.drawText(r.adjusted(20, 10, -20, -10), Qt.AlignCenter | Qt.TextWordWrap, message)
                return
            box = self.bed if self.bed is not None else self.path.boundingRect()
            a = self.zoom * min((w - 56) / max(box.width(), 1), (h - 76) / max(box.height(), 1))
            p.save()
            p.translate(QPointF(w / 2, h / 2) + self.pan)
            p.scale(a, a)
            p.translate(-box.center())
            pen = QPen()
            pen.setWidthF(max(0.86 / a, min(0.35, 7.0 / a)))
            pen.setCapStyle(Qt.RoundCap)
            pen.setJoinStyle(Qt.RoundJoin)
            if self.ghost:
                pen.setColor(QColor(t.muted))
                p.setPen(pen)
                p.setOpacity(0.26)
                for shape in self.ghost.values():
                    p.drawPath(shape)
                p.setOpacity(1)
            for number in present:
                colour = QColor(self.colour(number))
                if self.mode == "file" and abs(colour.lightness() - QColor(t.well).lightness()) < 50:
                    pen.setColor(QColor(t.muted))
                    pen.setWidthF(pen.widthF() + 1.5 / a)
                    p.setPen(pen)
                    p.drawPath(self.strokes[number])
                    pen.setWidthF(pen.widthF() - 1.5 / a)
                pen.setColor(colour)
                p.setPen(pen)
                p.drawPath(self.strokes[number])
            p.restore()
            p.setFont(font(12, True, mono=True))
            self.tag(p, 9, 8, f"XY  {box.width():.1f} × {box.height():.1f} mm")
            self.tag(p, w - 80, 8, f"{self.zoom:g}×" if self.zoom.is_integer() else f"{self.zoom:.1f}×")
            pos = 9
            if not present:
                self.tag(p, pos, h - 32, "Previous layer only")
            for i, tool in enumerate(present):
                if tool == UNKNOWN_TOOL and len(present) == 1:
                    continue
                if pos > w - 126:
                    self.tag(p, pos, h - 32, f"+{len(present) - i}")
                    break
                pos += (
                    self.tag(
                        p, pos, h - 32, f"T{tool}" if tool != UNKNOWN_TOOL else "Other", self.colour(tool)
                    )
                    + 6
                )
        finally:
            p.end()

    def tag(self, painter, x, y, text, swatch=None):
        t = self.owner.theme
        width = painter.fontMetrics().horizontalAdvance(text) + (35 if swatch else 19)
        painter.setBrush(QColor(t.panel))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(QRectF(x, y, width, 23), 6, 6)
        if swatch:
            painter.setBrush(QColor(swatch))
            painter.setPen(QColor(t.muted))
            painter.drawEllipse(QRectF(x + 8, y + 7, 9, 9))
        painter.setPen(QColor(t.text))
        painter.drawText(x + (24 if swatch else 9), y + 16, text)
        return width
