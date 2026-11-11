"""The speech bubble next to NORI: what she heard, what she is doing, what she said.

Appears only when there is something to read, then fades - the avatar stays
the interface, not a panel.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget
from .. import i18n

ACCENT = {
    "heard": QColor("#9fe8ff"),
    "partial": QColor("#9fe8ff"),
    "reply": QColor("#e9dcff"),
    "status": QColor("#d8ccf5"),
    "success": QColor("#8ff5c2"),
    "error": QColor("#ff9aae"),
    "diag": QColor("#ffd98a"),
}
LABEL = {"heard": "Ты", "partial": "Слышу...", "error": "Ошибка", "diag": "Проверка слуха"}  # the rest: her name
LABEL_EN = {"heard": "You", "partial": "Hearing...", "error": "Error", "diag": "Hearing check"}


class Bubble(QWidget):
    MAX_W = 320
    name = "Нори"  # the active drone's name, set by the application
    OWN = ("reply", "status")  # her own words: her name over them is in her colour

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                            | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.text = ""
        self.kind = "status"
        self.opacity = 0.0
        self.anchor = QRect()
        self._font = QFont("Segoe UI", 10)
        self._label_font = QFont("Segoe UI", 8, QFont.DemiBold)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self._fade_out)
        self._fade = QTimer(self, interval=30, timeout=self._fade_step)
        self._target = 0.0
        self.held = False  # while NORI talks the text stays up, however long the answer is
        self.accent: QColor | None = None  # the active drone's colour (set_accent); None: the neutral ones above

    def set_accent(self, color: str) -> None:
        tone = QColor(color)
        self.accent = tone if tone.isValid() else None
        self.update()

    def _tone(self) -> QColor:
        """The colour of the label and the rim. What she says herself carries her colour; what was heard, a success, an
        error and the hearing check keep theirs, because there the colour is the meaning."""
        if self.accent is not None and self.kind in self.OWN:
            return QColor(self.accent).lighter(118)  # lifted a little: a label of 8 pt on a dark panel
        return ACCENT.get(self.kind, ACCENT["status"])

    def hold(self, on: bool) -> None:
        """Keep the bubble up while she is speaking; when she stops, let it fade a few seconds later."""
        self.held = on
        if on:
            self._hide_timer.stop()
        elif self.isVisible() and self._target > 0:
            self._hide_timer.start(3000)

    def show_text(self, text: str, kind: str, anchor: QRect) -> None:
        self.text, self.kind, self.anchor = text.strip(), kind, anchor
        if not self.text:
            return
        self._layout()
        self._target = 1.0
        self._fade.start()
        self.show()
        self.raise_()
        seconds = 2.5 if kind == "partial" else min(14.0, 3.5 + len(self.text) / 18)
        if kind == "diag":
            seconds = max(seconds, 9.0)
        if self.held and kind in ("reply", "success", "error", "status"):
            self._hide_timer.stop()  # released by hold(False) when the speech ends
        else:
            self._hide_timer.start(int(seconds * 1000))
        self.update()

    def dismiss_listening(self) -> None:
        """Fade out the "Слушаю..." status and live-text bubbles once listening is over.

        Only those: any other message (a greeting, an answer, an error) was put up on purpose and
        keeps its own time, even when the state change that follows it reaches the screen later."""
        if self.isVisible() and (self.kind == "partial" or (self.kind == "status" and self.text.startswith(("Слушаю", "Listening")))):
            self._hide_timer.stop()
            self._fade_out()

    def reposition(self, anchor: QRect) -> None:
        self.anchor = anchor
        if self.isVisible():
            self._layout()

    def _layout(self) -> None:
        metrics = QFontMetrics(self._font)
        rect = metrics.boundingRect(QRect(0, 0, self.MAX_W - 28, 2000), Qt.TextWordWrap, self.text)
        w = max(120, min(self.MAX_W, rect.width() + 28))
        h = rect.height() + 40
        screen = QApplication.screenAt(self.anchor.center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        # Prefer the left of NORI; flip to the right near the screen edge.
        x = self.anchor.left() - w + 10
        if x < area.left() + 8:
            x = self.anchor.right() - 10
        y = self.anchor.top() + 10
        y = max(area.top() + 8, min(y, area.bottom() - h - 8))
        self.setGeometry(x, y, w, h)

    def _fade_out(self) -> None:
        self._target = 0.0
        self._fade.start()

    def _fade_step(self) -> None:
        self.opacity += (self._target - self.opacity) * 0.35
        if abs(self.opacity - self._target) < 0.02:
            self.opacity = self._target
            self._fade.stop()
            if self.opacity == 0.0:
                self.hide()
        self.setWindowOpacity(self.opacity)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)
        p.fillPath(path, QColor(16, 12, 28, 235))
        accent = self._tone()
        border = QColor(accent)
        border.setAlpha(120)
        p.setPen(QPen(border, 1.2))
        p.drawPath(path)
        p.setFont(self._label_font)
        p.setPen(accent)
        p.drawText(QRectF(14, 9, rect.width() - 20, 16), Qt.AlignLeft, (LABEL_EN if i18n.en() else LABEL).get(self.kind, self.name))
        p.setFont(self._font)
        p.setPen(QColor("#f1ecff") if self.kind != "partial" else QColor("#b9b2cc"))
        p.drawText(QRectF(14, 26, rect.width() - 24, rect.height() - 30), Qt.TextWordWrap, self.text)
        p.end()
