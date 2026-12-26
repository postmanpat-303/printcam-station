"""A rolling view of measured temperatures. Do not join gaps or lines from different tools."""

import math
from datetime import datetime, timedelta

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .activity import SAMPLE_STEP, TREND_WINDOW
from .diagnostics import temp
from .widgets import font


def segments(data, what):
    series = []
    previous = None
    for sample in data:
        if getattr(sample, what) is None:
            previous = None
            continue
        if (
            previous is None
            or sample.at - previous.at > SAMPLE_STEP * 1.7
            or (what == "nozzle" and sample.tool != previous.tool)
        ):
            series.append([])
        series[-1].append(sample)
        previous = sample
    return series


def visible(samples, now):
    if not samples:
        return [], 300, 250
    span = min(TREND_WINDOW, max(300, 300 * math.ceil((now - samples[0].at) / 300)))
    values = [s for s in samples if 0 <= now - s.at <= span]
    high = max((max(s.nozzle or 0, s.bed or 0) for s in values), default=0)
    scale = 50 if high < 292 else 100 if high < 592 else 200
    ceiling = max(100, scale * math.ceil((high + 8) / scale))
    return values, span, ceiling


class Trends(QWidget):
    def __init__(self, theme, readout):
        super().__init__()
        self.t = theme
        self.report = readout
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedHeight(146)
        self.setCursor(Qt.CrossCursor)
        self.setAccessibleName(
            "Recent temperatures in degrees Celsius. Use the left and right arrows to inspect readings."
        )
        self.data = []
        self.anchor = None
        self.now = 0
        self.span = 300
        self.ceiling = 250

    def sync(self, samples, now):
        self.now = now
        self.data, self.span, self.ceiling = visible(samples, now)
        if self.anchor is not None and (not self.data or self.anchor < self.data[0].at):
            self.anchor = None
        self.describe()
        self.update()

    def bounds(self):
        return QRectF(36, 12, max(24, self.width() - 49), self.height() - 38)

    def closest(self, t):
        if not self.data:
            return None
        return min(self.data, key=lambda entry: abs(t - entry.at))

    def point(self, x, value):
        rect = self.bounds()
        return QPointF(
            rect.right() - rect.width() * (self.now - x) / self.span,
            rect.bottom() - rect.height() * value / self.ceiling,
        )

    def describe(self):
        sample = self.closest(self.anchor) if self.anchor is not None else None
        if sample:
            when = datetime.now() - timedelta(seconds=max(0, self.now - sample.at))
            nozzle = "Nozzle" if sample.tool is None else f"Nozzle {sample.tool}"
            text = f"{when:%H:%M:%S}    {nozzle}  {temp(sample.nozzle)}    ·    Bed  {temp(sample.bed)}"
        else:
            text = f"Last {self.span // 60} min   ·   Hover or use ← → for readings"
        self.report.setText(text)
        self.setAccessibleDescription(text)

    def select(self, sample):
        self.anchor = sample.at if sample else None
        self.describe()
        self.update()

    def mouseMoveEvent(self, e):
        rect = self.bounds()
        x = max(rect.left(), min(rect.right(), e.position().x()))
        t = self.now - (rect.right() - x) / rect.width() * self.span
        nearest = self.closest(t)
        self.select(nearest if nearest and abs(nearest.at - t) < SAMPLE_STEP else None)

    def leaveEvent(self, e):
        if not self.hasFocus():
            self.select(None)
        super().leaveEvent(e)

    def focusOutEvent(self, e):
        self.select(None)
        super().focusOutEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Home, Qt.Key_End) and self.data:
            current = self.closest(self.anchor) if self.anchor is not None else None
            pos = self.data.index(current) if current else len(self.data) - 1
            if e.key() == Qt.Key_Home:
                pos = 0
            elif e.key() == Qt.Key_End:
                pos = len(self.data) - 1
            elif current:
                pos += 1 if e.key() == Qt.Key_Right else -1
            self.select(self.data[min(max(pos, 0), len(self.data) - 1)])
            e.accept()
            return
        super().keyPressEvent(e)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.draw(p)
        finally:
            p.end()

    def draw(self, p):
        t = self.t
        p.setRenderHint(QPainter.Antialiasing)
        r = self.bounds()
        p.setFont(font(11, False, True))
        step = (
            25
            if self.ceiling <= 150
            else 50
            if self.ceiling <= 300
            else 100
            if self.ceiling <= 600
            else 200
        )
        for value in range(0, self.ceiling + 1, step):
            y = r.bottom() - value * r.height() / self.ceiling
            p.setPen(QPen(QColor(t.line), 1))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(t.muted))
            p.drawText(
                QRectF(0, y - 9, 28, 18),
                Qt.AlignRight | Qt.AlignVCenter,
                str(value),
            )
        for i in range(3):
            x = r.left() + i * r.width() / 2
            txt = [f"-{self.span // 60}m", f"-{self.span / 120:g}m", "Now"][i]
            p.drawText(
                QRectF(x - (32 if i == 1 else 64 if i == 2 else 0), r.bottom() + 4, 64, 18),
                (Qt.AlignLeft, Qt.AlignHCenter, Qt.AlignRight)[i] | Qt.AlignVCenter,
                txt,
            )
        selected = self.closest(self.anchor) if self.anchor is not None else None
        if selected:
            x = self.point(selected.at, 0).x()
            p.setPen(QPen(QColor(t.muted), 1, Qt.DashLine))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for key, ink in (("nozzle", t.accent), ("bed", t.secondary)):
            color = QColor(ink)
            for section in segments(self.data, key):
                points = [self.point(s.at, getattr(s, key)) for s in section]
                path = QPainterPath(points[0])
                for pt in points[1:]:
                    path.lineTo(pt)
                p.setPen(QPen(color, 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawEllipse(points[-1], 2.7, 2.7)
            if selected and getattr(selected, key) is not None:
                p.setPen(QPen(color, 2.2))
                p.setBrush(QColor(t.panel))
                p.drawEllipse(self.point(selected.at, getattr(selected, key)), 4.4, 4.4)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(t.secondary), 1, Qt.DotLine))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
