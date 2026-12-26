"""The chat beside the drone (docs/V3_PLAN.md, Part B): what you typed or said on the right, her answers on the left in her
colour family, her name and mood on top. It belongs to her: it opens next to the avatar (never over her or the player),
wears the same grey that follows her colour, and closes with Esc.

Honest typing: an answer of the language model grows as its words really arrive (the caret blinks while it is being
written); her own recorded lines are revealed quickly (at most REVEAL_MAX_S); a command's result line is there at once.
The history is the application's `ChatLog` (dronedesk/chat_log.py); this window only shows it.
"""

from __future__ import annotations

import html
import math
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..i18n import T
from . import design, placement
from .chrome import glyph_icon

W, H = 384, 540  # logical pixels; Qt scales them for the screen
SHOWN_AT_FIRST = 120  # messages built when the chat opens; the older ones come with "Earlier"
REVEAL_MAX_S = 0.4  # her recorded lines appear in at most this long (V3: under 0.5 s); the model's answers as they come
REVEAL_STEP_MS = 16
REVEALED = ("reply", "status", "question")  # her own lines; a command's result ("success", "error") is shown at once
CARET = "\u258d"  # ▍


def mix(a: str, b: str, amount: float) -> str:
    ca, cb = QColor(a), QColor(b)
    return QColor(round(ca.red() + (cb.red() - ca.red()) * amount), round(ca.green() + (cb.green() - ca.green()) * amount),
                  round(ca.blue() + (cb.blue() - ca.blue()) * amount)).name()


class Look:
    """The chat's colours for one drone: the window's greys moved to her hue (design.tinted), her bubbles a step towards
    her colour, her name and the focus in her ink (dialogs.ink_of: dark enough to read on the grey)."""

    def __init__(self, accent: str) -> None:
        from .dialogs import ink_of
        from .widgets import filled

        accent = accent if QColor(accent).isValid() else design.ACCENT
        tint = lambda colour: design.tinted(colour, accent)  # noqa: E731
        self.accent = accent
        self.ground, self.rim, self.field, self.edge = tint(design.BG), tint(design.EDGE_SOFT), tint(design.SURFACE), tint(design.EDGE)
        self.mine = tint(design.RAISED)
        self.hers = mix(tint(design.SURFACE), accent, 0.16)
        self.text, self.dim = design.TEXT, tint(design.DIM)
        self.ink = ink_of(accent)
        self.button, self.button_hover, self.button_edge = tint(design.BUTTON), tint(design.BUTTON_HOVER), tint(design.BUTTON_EDGE)
        self.fill, self.fill_text = filled(accent)

    def sheet(self) -> str:
        return f"""
        QLabel {{ color: {self.text}; font-family: 'Segoe UI'; font-size: {design.FONT_BODY}pt; }}
        QLabel#name {{ color: {self.ink}; font-size: 11pt; font-weight: 600; }}
        QLabel#mood, QLabel#hint {{ color: {self.dim}; font-size: {design.FONT_NOTE}pt; }}
        QLabel#who {{ color: {self.ink}; font-size: {design.FONT_NOTE}pt; font-weight: 600; }}
        QLabel#pinned {{ color: {self.text}; font-size: {design.FONT_NOTE}pt; }}
        QFrame#mine {{ background: {self.mine}; border: 1px solid {self.rim}; border-radius: 12px; }}
        QFrame#hers {{ background: {self.hers}; border: 1px solid {self.rim}; border-radius: 12px; }}
        QFrame#hers[kind="error"] {{ border: 1px solid {design.DANGER}; }}
        QFrame#pins {{ background: {self.field}; border: 1px solid {self.rim}; border-radius: 8px; }}
        QToolButton#act {{ color: {self.dim}; background: transparent; border: none; padding: 1px 3px; font-size: {design.FONT_NOTE}pt; }}
        QToolButton#act:hover {{ color: {self.ink}; }}
        QToolButton#act:disabled {{ color: {self.button_edge}; }}
        QToolButton#head {{ color: {self.dim}; background: transparent; border: none; border-radius: 6px; padding: 4px; }}
        QToolButton#head:hover {{ background: {self.button_hover}; color: {self.text}; }}
        QToolButton#head[armed="true"] {{ color: {design.DANGER}; font-weight: 600; }}
        QPushButton#chip {{ background: {self.button}; color: {self.text}; border: 1px solid {self.ink}; border-radius: 13px;
                            padding: 4px 12px; font-family: 'Segoe UI'; font-size: {design.FONT_BODY}pt; }}
        QPushButton#chip:hover {{ background: {self.button_hover}; }}
        QPushButton#earlier {{ background: transparent; color: {self.ink}; border: none; font-size: {design.FONT_NOTE}pt; }}
        QLineEdit#input {{ background: {self.field}; color: {self.text}; border: 1px solid {self.edge}; border-radius: 10px;
                           padding: 7px 10px; font-family: 'Segoe UI'; font-size: {design.FONT_BODY}pt;
                           selection-background-color: {self.ink}; selection-color: #ffffff; }}
        QLineEdit#input:focus {{ border: 1px solid {self.ink}; }}
        QPushButton#send {{ background: {self.fill}; color: {self.fill_text}; border: none; border-radius: 10px; }}
        QPushButton#send:disabled {{ background: {self.button}; }}
        QListWidget#suggest {{ background: {self.field}; color: {self.text}; border: 1px solid {self.edge}; border-radius: 10px;
                               padding: 3px; font-family: 'Segoe UI'; font-size: {design.FONT_BODY}pt; outline: none; }}
        QListWidget#suggest::item {{ padding: 4px 8px; border-radius: 6px; }}
        QListWidget#suggest::item:selected, QListWidget#suggest::item:hover {{ background: {self.mine}; color: {self.text}; }}
        QScrollArea {{ background: transparent; border: none; }}
        QWidget#messages {{ background: transparent; }}
        QScrollBar:vertical {{ width: 8px; background: transparent; margin: 2px; }}
        QScrollBar::handle:vertical {{ background: {self.button_edge}; border-radius: 3px; min-height: 28px; }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
        """


def _html(text: str, caret: str = "") -> str:
    body = html.escape(text).replace("\n", "<br>")
    return body + (f'<span style="color:{caret}">{CARET}</span>' if caret else "")


class _Bubble(QWidget):
    """One message. Hers has her name over it (the first of a run) and, under it, copy / say it again / pin."""

    def __init__(self, panel: "ChatPanel", message: dict, named: bool, width: int) -> None:
        super().__init__()
        self.panel, self.message = panel, message
        self.mine = message["who"] == "me"
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        if not self.mine and named:
            who = QLabel(panel.name_of(message.get("drone", "")))
            who.setObjectName("who")
            who.setContentsMargins(6, 0, 0, 0)
            outer.addWidget(who)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("mine" if self.mine else "hers")
        self.frame.setProperty("kind", message.get("kind", ""))
        inner = QVBoxLayout(self.frame)
        inner.setContentsMargins(11, 7, 11, 8)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)
        inner.addWidget(self.label)
        self.set_width(width)
        if self.mine:
            row.addStretch(1)
            row.addWidget(self.frame)
        else:
            row.addWidget(self.frame)
            row.addStretch(1)
        outer.addLayout(row)
        self.actions: QWidget | None = None
        if not self.mine:
            self.actions = QWidget()
            line = QHBoxLayout(self.actions)
            line.setContentsMargins(4, 0, 0, 0)
            line.setSpacing(2)
            self.copy = self._act("copy", T("Копировать", "Copy"), lambda: panel.copy_text(self.message["text"]))
            self.again = self._act("volume", T("Сказать ещё раз", "Say it again"), lambda: panel.say_again.emit(self.message["text"]))
            self.pin = self._act("pin", T("Закрепить", "Pin"), self._toggle_pin)
            for button in (self.copy, self.again, self.pin):
                line.addWidget(button)
            line.addStretch(1)
            outer.addWidget(self.actions)
        self._hovered = False  # her buttons show under the newest answer, and under any other while the mouse is on it
        self._shown = -1  # how much of the text is revealed; -1: all of it
        self._reveal = QTimer(self, interval=REVEAL_STEP_MS, timeout=self._reveal_step)
        self.refresh()

    def _act(self, glyph: str, words: str, run: Callable[[], None]) -> QToolButton:
        button = QToolButton()
        button.setObjectName("act")
        button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        button.setIcon(glyph_icon(glyph, self.panel.look.dim, 12))
        button.setText(words)
        button.setToolTip(words)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(run)
        return button

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if self.actions is not None and not self.message.get("streaming"):
            self.actions.setVisible(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        if self.actions is not None:
            self.actions.setVisible(self.panel.is_newest_hers(self) and not self.message.get("streaming"))
        super().leaveEvent(event)

    def _toggle_pin(self) -> None:
        self.panel.pin.emit(self.message["id"], not self.message.get("pinned"))

    def set_width(self, width: int) -> None:
        self.frame.setMaximumWidth(width)
        self.label.setMaximumWidth(width - 24)

    def refresh(self) -> None:
        text = self.message["text"]
        streaming = bool(self.message.get("streaming"))
        if self._shown >= 0:
            text = text[: self._shown]
        caret = self.panel.caret_colour() if streaming else ""
        self.label.setText(_html(text, caret))
        # A wrapped label asks for little width and a short question came out three words wide: it gets the width of
        # its longest line, up to the bubble's limit.
        metrics = self.label.fontMetrics()
        whole = self.message["text"] + (CARET if streaming else "")
        natural = max((metrics.horizontalAdvance(line) for line in whole.split("\n")), default=0) + 6
        self.label.setMinimumWidth(min(natural, self.label.maximumWidth()))
        if self.actions is not None:
            self.actions.setVisible(not streaming and bool(self.message["text"]) and (self._hovered or self.panel.is_newest_hers(self)))
            self.again.setEnabled(self.panel.can_say())
            self.pin.setText(T("Открепить", "Unpin") if self.message.get("pinned") else T("Закрепить", "Pin"))
        self.frame.setProperty("kind", self.message.get("kind", ""))
        self.frame.style().unpolish(self.frame)
        self.frame.style().polish(self.frame)

    def reveal(self) -> None:
        """Her recorded line appears quickly, never slower than REVEAL_MAX_S, never word by word like a fake typist."""
        length = len(self.message["text"])
        if length <= 1:
            return
        self._step = max(1, math.ceil(length / max(1, int(REVEAL_MAX_S * 1000 / REVEAL_STEP_MS))))
        self._shown = 0
        self._reveal.start()
        self.refresh()

    def _reveal_step(self) -> None:
        before = self._shown
        self._shown = min(len(self.message["text"]), self._shown + self._step)
        self.panel.talking.emit(self._shown - before)
        if self._shown >= len(self.message["text"]):
            self._shown = -1
            self._reveal.stop()
        self.refresh()


class ChatPanel(QWidget):
    send = Signal(str)  # the user's words, to `assistant.submit` (the same path as a spoken command)
    chip = Signal(dict)  # a reply chip: {"label", "say"} or {"label", "call": {"tool", "params"}}
    say_again = Signal(str)
    pin = Signal(int, bool)
    attach = Signal(str)  # a file chosen with the paper clip (Part D)
    cleared = Signal()
    talking = Signal(int)  # characters that just appeared: her mouth moves with them when she does not speak
    closed = Signal()

    def __init__(self, log, suggest: Callable[[str], list] = lambda typed: [], can_say: Callable[[], bool] = lambda: False,
                 name_of: Callable[[str], str] = lambda drone: "", accent: str = design.ACCENT) -> None:
        super().__init__(None)
        self.log = log
        self.suggest = suggest
        self.can_say = can_say
        self.name_of = name_of
        self.look = Look(accent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle(T("Чат", "Chat"))
        self.resize(W, H)
        self._bubbles: dict[int, _Bubble] = {}
        self._first_shown = 0  # index in log.messages of the oldest message on screen
        self._drag: QPoint | None = None
        self._picked = False  # a suggestion chosen with the arrows: Enter takes it instead of sending
        self._caret_on = True
        self._caret = QTimer(self, interval=530, timeout=self._blink)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)
        root.addLayout(self._header())
        self.pins = QFrame()
        self.pins.setObjectName("pins")
        self.pins_layout = QVBoxLayout(self.pins)
        self.pins_layout.setContentsMargins(8, 5, 8, 5)
        self.pins_layout.setSpacing(2)
        self.pins.hide()
        root.addWidget(self.pins)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        holder = QWidget()
        holder.setObjectName("messages")
        self.list = QVBoxLayout(holder)
        self.list.setContentsMargins(0, 0, 4, 0)
        self.list.setSpacing(8)
        self.earlier = QPushButton(T("Показать раньше", "Show earlier"))
        self.earlier.setObjectName("earlier")
        self.earlier.setCursor(Qt.PointingHandCursor)
        self.earlier.clicked.connect(self._show_earlier)
        self.list.addWidget(self.earlier, 0, Qt.AlignHCenter)
        self.empty = QLabel(T("Напиши ей что-нибудь: команду или вопрос.", "Write anything: a command or a question."))
        self.empty.setObjectName("hint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.list.addStretch(1)
        self.list.addWidget(self.empty)
        self.scroll.setWidget(holder)
        root.addWidget(self.scroll, 1)

        self.chips = QWidget()
        self.chips_row = QHBoxLayout(self.chips)
        self.chips_row.setContentsMargins(0, 0, 0, 0)
        self.chips_row.setSpacing(6)
        self.chips.hide()
        root.addWidget(self.chips)

        self.suggestions = QListWidget()
        self.suggestions.setObjectName("suggest")
        self.suggestions.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.suggestions.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.suggestions.setFocusPolicy(Qt.NoFocus)
        self.suggestions.itemClicked.connect(lambda item: self._accept(item))
        self.suggestions.hide()
        root.addWidget(self.suggestions)

        line = QHBoxLayout()
        line.setSpacing(6)
        self.attach_button = QToolButton()
        self.attach_button.setObjectName("head")
        self.attach_button.setIcon(glyph_icon("attach", self.look.dim, 16))
        self.attach_button.setToolTip(T("Приложить файл: она перескажет его локальной моделью", "Attach a file: she sums it up with the local model"))
        self.attach_button.setCursor(Qt.PointingHandCursor)
        self.attach_button.clicked.connect(self._choose_file)
        line.addWidget(self.attach_button)
        self.input = QLineEdit()
        self.input.setObjectName("input")
        self.input.setMaxLength(2000)
        self.input.setAccessibleName(T("Сообщение", "Message"))
        self.input.textChanged.connect(self._typed)
        self.input.returnPressed.connect(self._enter)
        self.input.installEventFilter(self)
        line.addWidget(self.input, 1)
        self.send_button = QPushButton()
        self.send_button.setObjectName("send")
        self.send_button.setFixedSize(38, 34)
        self.send_button.setCursor(Qt.PointingHandCursor)
        self.send_button.setToolTip(T("Отправить (Enter)", "Send (Enter)"))
        self.send_button.setAccessibleName(T("Отправить", "Send"))
        self.send_button.clicked.connect(self._send)
        line.addWidget(self.send_button)
        root.addLayout(line)

        self.restyle(accent)
        self.rebuild()

    # ------------------------------------------------------------ parts

    def _header(self) -> QHBoxLayout:
        head = QHBoxLayout()
        head.setSpacing(6)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.name = QLabel("")
        self.name.setObjectName("name")
        self.mood = QLabel("")
        self.mood.setObjectName("mood")
        texts.addWidget(self.name)
        texts.addWidget(self.mood)
        head.addLayout(texts)
        head.addStretch(1)
        self.clear_button = QToolButton()
        self.clear_button.setObjectName("head")
        self.clear_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.clear_button.setText(T("Очистить", "Clear"))
        self.clear_button.setToolTip(T("Очистить чат (вся история)", "Clear the chat (the whole history)"))
        self.clear_button.setCursor(Qt.PointingHandCursor)
        self.clear_button.clicked.connect(self._clear_clicked)
        self._disarm = QTimer(self, singleShot=True, interval=3000, timeout=lambda: self._arm(False))
        head.addWidget(self.clear_button)
        self.close_button = QToolButton()
        self.close_button.setObjectName("head")
        self.close_button.setToolTip(T("Закрыть (Esc)", "Close (Esc)"))
        self.close_button.setCursor(Qt.PointingHandCursor)
        self.close_button.clicked.connect(self.close_chat)
        head.addWidget(self.close_button)
        return head

    def restyle(self, accent: str) -> None:
        """Her colour (a drone switch): every grey moves to her hue, her ink and her bubbles follow."""
        self.look = Look(accent)
        self.setStyleSheet(self.look.sheet())
        self.clear_button.setIcon(glyph_icon("delete", self.look.dim, 14))
        self.close_button.setIcon(glyph_icon("close", self.look.dim, 14))
        self.attach_button.setIcon(glyph_icon("attach", self.look.dim, 16))
        self.send_button.setIcon(glyph_icon("send", self.look.fill_text, 16))
        for bubble in self._bubbles.values():
            bubble.refresh()
        self.update()

    def set_drone(self, name: str, accent: str, mood: str = "") -> None:
        self.name.setText(name)
        self.mood.setText(mood)
        self.mood.setVisible(bool(mood))
        self.input.setPlaceholderText(T(f"Напиши {name}…", f"Write to {name}…") if name else T("Напиши…", "Write…"))
        if accent != self.look.accent:
            self.restyle(accent)

    def is_newest_hers(self, bubble: "_Bubble") -> bool:
        for message in reversed(self.log.messages):
            if message["who"] == "her":
                return message["id"] == bubble.message["id"]
        return False

    def caret_colour(self) -> str:
        """Her ink, fading towards her bubble and back: a soft blink, not a hard one."""
        return self.look.ink if self._caret_on else mix(self.look.hers, self.look.ink, 0.3)

    def _blink(self) -> None:
        self._caret_on = not self._caret_on
        streaming = [b for b in self._bubbles.values() if b.message.get("streaming")]
        for bubble in streaming:
            bubble.refresh()
        if not streaming:
            self._caret.stop()

    # ------------------------------------------------------------ messages

    def _width(self) -> int:
        return max(160, int((self.width() - 24 - 12) * 0.84))

    def _named(self, index: int) -> bool:
        """Her name over her message: the first of a run of hers, or the first after a drone switch."""
        if index <= 0:
            return True
        here, before = self.log.messages[index], self.log.messages[index - 1]
        return before["who"] != "her" or before.get("drone") != here.get("drone")

    def rebuild(self) -> None:
        for bubble in list(self._bubbles.values()):
            self.list.removeWidget(bubble)
            bubble.deleteLater()
        self._bubbles.clear()
        self._first_shown = max(0, len(self.log.messages) - SHOWN_AT_FIRST)
        for index in range(self._first_shown, len(self.log.messages)):
            self._append(index)
        self._after_change()
        QTimer.singleShot(0, self.scroll_to_end)

    def _append(self, index: int, at: int | None = None) -> _Bubble:
        message = self.log.messages[index]
        bubble = _Bubble(self, message, self._named(index), self._width())
        self._bubbles[message["id"]] = bubble
        position = self.list.count() - 1 if at is None else at  # before the empty-chat hint at the end
        self.list.insertWidget(position, bubble)
        return bubble

    def _show_earlier(self) -> None:
        start = max(0, self._first_shown - SHOWN_AT_FIRST)
        bar = self.scroll.verticalScrollBar()
        from_bottom = bar.maximum() - bar.value()
        for offset, index in enumerate(range(start, self._first_shown)):
            self._append(index, at=2 + offset)  # after the button and the stretch
        self._first_shown = start
        self._after_change()
        QTimer.singleShot(0, lambda: bar.setValue(bar.maximum() - from_bottom))

    def on_change(self, what: str, message: dict | None) -> None:
        """The ChatLog changed (on the GUI thread)."""
        if what == "clear":
            self.rebuild()
            return
        if message is None:
            return
        bubble = self._bubbles.get(message["id"])
        if what == "remove":
            if bubble is not None:
                self.list.removeWidget(bubble)
                bubble.deleteLater()
                del self._bubbles[message["id"]]
        elif what == "add":
            near_end = self._near_end()
            index = next((i for i in range(len(self.log.messages) - 1, -1, -1) if self.log.messages[i]["id"] == message["id"]), None)
            if index is None:
                return
            bubble = self._append(index)
            if message["who"] == "her":
                for other in self._bubbles.values():
                    if other is not bubble and other.actions is not None and not other._hovered:
                        other.actions.setVisible(False)
            if message["who"] == "her" and message.get("kind") in REVEALED and not message.get("streaming") and self.isVisible():
                bubble.reveal()
            elif message["who"] == "her" and not message.get("streaming"):
                self.talking.emit(len(message["text"]))
            if message.get("streaming"):
                self._caret.start()
            if near_end or message["who"] == "me":
                QTimer.singleShot(0, self.scroll_to_end)
        elif bubble is not None:
            if message.get("streaming"):
                self.talking.emit(1)
            bubble.refresh()
            if self._near_end(slack=160):
                QTimer.singleShot(0, self.scroll_to_end)
        self._after_change()

    def _after_change(self) -> None:
        self.empty.setVisible(not self.log.messages)
        self.earlier.setVisible(self._first_shown > 0)
        self._fill_chips()
        self._fill_pins()

    def _near_end(self, slack: int = 60) -> bool:
        bar = self.scroll.verticalScrollBar()
        return bar.maximum() - bar.value() <= slack

    def scroll_to_end(self) -> None:
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _fill_chips(self) -> None:
        while self.chips_row.count():
            item = self.chips_row.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        chips = self.log.last_chips()
        for chip in chips[:4]:
            button = QPushButton(str(chip.get("label", "")))
            button.setObjectName("chip")
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, c=dict(chip): self.chip.emit(c))
            self.chips_row.addWidget(button)
        self.chips_row.addStretch(1)
        self.chips.setVisible(bool(chips))

    def _fill_pins(self) -> None:
        while self.pins_layout.count():
            item = self.pins_layout.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        pinned = self.log.pinned()[-3:]
        for message in pinned:
            row = QPushButton(("\u2022 " + message["text"].replace("\n", " "))[:90])
            row.setObjectName("earlier")
            row.setStyleSheet("text-align: left;")
            row.setCursor(Qt.PointingHandCursor)
            row.setToolTip(message["text"][:400])
            row.clicked.connect(lambda _=False, m=message["id"]: self.show_message(m))
            self.pins_layout.addWidget(row)
        self.pins.setVisible(bool(pinned))

    def show_message(self, message_id: int) -> None:
        bubble = self._bubbles.get(message_id)
        if bubble is None:
            index = next((i for i, m in enumerate(self.log.messages) if m["id"] == message_id), None)
            if index is None:
                return
            while self._first_shown > index:
                self._show_earlier()
            bubble = self._bubbles.get(message_id)
        if bubble is not None:
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(bubble, 0, 40))

    def copy_text(self, text: str) -> None:
        QApplication.clipboard().setText(text)

    # ------------------------------------------------------------ typing

    def _typed(self, text: str) -> None:
        self._picked = False
        found = self.suggest(text) if text.strip() else []
        self.suggestions.clear()
        for phrase in found:
            item = QListWidgetItem(phrase.text)
            item.setData(Qt.UserRole, phrase.stem)
            self.suggestions.addItem(item)
        if found:
            row = self.suggestions.sizeHintForRow(0) or 26
            self.suggestions.setFixedHeight(row * len(found) + 10)
            self.suggestions.setCurrentRow(0)
        self.suggestions.setVisible(bool(found))

    def _accept(self, item: QListWidgetItem | None = None) -> bool:
        item = item or self.suggestions.currentItem()
        if item is None or not self.suggestions.isVisible():
            return False
        self.input.setText(str(item.data(Qt.UserRole)))
        self.input.setFocus()
        self.suggestions.hide()
        return True

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self.input and event.type() == QEvent.KeyPress:
            key = event.key()
            if key == Qt.Key_Tab and self.suggestions.isVisible():
                return self._accept()
            if key in (Qt.Key_Down, Qt.Key_Up) and self.suggestions.isVisible():
                row = self.suggestions.currentRow() + (1 if key == Qt.Key_Down else -1)
                self.suggestions.setCurrentRow(max(0, min(self.suggestions.count() - 1, row)))
                self._picked = True
                return True
        return super().eventFilter(watched, event)

    def _enter(self) -> None:
        if self._picked and self._accept():
            self._picked = False
            return
        self._send()

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.input.clear()
        self.suggestions.hide()
        self.send.emit(text)

    def _choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T("Приложить файл", "Attach a file"), "",
                                              T("Текст и документы (*.txt *.md *.log *.csv *.json *.py *.docx *.pdf);;Все файлы (*)",
                                                "Text and documents (*.txt *.md *.log *.csv *.json *.py *.docx *.pdf);;All files (*)"))
        if path:
            self.attach.emit(path)

    # ------------------------------------------------------------ the clear button asks once

    def _clear_clicked(self) -> None:
        if self.clear_button.property("armed") == "true":
            self._arm(False)
            self.cleared.emit()
            return
        self._arm(True)

    def _arm(self, on: bool) -> None:
        self.clear_button.setProperty("armed", "true" if on else "false")
        self.clear_button.setText(T("Точно очистить?", "Clear everything?") if on else T("Очистить", "Clear"))
        self.clear_button.style().unpolish(self.clear_button)
        self.clear_button.style().polish(self.clear_button)
        if on:
            self._disarm.start()

    # ------------------------------------------------------------ the window

    def open_beside(self, her: QRect, avoid: QRect | None = None) -> None:
        """Next to the avatar, on her screen; never over her or over the player (`avoid`)."""
        screen = QGuiApplication.screenAt(her.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        height = min(H, area.height() - 16)
        if self.height() != height:
            self.resize(W, height)
        box = lambda r: (r.left(), r.top(), r.right(), r.bottom())  # noqa: E731
        x, y = placement.chat_spot(box(her), (self.width(), self.height()), box(area),
                                   avoid=box(avoid) if avoid is not None and avoid.isValid() else None)
        self.move(x, y)
        for bubble in self._bubbles.values():
            bubble.refresh()  # "say it again" follows whether a voice is there now
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()
        QTimer.singleShot(0, self.scroll_to_end)

    def close_chat(self) -> None:
        self.hide()
        self.closed.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            if self.suggestions.isVisible():
                self.suggestions.hide()
            else:
                self.close_chat()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        for bubble in self._bubbles.values():
            bubble.set_width(self._width())
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, design.RADIUS_LG, design.RADIUS_LG)
        p.fillPath(path, QColor(self.look.ground))
        p.setPen(QPen(QColor(self.look.rim), 1))
        p.drawPath(path)
        p.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() < 52:  # the header moves the window
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag = None
        super().mouseReleaseEvent(event)
