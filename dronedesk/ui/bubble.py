"""The speech bubble next to DroneDesk: what she heard, what she is doing, what she said.

Appears only when there is something to read, then fades - the avatar stays
the interface, not a panel.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QTextLayout, QTextOption, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget
from ..i18n import T
from . import design, placement
from .utility_motion import Track

ACCENT = {
    "heard": QColor(design.tinted(design.TEXT)), "partial": QColor(design.tinted(design.DIM)),
    "reply": QColor(design.tinted(design.TEXT)), "status": QColor(design.tinted(design.DIM)),
    "success": QColor(design.OK), "error": QColor(design.DANGER), "diag": QColor(design.WARN),
}


class Bubble(QWidget):
    MAX_W = 320
    name = "Нори"  # the active drone's name, set by the application
    OWN = ("reply", "status")  # her own words: her name over them is in her colour

    def __init__(self) -> None:
        super().__init__(None)
        # Not click-through any more (docs/V3_PLAN.md Part B): a click on what she said opens the typing box, to answer
        # her. It never takes the keyboard: a bubble showing up must not steal what the user is typing elsewhere.
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint
                            | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.text = ""
        self.kind = "status"
        self.opacity = 0.0
        self.anchor = QRect()
        # () -> what else stands there, not to be covered (the player, the typing box): a QRect, a list of them, or None
        self.beside = lambda: None
        self._font = QFont("Segoe UI", design.FONT_BODY)
        self._label_font = QFont("Segoe UI", design.FONT_NOTE, QFont.DemiBold)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self._advance)
        self._fade = Track(self, 0.0, self._alpha)
        self._resize = Track(self, 1.0, self._resize_step)
        self._ink = Track(self, 1.0, lambda _: self.update())
        self._layouts = []
        self._lines = []
        self._page = 0
        self._per_page = 1
        self._start_rect = self._end_rect = QRect()
        self._leading = QFontMetricsF(self._font).lineSpacing()
        self._target = 0.0
        self.held = False  # while DroneDesk talks the text stays up, however long the answer is
        self.on_click = None  # () -> None: the application opens the typing box
        self.setCursor(Qt.PointingHandCursor)
        self.accent: QColor | None = None  # the active drone's colour (set_accent); None: the neutral ones above

    def set_accent(self, color: str) -> None:
        tone = QColor(color)
        self.accent = tone if tone.isValid() else None
        self.update()

    def _tone(self) -> QColor:
        """The colour of the label and the rim. What she says herself carries her colour; what was heard, a success, an
        error and the hearing check keep theirs, because there the colour is the meaning."""
        if self.accent is not None and self.kind in self.OWN:
            from .dialogs import ink_of
            return QColor(ink_of(QColor(self.accent).name()))  # darkened: a label of 8 pt on a grey panel
        return ACCENT.get(self.kind, ACCENT["status"])

    def hold(self, on: bool) -> None:
        """Keep the bubble up while she is speaking; when she stops, let it fade a few seconds later."""
        self.held = on
        if self.isVisible() and self._target > 0:
            self._schedule()

    def show_text(self, text: str, kind: str, anchor: QRect) -> None:
        text = text.strip()
        if not text:
            return
        new_message = text != self.text or kind != self.kind
        changed_kind = kind != self.kind
        self.text, self.kind, self.anchor = text, kind, anchor
        if new_message:
            self._page = 0
        self._layout()
        self._target = 1.0
        self.show()
        self.raise_()
        self._fade.to(1.0, 170)
        if changed_kind:
            self._ink.snap(0.6)
            self._ink.to(1.0, 150)
        self.setAccessibleName(self._label())
        self.setAccessibleDescription(text)
        self._schedule()
        self.update()

    def _label(self) -> str:
        return {
            "heard": T("Вы", "You"), "partial": T("Слышу…", "Listening…"),
            "error": T("Ошибка", "Error"), "diag": T("Проверка слуха", "Hearing check"),
            "success": T("Готово", "Done"),
        }.get(self.kind, self.name)

    def _schedule(self) -> None:
        last = (self._page + 1) * self._per_page >= len(self._lines)
        if last and self.held and self.kind in ("reply", "success", "error", "status"):
            self._hide_timer.stop()
            return
        lines = self._lines[self._page * self._per_page : (self._page + 1) * self._per_page]
        letters = sum(line.textLength() for line in lines)
        seconds = 2.5 if self.kind == "partial" else min(20, 3.5 + letters / 18)
        self._hide_timer.start(int(1000 * max(9 if self.kind == "diag" else 0, seconds)))

    def _advance(self):
        if (self._page + 1) * self._per_page >= len(self._lines):
            self._fade_out()
            return
        self._page += 1
        self._ink.snap(0.6)
        self._ink.to(1.0, 140)
        self.update()
        self._schedule()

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
        screen = QApplication.screenAt(self.anchor.center()) or QApplication.primaryScreen()
        area = screen.availableGeometry().adjusted(6, 6, -6, -6)
        pad = design.SPACE_MD
        max_width = max(40, min(self.MAX_W, area.width()) - 2 * pad)
        self._lines.clear()
        self._layouts.clear()
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        widest = QFontMetricsF(self._label_font).horizontalAdvance(self._label()) + 42
        for paragraph in self.text.splitlines():
            layout = QTextLayout(paragraph or " ", self._font)
            layout.setTextOption(option)
            layout.beginLayout()
            while True:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(max_width)
                widest = max(widest, line.naturalTextWidth())
                self._lines.append(line)
            layout.endLayout()
            self._layouts.append(layout)
        header = self._header_height()
        self._per_page = max(1, min(10, int((area.height() - header - pad) / self._leading)))
        self._page = min(self._page, max(0, (len(self._lines) - 1) // self._per_page))
        w = min(area.width(), max(132, math.ceil(min(widest, max_width)) + 2 * pad))
        h = min(area.height(), math.ceil(min(len(self._lines), self._per_page) * self._leading) + header + pad)
        x = self.anchor.left() - w + 10
        if x < area.left():
            x = self.anchor.right() - 10
        x = max(area.left(), min(x, area.right() - w + 1))
        y = max(area.top(), min(self.anchor.top() + 10, area.bottom() - h + 1))
        target = QRect(x, y, w, h)
        others = self.beside()
        others = [r for r in (others if isinstance(others, (list, tuple)) else [others]) if r is not None and r.isValid()]
        if others:  # up or down, as little as it takes, clear of all of them
            edges = lambda r: (r.left(), r.top(), r.right(), r.bottom())  # noqa: E731
            target.moveTop(placement.step_aside(edges(target), [edges(r) for r in others], edges(area))[1])
        if not self.isVisible():
            self._end_rect = target
            self.setGeometry(target)
        elif target != self._end_rect:
            self._start_rect, self._end_rect = self.geometry(), target
            self._resize.snap(0.0)
            self._resize.to(1.0, 160, movement=True)

    def _header_height(self):
        return math.ceil(QFontMetricsF(self._label_font).height()) + design.SPACE_LG

    def _resize_step(self, value):
        if not self._end_rect.isNull():
            self.setGeometry(QRect(*(round(a + (b - a) * value) for a, b in
                                     zip(self._start_rect.getRect(), self._end_rect.getRect()))))

    def _alpha(self, opacity):
        self.opacity = opacity
        self.setWindowOpacity(opacity)
        if opacity == 0.0 and self._target == 0.0:
            self.hide()

    def _fade_out(self):
        self._target = 0.0
        self._fade.to(0.0, 110)

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton and self.on_click is not None and self.opacity > 0.2:
            self.on_click()
            return
        super().mousePressEvent(event)

    def hideEvent(self, event):
        self._hide_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect, design.RADIUS_MD, design.RADIUS_MD)
        p.fillPath(path, QColor(design.tinted(design.SURFACE)))
        p.setPen(QPen(QColor(design.tinted(design.EDGE)), 1))
        p.drawPath(path)
        pad = design.SPACE_MD
        accent = self._tone()
        p.setFont(self._label_font)
        p.setPen(accent)
        top = QRectF(pad, design.SPACE_SM, self.width() - 2 * pad, self._header_height() - design.SPACE_SM)
        p.drawText(top, Qt.AlignLeft | Qt.AlignTop, self._label())
        total = math.ceil(len(self._lines) / self._per_page)
        if total > 1:
            p.setPen(QColor(design.tinted(design.DIM)))
            p.drawText(top, Qt.AlignRight | Qt.AlignTop, f"{self._page + 1}/{total}")
        p.setClipPath(path)
        p.setOpacity(self._ink.value)
        p.setPen(QColor(design.DIM if self.kind == "partial" else design.TEXT))
        for i, line in enumerate(self._lines[self._page * self._per_page : (self._page + 1) * self._per_page]):
            line.draw(p, QPointF(pad, self._header_height() + i * self._leading))
        p.end()
