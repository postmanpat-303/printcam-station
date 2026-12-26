"""Digital camera close-ups in view coordinates. The original frame never changes."""

from dataclasses import dataclass

from PySide6.QtCore import QRectF

MAX_ZOOM = 8.0


def clamp(value, lower, upper):
    return min(max(value, lower), upper)


def offset(center, screen, picture):
    if screen >= picture:
        return (screen - picture) / 2
    return clamp(screen / 2 - center * picture, screen - picture, 0)


@dataclass
class Lens:
    factor: float = 1.0
    x: float = 0.5
    y: float = 0.5

    def bounds(self, screen, image):
        w, h = screen.width(), screen.height()
        scale = min(w / image.width(), h / image.height()) * self.factor
        a, b = image.width() * scale, image.height() * scale
        return QRectF(offset(self.x, w, a), offset(self.y, h, b), a, b)

    def center_at(self, screen, left, top, width, height):
        def coordinate(full, start, span):
            if span <= full:
                return 0.5
            return (full / 2 - clamp(start, full - span, 0)) / span

        self.x = coordinate(screen.width(), left, width)
        self.y = coordinate(screen.height(), top, height)

    def pan(self, screen, image, delta):
        rect = self.bounds(screen, image).translated(delta)
        self.center_at(screen, rect.left(), rect.top(), rect.width(), rect.height())

    def scale(self, screen, image, amount, point=None):
        """Keep the pixel under the pointer in place until the frame hits an edge."""
        rect = self.bounds(screen, image)
        if not rect.isValid():
            return
        before = self.factor
        self.factor = clamp(self.factor * amount, 1, MAX_ZOOM)
        if self.factor == 1:
            self.x = self.y = 0.5
            return
        ratio = self.factor / before
        x = screen.width() / 2 if point is None else clamp(point.x(), rect.left(), rect.right())
        y = screen.height() / 2 if point is None else clamp(point.y(), rect.top(), rect.bottom())
        self.center_at(
            screen,
            x - (x - rect.left()) * ratio,
            y - (y - rect.top()) * ratio,
            rect.width() * ratio,
            rect.height() * ratio,
        )
