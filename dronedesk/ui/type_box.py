"""The typing box (the user's wish of 25.12.2026): the chat's keys bring up a small field by her. What you type goes to
her the way a spoken command does, and her answer comes in her own speech bubble, attached to her, not in a chat window
(the whole chat, docs/V3_PLAN.md Part B, is still there: the tray menu's «История чата…»).

It stands under her desk when there is room, else over her head (placement.type_spot), never over the player; her
bubble and the status line step aside from it. Enter sends and leaves it open for the next words; Esc clears it and
closes it; a click elsewhere closes it and keeps what was typed for the next time. Up and Down bring back what was sent.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QPushButton, QWidget

from ..i18n import T
from . import design, placement
from .chrome import glyph_icon
from .utility_motion import Track

W, H = 320, 46  # logical pixels; Qt scales them for the screen
KEPT = 20  # lines sent, for Up and Down


class TypeBox(QWidget):
    send = Signal(str)  # the user's words, to the assistant (the same path as a spoken command)
    closed = Signal()

    def __init__(self, accent: str = design.ACCENT) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(T("Написать команду", "Type a command"))
        self.setFixedSize(W, H)
        self.anchor, self.below = QRect(), 0  # her window, and the room under her desk inside it (a tail)
        self.avoid: list[QRect] = []  # what it must not cover (the player)
        self._was_active = False  # a click elsewhere closes it only once it really had the keyboard
        self._sent: list[str] = []
        self._back = 0  # how far back Up has gone in what was sent; 0: the line being typed
        self._draft = ""

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 6, 6, 6)
        row.setSpacing(6)
        self.input = QLineEdit()
        self.input.setObjectName("input")
        self.input.setMaxLength(2000)
        self.input.setAccessibleName(T("Сообщение", "Message"))
        self.input.returnPressed.connect(self._send)
        self.input.installEventFilter(self)
        row.addWidget(self.input, 1)
        self.send_button = QPushButton()
        self.send_button.setObjectName("send")
        self.send_button.setFixedSize(34, 32)
        self.send_button.setCursor(Qt.PointingHandCursor)
        self.send_button.setFocusPolicy(Qt.NoFocus)
        self.send_button.setToolTip(T("Отправить (Enter)", "Send (Enter)"))
        self.send_button.setAccessibleName(T("Отправить", "Send"))
        self.send_button.clicked.connect(self._send)
        self.send_button.setEnabled(False)
        row.addWidget(self.send_button)
        self.input.textChanged.connect(lambda text: self.send_button.setEnabled(bool(text.strip())))
        self._fade = Track(self, 1.0, self.setWindowOpacity)
        self.look = None
        self.restyle(accent)
        self.set_name("")

    # ------------------------------------------------------------ her colour and name

    def restyle(self, accent: str) -> None:
        """Her colour: the greys move to her hue (the same as her bubble's), the frame and the send button are hers."""
        from .chat import Look

        look = self.look = Look(accent)
        self.setStyleSheet(f"""
            QLineEdit#input {{ background: transparent; color: {look.text}; border: none; padding: 4px 0;
                               font-family: 'Segoe UI'; font-size: {design.FONT_BODY}pt;
                               selection-background-color: {look.ink}; selection-color: #ffffff; }}
            QPushButton#send {{ background: {look.fill}; border: none; border-radius: 9px; }}
            QPushButton#send:disabled {{ background: {look.button}; }}
        """)
        palette = self.input.palette()
        palette.setColor(QPalette.PlaceholderText, QColor(look.dim))
        self.input.setPalette(palette)
        self.send_button.setIcon(glyph_icon("send", look.fill_text, 16))
        self.update()

    def set_name(self, name: str) -> None:
        self.input.setPlaceholderText(T(f"Напиши {name}…", f"Write to {name}…") if name else T("Напиши ей…", "Write to her…"))

    # ------------------------------------------------------------ where it stands

    def open_by(self, her: QRect, below: int = 0, avoid: list[QRect] | None = None, words: str = "") -> None:
        """Up by her (`her`: her window; `below`: the room under her desk) with the keyboard, `words` ready in it."""
        self.anchor, self.below, self.avoid = QRect(her), below, list(avoid or [])
        if words:
            self.input.setText(words)
            self.input.setCursorPosition(len(words))
        self._place()
        self._was_active = False
        if not self.isVisible():
            self._fade.snap(0.0)
            self.show()
            self._fade.to(1.0, design.ENTER)
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def follow(self, her: QRect, below: int = 0, avoid: list[QRect] | None = None) -> None:
        """She moved, changed size or the player came: it goes with her."""
        self.anchor, self.below, self.avoid = QRect(her), below, list(avoid or [])
        if self.isVisible():
            self._place()

    def _place(self) -> None:
        screen = QGuiApplication.screenAt(self.anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry().adjusted(4, 4, -4, -4)
        edges = lambda r: (r.left(), r.top(), r.right(), r.bottom())  # noqa: E731
        x, y = placement.type_spot(edges(self.anchor), (self.width(), self.height()), edges(area), self.below,
                                   [edges(r) for r in self.avoid if r.isValid()])
        self.move(x, y)

    def close_box(self, keep: bool = True) -> None:
        """Esc: what was typed goes. A click elsewhere or the keys again: it stays for the next time."""
        if not keep:
            self.input.clear()
        self._back = 0
        if self.isVisible():
            self.hide()
            self.closed.emit()

    # ------------------------------------------------------------ typing

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self._sent = [line for line in self._sent if line != text][-(KEPT - 1):] + [text]
        self._back = 0
        self.input.clear()
        self.send.emit(text)

    def _recall(self, step: int) -> None:
        """Up: what was sent before, the newest first; Down: back towards the line being typed."""
        if self._back == 0:
            self._draft = self.input.text()
        self._back = max(0, min(len(self._sent), self._back + step))
        text = self._sent[-self._back] if self._back else self._draft
        self.input.setText(text)
        self.input.setCursorPosition(len(text))

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.input:
            if event.type() == QEvent.KeyPress:
                key = event.key()
                if key == Qt.Key_Escape:
                    self.close_box(keep=False)
                    return True
                if key in (Qt.Key_Up, Qt.Key_Down) and self._sent:
                    self._recall(1 if key == Qt.Key_Up else -1)
                    return True
            elif event.type() in (QEvent.FocusIn, QEvent.FocusOut):
                self.update()  # the frame is in her colour while it has the keyboard
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close_box(keep=False)
            return
        super().keyPressEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802
        if event.type() == QEvent.ActivationChange:
            if self.isActiveWindow():
                self._was_active = True
            elif self._was_active and self.isVisible():
                self.close_box(keep=True)  # a click elsewhere: back to work; what was typed waits for the next time
        super().changeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        path = QPainterPath()
        path.addRoundedRect(rect, design.RADIUS_LG, design.RADIUS_LG)
        p.fillPath(path, QColor(self.look.field))
        focused = self.input.hasFocus()
        p.setPen(QPen(QColor(self.look.ink if focused else self.look.edge), 1.5 if focused else 1.0))
        p.drawPath(path)
        p.end()
