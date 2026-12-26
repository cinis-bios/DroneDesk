"""The compact popup of the tray icon: the few things used every day. Everything else is one step away, under "More".

It holds no state of its own. Each time it opens, and each time something changes while it is open, it asks the running
application for a `TrayState`; so what was switched by voice is already right here. Every button calls the handler the
long menu used to call (dronedesk/app.py)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..assistant import State
from ..i18n import T
from . import design, dialogs
from .live import state_words
from .utility_motion import SETTLE, Track, duration, reveal, touchable
from .placement import beside
from .widgets import Switch, filled, key_caps

GREEN, AMBER, GREY, RED = design.OK, design.WARN, design.DIM, design.DANGER


@dataclass(frozen=True)
class TrayState:
    name: str
    state: State
    hotkey: str  # as on the keys: "Ctrl+Alt+N"
    quiet: bool
    player: bool  # the player is on the screen
    io: str = ""  # how the user talks and how she answers, in words ("Голос и текст → Голосом"); "" hides the row

    @property
    def sleeping(self) -> bool:
        return self.state in (State.SLEEPING, State.OFF)


def state_colour(state: State) -> str:
    return {State.WAITING: GREEN, State.LISTENING: dialogs.accent(), State.SPEAKING: dialogs.accent(), State.THINKING: AMBER,
            State.EXECUTING: AMBER, State.ERROR: RED}.get(state, GREY)


class _Row(QPushButton):
    """A line that leads somewhere: its words on the left, an arrow on the right."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setProperty("row", True)
        self.nudge = Track(self, 0.0, lambda _: self.update())  # the arrow leans to where it leads

    def enterEvent(self, event) -> None:  # noqa: N802
        super().enterEvent(event)
        self.nudge.to(4.0, 180, movement=True)

    def leaveEvent(self, event) -> None:  # noqa: N802
        super().leaveEvent(event)
        self.nudge.to(0.0, 180, movement=True)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(design.tinted(dialogs.DIM, dialogs.hue())), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 19 + self.nudge.value, self.height() / 2
        p.drawPolyline([QPointF(x, y - 4), QPointF(x + 4, y), QPointF(x, y + 4)])


class TrayPopup(QWidget):
    WIDTH = 480

    def __init__(self, read: Callable[[], TrayState], actions: dict[str, Callable[[], None]], drones: QMenu, more: QMenu) -> None:
        """`actions`: listen, type, quiet (called with the new value), player, sleep, settings."""
        super().__init__(None, Qt.Popup | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setObjectName("trayPopup")
        self._read, self._actions, self._drones, self._more = read, actions, drones, more
        self._accent = ""
        self._hotkey = ""
        self._entry = Track(self, 1.0, self.setWindowOpacity)
        self._rise = Track(self, QPointF(), lambda at: self.move(at.toPoint()))
        self.setFixedWidth(self.WIDTH)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(design.SPACE_LG, design.SPACE_LG, design.SPACE_LG, design.SPACE_MD)
        outer.setSpacing(11)

        top = QHBoxLayout()
        self.name = QLabel()
        self.name.setObjectName("droneName")
        self.dot = QLabel()
        self.dot.setFixedSize(10, 10)
        self.state = QLabel()
        self.state.setObjectName("droneState")
        top.setContentsMargins(4, 0, 2, 0)
        top.addWidget(self.name)
        top.addStretch(1)
        top.addWidget(self.dot, 0, Qt.AlignVCenter)
        top.addSpacing(6)
        top.addWidget(self.state)
        outer.addLayout(top)
        outer.addWidget(self._line())

        self.listen = QPushButton()
        self.listen.setObjectName("listen")
        self._keys = QHBoxLayout(self.listen)
        self._keys.setContentsMargins(16, 0, 12, 0)
        self._keys.setSpacing(3)
        self.type = QPushButton(T("Написать команду", "Type a command"))
        self.type.setObjectName("typeCommand")
        main = QHBoxLayout()
        main.setSpacing(9)
        for button, share in ((self.listen, 8), (self.type, 6)):
            button.setFixedHeight(44)
            button.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            main.addWidget(button, share)
        outer.addLayout(main)

        quick = QHBoxLayout()
        quick.setContentsMargins(4, 0, 0, 0)
        quick.setSpacing(12)
        self.quiet = Switch(T("Тихий режим", "Quiet mode"))
        self.quiet.setToolTip(T("Отвечать только текстом. Таймеры и будильник всё равно звучат.", "Answer in text only. Timers and alarms still sound."))
        self.player = QPushButton()
        self.sleep = QPushButton()
        self.sleep.setObjectName("plain")
        for i, control in enumerate((self.quiet, self.player, self.sleep)):
            if i:
                split = QFrame()
                split.setObjectName("split")
                split.setFixedSize(1, 24)
                quick.addWidget(split, 0, Qt.AlignVCenter)
            quick.addWidget(control, 0 if control is self.sleep else 1)
        outer.addLayout(quick)
        under = self._line()
        under.setObjectName("dividerStrong")
        outer.addWidget(under)

        self.drone = _Row(T("Сменить дрона", "Switch drone"))
        self.modes = _Row("")  # the quick switch of docs/V3_PLAN.md Part A: how you talk, how she answers
        self.modes.setToolTip(T("Как я говорю и как она отвечает: голосом, текстом или и так и так.",
                                "How you talk to her and how she answers: voice, text or both."))
        self.settings = _Row(T("Настройки", "Settings"))
        self.more = _Row(T("Ещё…", "More…"))
        rows = QVBoxLayout()
        rows.setSpacing(1)
        for row in (self.drone, self.modes, self.settings, self.more):
            row.setFixedHeight(34)
            rows.addWidget(row)
        outer.addLayout(rows)

        for button in (self.listen, self.type, self.player, self.sleep, self.drone, self.modes, self.settings, self.more):
            button.setAutoDefault(True)  # Enter presses the focused button, as Space does
            button.setCursor(Qt.PointingHandCursor)
        self.listen.clicked.connect(lambda: self._leave("listen"))
        self.type.clicked.connect(lambda: self._leave("type"))
        self.settings.clicked.connect(lambda: self._leave("settings"))
        self.quiet.clicked.connect(lambda on: (self._actions["quiet"](on), self.refresh()))
        self.player.clicked.connect(lambda: (self._actions["player"](), self.refresh()))
        self.sleep.clicked.connect(lambda: (self._actions["sleep"](), self.refresh()))
        self.drone.clicked.connect(lambda: self._open_list(self._drones, self.drone))
        self.modes.clicked.connect(lambda: "modes" in self._actions and self._open_list(self._actions["modes"](), self.modes))
        self.more.clicked.connect(lambda: self._open_list(self._more, self.more))
        QGuiApplication.instance().applicationStateChanged.connect(self._app_state)
        touchable(self)
        self.refresh()
        dialogs.follow_accent(self, TrayPopup._follow)  # a drone picked here re-colours the popup at once (IDEAS_PLAN item 16)

    def _follow(self, _colour: str) -> None:
        if self._hotkey:
            self._dress(self._hotkey)
            self.update()

    @staticmethod
    def _line() -> QFrame:
        line = QFrame()
        line.setObjectName("divider")
        line.setFixedHeight(1)
        return line

    # ---------------------------------------------------------------- what it shows

    def refresh(self) -> None:
        now = self._read()
        self._dress(now.hotkey)
        self.name.setText(now.name)
        state_text, _colour = state_words(now.state)
        if state_text != self.state.text():
            self.state.setText(state_text)
            reveal(self.state)
        self.dot.setStyleSheet(design.tint_sheet(f"background: {state_colour(now.state)}; border-radius: 5px;", dialogs.hue()))
        self.quiet.setChecked(now.quiet)
        self.modes.setVisible(bool(now.io) and "modes" in self._actions)
        self.modes.setText(now.io)
        self.player.setText(T("Скрыть плеер", "Hide player") if now.player else T("Показать плеер", "Show player"))
        self.sleep.setText(T("Проснуться", "Wake up") if now.sleeping else T("Спать", "Sleep"))
        primary = bool(now.sleeping)  # asleep, waking her is the one thing to do here: it looks like the button it is
        if self.sleep.property("primary") != primary:
            self.sleep.setProperty("primary", primary)
            self.sleep.setObjectName("" if primary else "plain")
            self.sleep.style().unpolish(self.sleep)
            self.sleep.style().polish(self.sleep)

    def _dress(self, hotkey: str) -> None:
        """Colours of the active drone and the keys of the shortcut: made again only when one of them changed."""
        accent, hue = dialogs.accent(), dialogs.hue()
        self._hotkey = hotkey
        if self._accent == accent + hotkey:
            return
        self._accent = accent + hotkey
        fill, words = design.RAIL, design.RAIL_INK  # the main button is graphite, as in the reference
        while self._keys.count():
            item = self._keys.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        title = QLabel(T("Слушать", "Listen"))
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        title.setStyleSheet(design.tint_sheet(f"color: {words}; font-size: 13pt; font-weight: 600; background: transparent;", hue))
        self._keys.addWidget(title)
        self._keys.addStretch(1)
        edge = QColor(words)
        edge.setAlpha(110)
        for i, cap in enumerate(key_caps(hotkey, words, edge.name(QColor.HexArgb))):
            if i:
                plus = QLabel("+")
                plus.setAttribute(Qt.WA_TransparentForMouseEvents)
                plus.setStyleSheet(design.tint_sheet(f"color: {words}; background: transparent;", hue))
                self._keys.addWidget(plus)
            cap.setFixedHeight(24)
            self._keys.addWidget(cap, 0, Qt.AlignVCenter)
        self.listen.setAccessibleName(T(f"Слушать, {hotkey}", f"Listen, {hotkey}"))
        hover = QColor(fill).lighter(112).name()
        tint = QColor(accent).getRgbF()
        edge_ink = QColor.fromRgbF(*(0.35 * a + 0.65 * b for a, b in zip(tint[:3], QColor(design.tinted(dialogs.BG, hue)).getRgbF()[:3]))).name()
        self.setStyleSheet(design.tint_sheet(f"""
            QLabel {{ color: {dialogs.TEXT}; font-size: 10pt; background: transparent; }}
            QLabel#droneName {{ font-size: 18pt; font-weight: 600; }}
            QLabel#droneState {{ font-size: 12pt; }}
            QFrame#divider {{ background: {dialogs.EDGE_SOFT}; border: none; }}
            QFrame#dividerStrong, QFrame#split {{ background: {edge_ink}; border: none; }}
            QCheckBox {{ font-size: 11pt; }}
            QPushButton {{ background: {dialogs.BUTTON}; color: {dialogs.TEXT}; border: 1px solid {dialogs.BUTTON_EDGE}; border-radius: 8px;
                           padding: 5px 10px; font-size: 11pt; }}
            QPushButton:hover {{ background: {dialogs.BUTTON_HOVER}; }}
            QPushButton:focus {{ border: 2px solid {accent}; padding: 4px 9px; }}
            QPushButton#listen {{ background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {hover}, stop:1 {fill}); border: 1px solid {hover}; border-radius: 8px; }}
            QPushButton#plain {{ background: transparent; border: 1px solid transparent; }}
            QPushButton#plain:hover {{ background: {dialogs.BUTTON}; }}
            QPushButton#plain:focus {{ border: 1px solid {accent}; }}
            QPushButton#listen:hover {{ background: {hover}; border-color: {hover}; }}
            QPushButton#listen:focus {{ border: 2px solid {dialogs.TEXT}; }}
            QPushButton[primary="true"] {{ background: {fill}; color: {words}; border: 1px solid {fill}; font-weight: 600; }}
            QPushButton[primary="true"]:hover {{ background: {hover}; border-color: {hover}; }}
            QPushButton#typeCommand {{ background: transparent; font-size: 12pt; }}
            QPushButton#typeCommand:hover {{ background: {dialogs.BUTTON}; }}
            QPushButton[row="true"] {{ background: transparent; border: 1px solid transparent; text-align: left; padding: 4px 12px 4px 5px; font-size: 12pt; }}
            QPushButton[row="true"]:hover {{ background: {dialogs.BUTTON}; }}
            QPushButton[row="true"]:focus {{ border: 1px solid {accent}; background: {dialogs.BUTTON}; }}
            QToolTip {{ background: {dialogs.RAISED}; color: {dialogs.TEXT}; border: 1px solid {dialogs.EDGE}; padding: 4px 6px; }}
        """, hue))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(design.tinted(dialogs.BG, dialogs.hue())))
        p.setPen(QPen(QColor(design.tinted(dialogs.BUTTON_EDGE, dialogs.hue())), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 9, 9)

    # ---------------------------------------------------------------- opening and closing

    def open_at(self, anchor: QRect) -> None:
        """Next to `anchor` (the icon in the tray, or the place of a click), whole on that monitor and off its taskbar."""
        self.refresh()
        self.layout().activate()
        self.adjustSize()
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        x, y = beside((anchor.left(), anchor.top(), anchor.right(), anchor.bottom()), (self.width(), self.height()),
                      (area.left(), area.top(), area.right(), area.bottom()))
        self.move(x, y)
        fresh = not self.isVisible()
        if fresh and duration(240):
            self._entry.snap(0.0)
        self.show()
        self._entry.to(1.0, 180)
        if fresh and duration(240, True):  # it comes up from the icon it belongs to
            self._rise.snap(QPointF(x, y + (14 if anchor.center().y() > y else -14)))
            self._rise.to(QPointF(x, y), 240, movement=True, curve=SETTLE)
        self.raise_()
        self.activateWindow()
        self.listen.setFocus(Qt.PopupFocusReason)

    def _leave(self, name: str) -> None:
        self.close()  # first: a window that an action opens must not come up under the popup
        QTimer.singleShot(0, self._actions[name])

    def _open_list(self, menu: QMenu, row: QWidget) -> None:
        """A list of the old menu beside its row. Escape in it comes back here; a choice in it closes both."""
        chosen: list = []
        mark = lambda action: chosen.append(action)  # noqa: E731
        menu.triggered.connect(mark)
        menu.aboutToShow.emit()  # filled now, so that its size is known
        size = menu.sizeHint()
        at = row.mapToGlobal(QPoint(row.width() + 6, 0))
        area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        if at.x() + size.width() > area.right():
            at.setX(row.mapToGlobal(QPoint(-6, 0)).x() - size.width())
        self._show_list(menu, at)
        menu.triggered.disconnect(mark)
        if chosen:
            self.close()
        elif self.isVisible():
            row.setFocus(Qt.PopupFocusReason)

    @staticmethod
    def _show_list(menu: QMenu, at: QPoint) -> None:
        menu.exec(at)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def _app_state(self, state) -> None:
        if state == Qt.ApplicationInactive and self.isVisible():
            self.close()  # a click in another program
