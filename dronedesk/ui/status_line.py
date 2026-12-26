"""A small label under the drone while she works (docs/V3_PLAN.md, Part C1): "Слушаю…", "Думаю…", "Делаю: открыть
программу…", "Жду тебя…", "Нажимаю «Отправить» через 3… (Esc — отмена)". Hidden when she idles.

It stands under her window when there is room, else over her head, and steps over or under the typing box when that
stands there; it never takes a click.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

from . import design, placement
from .utility_motion import Track

MAX_W = 340


class StatusLine(QWidget):
    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.text = ""
        self.accent = QColor(design.ACCENT)
        self.anchor = QRect()
        self.below = 0  # the room a tail takes under her desk, inside her window
        self.avoid = lambda: None  # () -> a QRect it must not cover (the typing box), or None
        self.opacity = 0.0
        self._font = QFont("Segoe UI", design.FONT_NOTE)
        self._fade = Track(self, 0.0, self._alpha)

    def set_accent(self, colour: str) -> None:
        tone = QColor(colour)
        if tone.isValid():
            self.accent = tone
            self.update()

    def show_text(self, text: str, anchor: QRect) -> None:
        text = " ".join((text or "").split())
        self.anchor = anchor
        if not text:
            self.clear()
            return
        self.text = text
        self._place()
        self.show()
        self.raise_()
        self._fade.to(1.0, design.ENTER)
        self.update()

    def clear(self) -> None:
        self.text = self.text if self.isVisible() else ""
        self._fade.to(0.0, design.EXIT)
        if not self.isVisible():
            self.hide()

    def follow(self, anchor: QRect) -> None:
        self.anchor = anchor
        if self.isVisible():
            self._place()

    def _place(self) -> None:
        metrics = QFontMetricsF(self._font)
        shown = metrics.elidedText(self.text, Qt.ElideRight, MAX_W - 34)
        width = int(metrics.horizontalAdvance(shown) + 34)
        height = int(metrics.height() + 12)
        screen = QGuiApplication.screenAt(self.anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x = self.anchor.center().x() - width // 2
        y = self.anchor.bottom() - self.below + 4
        if y + height > area.bottom():  # no room under her: over her head
            y = self.anchor.top() - height - 4
        x = max(area.left() + 4, min(x, area.right() - width - 4))
        y = max(area.top() + 4, y)
        other = self.avoid()
        if other is not None and other.isValid():  # the typing box stands there: over it, or under it
            edges = (other.left(), other.top(), other.right(), other.bottom())
            y = placement.step_aside((x, y, x + width - 1, y + height - 1), [edges],
                                     (area.left(), area.top() + 4, area.right(), area.bottom()))[1]
        self.setGeometry(x, y, width, height)
        self._shown = shown

    def _alpha(self, value) -> None:
        if not isValid(self):
            return  # the window is being destroyed (the program closes): nothing to fade
        self.opacity = float(value)
        if self.opacity <= 0.0 and self._fade.target == 0.0 and self.isVisible():
            self.hide()
            self.text = ""
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self.text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(max(0.0, min(1.0, self.opacity)))
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(box, box.height() / 2, box.height() / 2)
        p.fillPath(path, QColor(design.tinted(design.RAISED, self.accent.name())))
        p.setPen(QPen(QColor(design.tinted(design.EDGE, self.accent.name())), 1))
        p.drawPath(path)
        dot = QRectF(12, box.height() / 2 - 3, 6, 6)  # a small dot in her colour: she is busy
        p.setPen(Qt.NoPen)
        p.setBrush(self.accent)
        p.drawEllipse(dot)
        p.setPen(QColor(design.TEXT))
        p.setFont(self._font)
        p.drawText(box.adjusted(24, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft, getattr(self, "_shown", self.text))
        p.end()
