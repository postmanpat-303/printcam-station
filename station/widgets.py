"""Reusable widgets and themed Lucide controls."""

from html import escape

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .branding import mark_svg, symbol


def svg_pixmap(svg, size):
    p = QPixmap(size * 2, size * 2)
    p.fill(Qt.GlobalColor.transparent)
    qp = QPainter(p)
    QSvgRenderer(svg.encode("utf-8")).render(qp)
    qp.end()
    p.setDevicePixelRatio(2.0)
    return p


def glyph(name, color, size=20):
    return svg_pixmap(symbol(name, color), size)


def icon_mark(t, size=40):
    return svg_pixmap(mark_svg(t), size)


def row(parent=None, gap=10, margin=0):
    layout = QHBoxLayout(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(*(margin if isinstance(margin, tuple) else (margin,) * 4))
    return layout


def col(parent=None, gap=10, margin=0):
    layout = QVBoxLayout(parent)
    layout.setSpacing(gap)
    layout.setContentsMargins(*(margin if isinstance(margin, tuple) else (margin,) * 4))
    return layout


def panel(name="box"):
    w = QFrame()
    w.setObjectName(name)
    return w


def font(size, bold=False, mono=False):
    f = QFont(QApplication.font())
    if mono:
        f.setFamilies(["IBM Plex Mono", "Cascadia Mono", "Menlo", "DejaVu Sans Mono", "monospace"])
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def label(text="", size=14, bold=False, role="", wrap=False, mono=False):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setProperty("role", role)
    w.setFont(font(size, bold, mono))
    w.setWordWrap(wrap)
    return w


def badge(pix):
    w = QLabel()
    w.setPixmap(pix)
    return w


def button(text, slot=None, role="", icon="", tip="", size=18, color=None):
    w = QPushButton(text)
    w.setAutoDefault(False)
    w.setProperty("role", role)
    if icon:
        w.setProperty("glyph", icon)
        w.setIconSize(QSize(size, size))
        w.setProperty("ink", color)
    if tip:
        w.setToolTip(tip)
    w.setAccessibleName(text or tip)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if role == "icon":
        w.setFixedSize(34, 34)
    if slot:
        w.clicked.connect(slot)
    return w


def recolor(container, t):
    for w in container.findChildren(QPushButton):
        glyph_name = w.property("glyph")
        if glyph_name:
            ink = w.property("ink") or {
                "primary": t.accent_ink,
                "danger": t.bad,
                "coffee": "#241d08",
                "quiet": t.muted,
            }.get(w.property("role"), t.text)
            w.setIcon(QIcon(glyph(glyph_name, ink, w.iconSize().width())))
    for w in container.findChildren(QLabel):
        if w.property("mark"):
            w.setPixmap(icon_mark(t, w.property("mark")))


def link(url):
    return lambda: QDesktopServices.openUrl(QUrl(url))


class CutLabel(QLabel):
    def __init__(self, size, bold=False, role="", mono=False):
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setFont(font(size, bold, mono))
        self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(size + 7)
        self.whole = ""

    def setText(self, text):
        if text == self.whole:
            return
        self.whole = text
        # QLabel itself uses plain text. Keep its tooltip plain even if a
        # printer reports a filename containing markup.
        self.setToolTip("<qt>" + escape(text) + "</qt>" if "<" in text else text)
        self.recut()

    def recut(self):
        super().setText(
            self.fontMetrics().elidedText(self.whole, Qt.TextElideMode.ElideRight, max(0, self.width() - 1))
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.recut()


class Dialog(QDialog):
    def __init__(self, owner, title, width=530, height=570):
        super().__init__(owner)
        self.owner = owner
        self.t = owner.theme
        self.setWindowTitle(title + " · PrintCam Station")
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
        self.body = col(self, gap=14, margin=(22, 19, 22, 18))
        self.head = row()
        self.head.addWidget(label(title, 22, True))
        self.head.addStretch()
        self.body.addLayout(self.head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        wrap = QWidget()
        self.content = col(wrap, gap=11, margin=(0, 0, 6, 0))
        self.content.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.scroll.setWidget(wrap)
        self.body.addWidget(self.scroll, 1)
        self.actions = row(gap=8)
        self.body.addLayout(self.actions)
        self.desired = QSize(width, height)

    def showEvent(self, event):
        rect = self.owner.screen().availableGeometry()
        self.resize(
            min(rect.width() - 28, self.desired.width()), min(rect.height() - 65, self.desired.height())
        )
        recolor(self, self.owner.theme)
        super().showEvent(event)
