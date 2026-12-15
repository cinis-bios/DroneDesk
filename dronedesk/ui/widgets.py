"""Small controls shared by the tray popup, the settings and the tuning window: a switch, a row of choices, key caps.

All of them take their colours from the shared look (dialogs.py) and the active drone's accent, and all of them can be
worked from the keyboard with a visible focus."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QGridLayout, QHBoxLayout, QLabel, QListWidget, QPushButton, QSizePolicy, QWidget

from ..i18n import T
from . import dialogs
from .utility_motion import SETTLE, SPRING, Track


def _luminance(color: QColor) -> float:
    def channel(v: float) -> float:
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * channel(color.redF()) + 0.7152 * channel(color.greenF()) + 0.0722 * channel(color.blueF())


def filled(accent: str) -> tuple[str, str]:
    """(fill, text) of a filled button in this accent, readable on both a dark purple and a light gold."""
    color = QColor(accent)
    if _luminance(color) > 0.35:
        return color.name(), "#17112a"
    while _luminance(color) > 0.17:  # white on it reaches a contrast of 4.5
        color = color.darker(108)
    return color.name(), "#ffffff"


class SectionList(QListWidget):
    """The chosen line is one bar that travels from the old line to the new one: the edge that leads goes first, the other
    catches up, so the bar stretches on its way. It follows scrolling and the live search. `solid`: filled with the accent."""

    def __init__(self, parent=None, solid=False):
        super().__init__(parent)
        self.solid, self.shown = solid, False
        self.setObjectName("sections")
        self.setProperty("solid", solid)
        self.top, self.bottom = (Track(self, 0.0, self._moved) for _ in range(2))
        self.currentRowChanged.connect(lambda _: self.sync(True))
        self.verticalScrollBar().valueChanged.connect(lambda _: self.sync(False))

    def _moved(self, _value):
        self.viewport().update()

    def sync(self, animate=False):
        item = self.currentItem()
        rect = self.visualItemRect(item) if item is not None and not item.isHidden() else None
        if rect is None:
            self.shown = False
            self.viewport().update()
            return
        if rect.height() < 1:
            return
        top, bottom = float(rect.top()), float(rect.bottom() + 1)
        if self.shown and (self.top.target, self.bottom.target) == (top, bottom):
            return  # it is there, or on its way: a layout in between must not cut the way short
        if animate and self.shown:
            down = top > self.top.value
            self.top.to(top, 330 if down else 190, movement=True, curve=SETTLE)
            self.bottom.to(bottom, 190 if down else 330, movement=True, curve=SETTLE)
        else:
            self.top.snap(top)
            self.bottom.snap(bottom)
        self.shown = True

    def paintEvent(self, event):
        if self.shown:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            bar = QRectF(0, self.top.value, self.viewport().width(), self.bottom.value - self.top.value)
            p.setBrush(QColor(filled(dialogs.accent())[0] if self.solid else dialogs.BUTTON_HOVER))
            p.drawRoundedRect(bar, 7, 7)
            if not self.solid:
                p.setBrush(QColor(dialogs.accent()))
                p.drawRoundedRect(QRectF(2, bar.top() + 6, 3, bar.height() - 12), 1.5, 1.5)
            p.end()
        super().paintEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.sync()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "bottom"):
            self.sync()


class Switch(QCheckBox):
    """A check box drawn as a switch: its words on the left, the switch on the right, the whole row clickable."""

    W, H = 42, 22

    def __init__(self, text: str = "", light: bool = False, parent=None) -> None:
        super().__init__(text, parent)
        self._light = light
        self.position = Track(self, float(self.isChecked()), self._position_changed)
        self.toggled.connect(lambda on: self.position.to(float(on), 240, movement=True, curve=SPRING))
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def _position_changed(self, value):
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        words = self.fontMetrics().horizontalAdvance(self.text())
        return QSize(words + (10 if words else 0) + self.W + 8, max(self.H, self.fontMetrics().height()) + 10)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def hitButton(self, pos) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        accent = QColor(filled(dialogs.accent())[0] if self._light else dialogs.accent())
        on, enabled = self.isChecked(), self.isEnabled()
        if self._light:
            words, off, knob = QColor(dialogs.design.LIGHT_TEXT if enabled else "#8d87a0"), QColor("#b3adbd"), QColor("#ffffff")
        else:
            words, off, knob = QColor(dialogs.TEXT if enabled else dialogs.DIM), QColor(dialogs.BUTTON_EDGE), QColor("#f4efff")
        if not enabled:
            accent.setAlpha(90)
            off.setAlpha(110)
        p.setPen(words)
        box = self.rect().adjusted(4, 0, -self.W - 10, 0)
        p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, self.fontMetrics().elidedText(self.text(), Qt.ElideRight, box.width()))
        track = QRectF(self.width() - self.W - 4, (self.height() - self.H) / 2, self.W, self.H)
        p.setPen(Qt.NoPen)
        k = min(1.0, max(0.0, self.position.value if self.position.running else float(on)))
        p.setBrush(QColor.fromRgbF(*(a + (b - a) * k for a, b in zip(off.getRgbF(), accent.getRgbF()))))
        p.drawRoundedRect(track, self.H / 2, self.H / 2)
        p.setBrush(knob)
        r = self.H / 2 - 3
        wide = r * (1 + 0.5 * (4 * k * (1 - k)))  # the knob is stretched by its own speed
        x = track.left() + self.H / 2 + self.position.value * (self.W - self.H)
        x = min(track.right() - 2 - wide, max(track.left() + 2 + wide, x))
        p.drawRoundedRect(QRectF(x - wide, track.center().y() - r, wide * 2, r * 2), r, r)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(accent, 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)


class Segmented(QWidget):
    """One choice of a few, all in sight. Answers like a QComboBox (currentData, findData, setCurrentIndex), so the settings
    fill and read it the same way. The arrow keys move the choice."""

    currentIndexChanged = Signal(int)

    def __init__(self, parent=None, columns: int = 4, joined: bool = False) -> None:
        """`joined`: one bar without gaps, its ends rounded (the style sheet looks at the buttons' "part")."""
        super().__init__(parent)
        self._joined = joined
        self.slide = Track(self, 0.0, lambda _: self.update())
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(0 if joined else 4)
        self._columns = columns
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idToggled.connect(lambda i, on: self.currentIndexChanged.emit(i) if on else None)
        self._data: list = []
        self.buttons: list[QPushButton] = []

    def addItem(self, label: str, data) -> None:  # noqa: N802 - as in QComboBox
        button = QPushButton(label)
        button.setCheckable(True)
        button.setAutoDefault(False)
        if self._joined:
            for other in self.buttons[1:]:
                other.setProperty("part", "middle")
            button.setProperty("part", "last" if self.buttons else "first")
            button.setMinimumWidth(40)
        self._group.addButton(button, len(self._data))
        self._grid.addWidget(button, len(self._data) // self._columns, len(self._data) % self._columns)
        button.toggled.connect(lambda on, i=len(self._data): self.slide.to(float(i), 300, movement=True, curve=SETTLE) if on else None)
        self._data.append(data)
        self.buttons.append(button)
        if len(self._data) == 1:
            button.setChecked(True)

    def paintEvent(self, _event) -> None:  # noqa: N802
        """The joined bar: the filled part slides under the words to the new choice."""
        if not self._joined or not self.buttons:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        edge = QColor("#a9a2b5")
        p.setPen(QPen(edge, 1))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(r, 7, 7)
        for button in self.buttons[1:]:
            p.drawLine(QPointF(button.x() + 0.5, 9), QPointF(button.x() + 0.5, self.height() - 9))
        at = min(len(self.buttons) - 1.0, max(0.0, self.slide.value))
        a, b = self.buttons[int(at)].geometry(), self.buttons[min(int(at) + 1, len(self.buttons) - 1)].geometry()
        part = at - int(at)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(filled(dialogs.accent())[0]))
        p.drawRoundedRect(QRectF(a.x() + (b.x() - a.x()) * part, 0, a.width() + (b.width() - a.width()) * part, self.height()), 7, 7)

    def currentIndex(self) -> int:  # noqa: N802
        return self._group.checkedId()

    def currentData(self):  # noqa: N802
        return self._data[self._group.checkedId()] if 0 <= self._group.checkedId() < len(self._data) else None

    def findData(self, data) -> int:  # noqa: N802
        return self._data.index(data) if data in self._data else -1

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        self.buttons[index].setChecked(True)


def key_caps(label: str, text: str, edge: str) -> list[QLabel]:
    """"Ctrl+Alt+N" as the keys of a keyboard."""
    caps = []
    for key in label.split("+"):
        cap = QLabel(key)
        cap.setAttribute(Qt.WA_TransparentForMouseEvents)
        cap.setStyleSheet(f"color: {text}; border: 1px solid {edge}; border-radius: 4px; padding: 1px 5px; font-size: 9pt; background: transparent;")
        caps.append(cap)
    return caps


class KeyField(QWidget):
    """A shortcut as the keys of a keyboard. Press it (or Enter on it) and then the new combination; Escape keeps the old one.
    `text()` and `setText()` speak the language of the settings: "ctrl+alt+n"."""

    changed = Signal(str)
    _NAMES = {Qt.Key_Space: "space", Qt.Key_Pause: "pause", Qt.Key_ScrollLock: "scrolllock", Qt.Key_Insert: "insert", Qt.Key_Home: "home"}

    def __init__(self) -> None:
        super().__init__()
        self._spec, self._asking = "", False
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(4, 3, 4, 3)
        self._row.setSpacing(9)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(T("Горячая клавиша", "Keyboard shortcut"))
        self.setToolTip(T("Нажмите, чтобы задать другое сочетание. Применится после перезапуска DroneDesk.",
                          "Press to set another combination. Applies after DroneDesk restarts."))

    def text(self) -> str:
        return self._spec

    def setText(self, spec: str) -> None:  # noqa: N802 - as a line edit
        self._spec = spec
        self._show()

    def _show(self) -> None:
        from .hotkey import hotkey_label

        while self._row.count():
            old = self._row.takeAt(0).widget()
            if old is not None:
                old.hide()
                old.deleteLater()
        if self._asking:
            ask = QLabel(T("Нажмите сочетание…", "Press the keys…"))
            ask.setStyleSheet(f"color: {dialogs.accent()};")
            ask.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._row.addWidget(ask)
            return
        for key in hotkey_label(self._spec).split("+"):
            cap = QLabel(key)
            cap.setAlignment(Qt.AlignCenter)
            cap.setMinimumWidth(34)
            cap.setAttribute(Qt.WA_TransparentForMouseEvents)
            cap.setStyleSheet(f"background: {dialogs.BUTTON}; border: 1px solid {dialogs.BUTTON_EDGE}; border-radius: 6px; padding: 5px 9px;")
            self._row.addWidget(cap)
        self.setAccessibleDescription(hotkey_label(self._spec))

    def _ask(self, on: bool) -> None:
        self._asking = on
        self._show()
        self.update()

    def mousePressEvent(self, _event) -> None:  # noqa: N802
        self.setFocus()
        self._ask(not self._asking)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        super().focusOutEvent(event)
        self._ask(False)

    def focusInEvent(self, event) -> None:  # noqa: N802
        super().focusInEvent(event)
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if not self._asking:
            if key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                self._ask(True)
                return
            super().keyPressEvent(event)
            return
        if key == Qt.Key_Escape:
            self._ask(False)
            return
        spec = self._combination(event)
        if spec:
            self._spec = spec
            self._ask(False)
            self.changed.emit(spec)

    def _combination(self, event) -> str:
        """"ctrl+alt+n" when the program can register it, "" while only Ctrl and the like are held (or it cannot)."""
        from .hotkey import parse

        key, held = event.key(), event.modifiers()
        if key in self._NAMES:
            name = self._NAMES[key]
        elif Qt.Key_F1 <= key <= Qt.Key_F12:
            name = f"f{key - Qt.Key_F1 + 1}"
        else:  # the key itself, whatever layout is on (with a Russian layout N is "т")
            code = event.nativeVirtualKey() or key
            name = chr(code).lower() if 0x30 <= code <= 0x39 or 0x41 <= code <= 0x5A else ""
        mods = [word for flag, word in ((Qt.ControlModifier, "ctrl"), (Qt.AltModifier, "alt"), (Qt.ShiftModifier, "shift"), (Qt.MetaModifier, "win")) if held & flag]
        if not name or (not mods and len(name) == 1):  # a bare letter would stop being typed everywhere
            return ""
        spec = "+".join([*mods, name])
        return spec if parse(spec) else ""

    def event(self, event) -> bool:
        if self._asking and event.type() == event.Type.ShortcutOverride:  # the combination is for this field, not for the window
            event.accept()
            return True
        return super().event(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.hasFocus():
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor(dialogs.accent()), 1.5))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
