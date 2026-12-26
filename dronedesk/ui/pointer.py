"""She points at the screen (docs/V3_PLAN.md, Part C2): a see-through, click-through layer over the screen that rings
the button she is about to press or the field she will type in, in her colour, with its name in a small tag.

Shapes only (no new art). It fades in and out quickly (170 / 130 ms, ease-out) and follows the animation setting: with
animation off it simply appears and goes. It never takes a click or the keyboard.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from . import design
from .utility_motion import Track

PAD = 6  # between the control and the ring
FADE_IN_MS, FADE_OUT_MS = 170, 130


def _filled(accent: QColor) -> tuple[str, str]:
    """The tag's fill and text: her colour, with dark text on a light one and white on a dark one (as widgets.filled,
    which this module cannot import: widgets -> live -> widgets)."""
    def luminance(c: QColor) -> float:
        def channel(v: float) -> float:
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        return 0.2126 * channel(c.redF()) + 0.7152 * channel(c.greenF()) + 0.0722 * channel(c.blueF())

    color = QColor(accent)
    if luminance(color) > 0.35:
        return color.name(), "#17112a"
    while luminance(color) > 0.17:
        color = color.darker(108)
    return color.name(), "#ffffff"


def to_logical(rect: tuple[int, int, int, int]) -> QRect:
    """A rectangle from UI Automation (physical pixels) in Qt's coordinates: the screen whose physical area holds its
    middle, scaled by that screen's device pixel ratio."""
    left, top, right, bottom = rect
    cx, cy = (left + right) / 2, (top + bottom) / 2
    for screen in QGuiApplication.screens():
        g, ratio = screen.geometry(), screen.devicePixelRatio() or 1.0
        x0, y0 = g.x(), g.y()  # Windows keeps a screen's corner in physical pixels; its size is logical
        if x0 <= cx < x0 + g.width() * ratio and y0 <= cy < y0 + g.height() * ratio:
            return QRect(round(x0 + (left - x0) / ratio), round(y0 + (top - y0) / ratio),
                         max(1, round((right - left) / ratio)), max(1, round((bottom - top) / ratio)))
    return QRect(left, top, max(1, right - left), max(1, bottom - top))


class Pointer(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.accent = QColor(design.ACCENT)
        self.target = QRect()
        self.label = ""
        self.opacity = 0.0
        self._fade = Track(self, 0.0, self._alpha)
        self._end = QTimer(self, singleShot=True, timeout=self.leave)
        self._font = QFont("Segoe UI", design.FONT_NOTE, QFont.DemiBold)

    def set_accent(self, colour: str) -> None:
        tone = QColor(colour)
        if tone.isValid():
            self.accent = tone

    def point_at(self, target: QRect, label: str = "", seconds: float = 2.0) -> None:
        """Ring `target` (Qt coordinates) for `seconds`, then fade away."""
        screen = QGuiApplication.screenAt(target.center()) or QGuiApplication.primaryScreen()
        area = screen.geometry()
        self.setGeometry(area)
        self.target = target.translated(-area.topLeft())
        self.label = " ".join(label.split())[:48]
        self.show()
        self.raise_()
        self._fade.to(1.0, FADE_IN_MS)
        self._end.start(max(300, int(seconds * 1000)))
        self.update()

    def leave(self) -> None:
        self._end.stop()
        self._fade.to(0.0, FADE_OUT_MS)
        if not self.isVisible() or self.opacity == 0.0:
            self.hide()

    def _alpha(self, value) -> None:
        if not isValid(self):
            return  # the window is being destroyed (the program closes): nothing to fade
        self.opacity = float(value)
        if self.opacity <= 0.0 and self._fade.target == 0.0 and self.isVisible():
            self.hide()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.target.isNull():
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(max(0.0, min(1.0, self.opacity)))
        ring = QRectF(self.target).adjusted(-PAD, -PAD, PAD, PAD)
        radius = min(10.0, ring.height() / 2)
        for width, alpha in ((12.0, 0.12), (7.0, 0.22), (3.0, 1.0)):  # a soft glow, then the ring itself
            colour = QColor(self.accent)
            colour.setAlphaF(alpha)
            p.setPen(QPen(colour, width))
            p.drawRoundedRect(ring, radius, radius)
        if self.label:
            metrics = QFontMetricsF(self._font)
            width = metrics.horizontalAdvance(self.label) + 16
            height = metrics.height() + 6
            x = max(4.0, min(ring.left(), self.width() - width - 4))
            y = ring.top() - height - 6 if ring.top() - height - 6 > 4 else ring.bottom() + 6
            tag = QPainterPath()
            tag.addRoundedRect(QRectF(x, y, width, height), height / 2, height / 2)
            fill, ink = _filled(self.accent)
            p.fillPath(tag, QColor(fill))
            p.setPen(QColor(ink))
            p.setFont(self._font)
            p.drawText(QRectF(x, y, width, height), Qt.AlignCenter, self.label)
        p.end()
