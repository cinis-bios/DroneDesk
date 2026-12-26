"""Settings and alias manager - plain, in her language (Russian or English), only what a user actually changes."""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QScrollArea, QWidget,
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from .. import i18n
from ..config import AVATAR_SIZES, PLAYER_SIZES, Settings, percent
from ..i18n import T, en
from ..commands.custom import MAX_STEPS, CustomStore
from ..memory import AliasStore
from . import design, look_page, player_spot, widgets

# One look for every window with controls (settings, lists, panels, the help). The tokens: what each colour is for.
from .design import (ACCENT, BG, BUTTON, BUTTON_EDGE, BUTTON_HOVER, DANGER, DEEP, DIM, EDGE, EDGE_SOFT,
                     FONT_TITLE, OK, RAIL, RAIL_INK, RAISED, SPACE_LG, SPACE_MD, SURFACE, TEXT, WARN)
from .utility_motion import SETTLE, PageSwap, UtilityDialog, Track, duration, reveal
_ASSETS = (Path(__file__).parent / "assets").as_posix()
_FILL, _INK = "#5b2fb1", "#fffffe"  # placeholders, never painted as they are  # a filled button in the accent, and the words on it (_in_accent swaps both)

QUIET_TEXT = design.QUIET
STYLE = f"""
QDialog {{ background: {BG}; color: {TEXT}; font-family: "Segoe UI"; }}
QDialog#layered {{ background: {DEEP}; }}
QDialog QWidget {{ font-family: "Segoe UI"; }}
QTableWidget:focus, QListWidget:focus {{ border-color: {ACCENT}; }}
QCheckBox:focus, QRadioButton:focus {{ color: {ACCENT}; }}
QTableWidget::item:hover:!selected, QListWidget::item:hover:!selected {{ background: {RAISED}; }}
QPushButton:checked {{ background: {BUTTON_HOVER}; border-color: {ACCENT}; }}
QLabel, QCheckBox, QGroupBox, QRadioButton {{ color: {TEXT}; font-size: 11pt; }}
QPushButton, QLineEdit, QComboBox, QListWidget, QSpinBox {{ font-size: 11pt; }}
QLabel {{ background: transparent; }}
QLabel[role="note"] {{ color: {DIM}; font-size: 10pt; }}
QLabel[role="error"] {{ color: {DANGER}; }}
QLabel:disabled, QCheckBox:disabled {{ color: {DIM}; }}
QGroupBox {{ border: 1px solid {EDGE_SOFT}; border-radius: 12px; margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {DIM}; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BUTTON_EDGE}; border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {DIM}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BUTTON_EDGE}; border-radius: 3px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: rgba(255,255,255,48); color: {TEXT}; border: 1px solid {EDGE}; border-radius: 9px; padding: 5px 8px;
    selection-background-color: {RAIL}; selection-color: {RAIL_INK}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {DIM}; border-color: {EDGE_SOFT}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({_ASSETS}/down.png); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE}; outline: none;
    selection-background-color: {RAIL}; selection-color: {RAIL_INK}; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 20px; }}
QSpinBox::up-arrow {{ image: url({_ASSETS}/up.png); width: 12px; height: 12px; }}
QSpinBox::down-arrow {{ image: url({_ASSETS}/down.png); width: 12px; height: 12px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {BUTTON_EDGE}; border-radius: 5px; background: rgba(255,255,255,60); }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({_ASSETS}/check.png); }}
QCheckBox::indicator:disabled {{ border-color: {EDGE_SOFT}; background: transparent; }}

QPushButton {{ background: {BUTTON}; color: {TEXT}; border: 1px solid {BUTTON_EDGE}; border-radius: 9px; padding: 5px 14px; }}
QPushButton:hover {{ background: {BUTTON_HOVER}; }}
QPushButton:pressed {{ background: {EDGE_SOFT}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:default {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: {QUIET_TEXT}; border-color: {EDGE_SOFT}; background: transparent; }}

QTableWidget, QListWidget {{ background: {SURFACE}; color: {TEXT}; gridline-color: {EDGE_SOFT}; border: 1px solid {EDGE_SOFT};
    border-radius: 10px; outline: none; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {RAISED}; color: {TEXT}; }}
QHeaderView {{ background: {RAISED}; }}
QHeaderView::section {{ background: {RAISED}; color: {DIM}; border: none; padding: 6px 8px; font-weight: 600; }}
QTableWidget::item {{ padding: 2px 8px; }}
QTableCornerButton::section {{ background: {RAISED}; border: none; }}

QTabWidget::pane {{ border: 1px solid {EDGE_SOFT}; border-radius: 8px; }}
QTabBar::tab {{ background: {SURFACE}; color: {DIM}; padding: 5px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: {BUTTON}; color: {TEXT}; }}

QSlider::groove:horizontal {{ height: 4px; background: {BUTTON_EDGE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {RAIL_INK}; border: 1px solid {EDGE}; width: 14px; margin: -6px 0; border-radius: 8px; }}
QSlider::handle:horizontal:hover {{ border-color: {ACCENT}; }}

QToolTip {{ background: {RAIL}; color: {RAIL_INK}; border: 1px solid {RAIL}; border-radius: 6px; padding: 5px 8px; }}

QPushButton[primary="true"] {{ background: {RAIL}; color: {RAIL_INK}; border: 1px solid {RAIL}; border-radius: 9px; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: #3b3841; border-color: #3b3841; }}
QPushButton[primary="true"]:focus {{ border: 2px solid {ACCENT}; }}
QPushButton[primary="true"]:pressed {{ background: #151318; }}
QPushButton[primary="true"]:disabled {{ background: {BUTTON}; color: {QUIET_TEXT}; border-color: {EDGE_SOFT}; }}
QPushButton[next="true"] {{ border: 1px solid {RAIL}; background: {BUTTON_HOVER}; }}
QPushButton[flat="true"] {{ background: transparent; border: 1px solid transparent; padding: 5px 8px; }}
QPushButton[flat="true"]:hover {{ background: {BUTTON}; }}
QPushButton[flat="true"]:focus {{ border-color: {ACCENT}; }}
QPushButton[link="true"] {{ background: transparent; border: none; color: {ACCENT}; text-align: left; padding: 4px 4px; font-size: 11pt; }}
QPushButton[link="true"]:hover, QPushButton[link="true"]:focus {{ text-decoration: underline; }}
QPushButton[link="true"]:disabled {{ color: {DIM}; }}
QPushButton[part] {{ background: transparent; color: {DIM}; border: 2px solid transparent; border-radius: 7px; padding: 5px 2px; }}
QPushButton[part]:hover {{ background: transparent; color: {TEXT}; }}
QPushButton[part]:checked {{ background: transparent; color: {RAIL_INK}; font-weight: 600; }}
QPushButton[part]:focus {{ border-color: {TEXT}; }}
QPushButton[part]:disabled {{ color: {QUIET_TEXT}; }}

QWidget#side {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 20px; }}
QListWidget#sections {{ background: transparent; border: none; font-size: 11.5pt; }}
QListWidget#sections::item {{ padding: 7px 9px; border-radius: 7px; border: none; }}
QListWidget#sections::item:hover {{ background: transparent; }}
QListWidget#sections::item:selected {{ background: transparent; color: {TEXT}; }}
QListWidget#sections[solid="true"]::item:selected {{ background: transparent; color: {RAIL_INK}; }}
QFrame#card, QFrame#panel {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 14px; }}
QFrame#panel {{ border-color: {SURFACE}; }}
QFrame#tableHead {{ background: {RAISED}; border-top-left-radius: 13px; border-top-right-radius: 13px; }}
QFrame#rule {{ background: {EDGE_SOFT}; border: none; }}
QFrame#ruleStrong {{ background: {BUTTON_EDGE}; border: none; }}
QFrame#speech {{ background: {RAISED}; border: 1px solid {EDGE_SOFT}; border-radius: 12px; }}
QLabel#example {{ font-style: italic; }}
QFrame#livePill {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 16px; }}
QLabel#liveState {{ color: {ACCENT}; font-size: 14pt; }}
QFrame#phrase {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 10px; }}
QFrame#phrase[chosen="true"] {{ border: 1px solid {RAIL}; background: {RAISED}; }}
QLabel#spoken {{ font-family: "Cascadia Mono", "Consolas"; font-size: 11pt; }}
QLabel#groupTitle {{ font-size: 13pt; font-weight: 600; }}
QLabel#cardTitle {{ font-size: 15pt; font-weight: 600; }}
QLabel#columnHead {{ font-size: 12pt; font-weight: 600; }}
QLabel#pageTitleSmall {{ font-size: 18pt; font-weight: 400; }}
QLabel#droneTitle {{ font-size: 30pt; font-weight: 400; }}
QLabel#droneRole {{ color: {ACCENT}; font-size: 14pt; }}
QLineEdit#bigSearch {{ border-radius: 11px; font-size: 11pt; padding-left: 8px; }}
QLabel#keyHint {{ color: {ACCENT}; border: 1px solid {ACCENT}; border-radius: 5px; padding: 1px 6px; font-size: 9pt; }}
QLabel#pageTitle {{ font-size: {FONT_TITLE}pt; font-weight: 400; }}
QLabel#subhead {{ color: {ACCENT}; font-weight: 600; padding-top: 6px; }}
QLabel#value {{ color: {DIM}; }}
"""

MENU_STYLE = f"""
QMenu {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 8px 24px 8px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {RAIL}; color: {RAIL_INK}; }}
QMenu::item:disabled {{ color: {DIM}; }}
QMenu::separator {{ height: 1px; background: {EDGE_SOFT}; margin: 4px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; border: 1px solid {EDGE}; border-radius: 4px; }}
QMenu::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({_ASSETS}/check.png); }}
QMenu::right-arrow {{ width: 12px; height: 12px; margin-right: 6px; }}
"""

_accent = ACCENT  # the active drone's colour (media/theme.py); the application sets it when she changes
_shown = ACCENT  # the colour painted right now: during a change of drone it walks from the old accent to the new one


_followers: list = []  # (weak reference to a widget, what re-colours it): parts with a style sheet of their own


def follow_accent(widget, apply) -> None:
    """`apply(widget, colour)` again whenever the drone's colour changes, while `widget` lives: for the parts whose own
    style sheet was tinted when built (the dark rail, the tray popup). Called once now as well. `apply` must not hold the
    widget itself (a plain function or an unbound method): only the weak reference here keeps track of it."""
    import weakref

    _followers.append((weakref.ref(widget), apply))
    apply(widget, _accent)


def hue() -> str:
    """The colour the greys move towards now (the active drone's), for sheets made outside the shared one."""
    return _accent


def _tell_followers() -> None:
    alive = []
    for ref, apply in _followers:
        widget = ref()
        if widget is None:
            continue
        try:
            apply(widget, _accent)
        except RuntimeError:  # its window is gone (deleted on the Qt side): forgotten
            continue
        alive.append((ref, apply))
    _followers[:] = alive


def set_accent(color: str) -> None:
    """The colour of what is chosen, focused or a title in every window opened from now on: the active drone's."""
    global _accent, _shown
    if isinstance(color, str) and len(color) == 7 and color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:]):
        previous, _accent = _accent, color.lower()
        app = QApplication.instance()
        moving = False
        if app is not None and previous != _accent:
            for window in app.topLevelWidgets():
                if not window.isVisible():
                    continue
                sheet = window.styleSheet()
                if sheet == _in_accent(STYLE, previous) or getattr(window, "_accent_track", None):
                    moving = _transition_theme(window, previous) or moving
        if not moving:
            _shown = _accent
            design.HUE = _accent
        if previous != _accent:
            _tell_followers()  # IDEAS_PLAN item 16: every open window follows the switch, not only its shared sheet
            chrome.redress(_accent)


def ink_of(color: str) -> str:
    """A drone's colour as words and marks on the grey windows: darker until it reads (contrast 4.5 on the sidebar)."""
    ink = QColor(color)
    while widgets._luminance(ink) > 0.075:
        ink = ink.darker(110)
    return ink.name()


def accent() -> str:
    """The active drone's colour, darkened to read on the grey windows."""
    return ink_of(_accent)


def shown_accent() -> str:
    """The accent as it is painted this frame. Hand-painted controls use it, so they change colour together with the
    style sheet of their window, not 160 ms ahead of it."""
    return ink_of(_shown)


def _transition_theme(window, previous) -> bool:
    track = getattr(window, "_accent_track", None)
    if track is None:
        def paint(value):
            global _shown
            _shown = design.HUE = value.name()
            window.setStyleSheet(_in_accent(STYLE, value.name()))
        track = window._accent_track = Track(window, QColor(previous), paint)
    track.to(QColor(_accent), 160)
    return track.running


def _in_accent(sheet: str, color=None) -> str:
    color = color or _accent
    from PySide6.QtGui import QColor

    if color != ACCENT:
        ink = QColor(ink_of(color))
        fill, words = widgets.filled(QColor(color).name())
        sheet = sheet.replace(_FILL, fill).replace(_INK, words).replace(ACCENT, ink.name())
    return design.tint_sheet(sheet, color)  # the greys take the drone's hue too, so her colour and the window mix


def style() -> str:
    """The shared look in the active drone's colour. It follows the current accent."""
    return _in_accent(STYLE)


def menu_style() -> str:
    return _in_accent(MENU_STYLE)


from . import chrome, live  # noqa: E402 - they use the accent above


class EmptyHint(QLabel):
    """What an empty list or table says instead of being a blank box: one quiet line in its middle.
    `refresh()` after the view was filled shows or hides it."""

    def __init__(self, view, text: str, action: tuple[str, object] | None = None) -> None:
        """`action`: (its words, what it does): a button under the line, so an empty list says what to do next."""
        super().__init__(text, view.viewport())
        self.view = view
        self.button = None
        if action is not None:
            self.button = QPushButton(action[0], view.viewport())
            self.button.setAutoDefault(False)
            self.button.setCursor(Qt.PointingHandCursor)
            self.button.clicked.connect(action[1])
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self.setProperty("role", "note")
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        view.viewport().installEventFilter(self)
        model = view.model()
        if model is not None:  # it follows the list by itself: filled, emptied, cleared
            for signal in (model.rowsInserted, model.rowsRemoved, model.modelReset):
                signal.connect(self._changed)  # a slot of this label: Qt drops the connection when it is deleted
        self.refresh()

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == event.Type.Resize:
            self._fit()
        return False

    def _fit(self) -> None:
        area = self.view.viewport().rect()
        if self.button is None:
            self.setGeometry(area.adjusted(16, 8, -16, -8))
            return
        size = self.button.sizeHint()
        mid = area.center().y()
        self.setGeometry(area.left() + 16, area.top() + 8, area.width() - 32, max(0, mid - area.top() - 8))
        self.setAlignment(Qt.AlignHCenter | Qt.AlignBottom)
        self.button.setGeometry(area.center().x() - size.width() // 2, mid + 8, size.width(), size.height())

    def _changed(self, *_args) -> None:
        self.refresh()

    def refresh(self) -> None:
        try:
            model = self.view.model()
            empty = model is None or model.rowCount() == 0
            self.setVisible(empty)
            if self.button is not None:
                self.button.setVisible(empty)
            self._fit()
        except RuntimeError:  # the window is being closed: the list is gone before its label
            pass


def _slider(minimum: int, maximum: int, value: int) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(minimum, maximum)
    s.setValue(value)
    return s


def _ai_words(status: str, model: str) -> tuple[str, str, str]:
    """(what the state of the local model is, what to do next, its colour), in words a newcomer can follow."""
    again = T("нажмите «Проверить снова»", "press “Check again”")
    return {
        "off": (T("Локальная модель выключена", "The local model is off"), "", DIM),
        "checking": (T("Проверяю…", "Checking…"), "", DIM),
        "ready": (T("Модель готова", "The model is ready"), T("С ней можно разговаривать.", "You can talk to her."), OK),
        "unavailable": (T("Ollama не запущена", "Ollama isn't running"),
                        T(f"Запустите Ollama и {again}.", f"Start Ollama, then {again}."), WARN),
        "not_installed": (T("Модель не установлена", "The model isn't installed"),
                          T(f"Откройте терминал, выполните: ollama pull {model}, затем {again}.",
                            f"Open a terminal, run: ollama pull {model}, then {again}."), WARN),
        "loading": (T("Модель загружается", "The model is loading"),
                    T("Подождите немного, проверка повторится сама.", "Wait a little; the check repeats by itself."), WARN),
    }.get(status, (T("Проверить не удалось", "The check failed"),
                   T(f"Ollama ответила ошибкой или слишком долго молчала. Перезапустите её и {again}.",
                     f"Ollama answered with an error or took too long. Restart it, then {again}."), DANGER))


def _piper_words(model_path: str) -> str:
    """"ru_RU-dmitri-medium.onnx" as a person reads it: "Piper · Dmitri (Russian, medium)"."""
    stem = Path(model_path).stem if model_path else ""
    parts = stem.split("-")
    if len(parts) < 2:
        return "Piper" + (f" · {stem}" if stem else "")
    languages = {"ru": ("русский", "Russian"), "en": ("английский", "English"), "uk": ("украинский", "Ukrainian")}
    language = T(*languages.get(parts[0][:2], (parts[0], parts[0])))
    quality = {"low": T("низкое", "low"), "medium": T("среднее", "medium"), "high": T("высокое", "high"),
               "x_low": T("очень низкое", "very low")}.get(parts[-1], parts[-1]) if len(parts) > 2 else ""
    who = parts[1].replace("_", " ").title()
    detail = ", ".join(x for x in (language, quality) if x)
    return f"Piper · {who} ({detail})"


class _Answer(QObject):
    """Brings the result of a check from its thread to the window (nowhere, when the window is already gone)."""

    came = Signal(int, str)


def _light_style() -> str:
    """The Look page alone is light, as in the user's picture of it: its preview, its panel and the buttons under them."""
    fill, words = widgets.filled(accent())
    ink, dim, edge, paper = design.LIGHT_TEXT, design.LIGHT_DIM, design.LIGHT_EDGE, design.LIGHT
    return f"""
    QWidget#content {{ background: {paper}; }}
    QWidget#content QLabel {{ color: {ink}; }}
    QWidget#content QLabel[role="note"] {{ color: {dim}; }}
    QWidget#content QLabel#footNote {{ color: {ink}; font-size: 11pt; }}
    QWidget#content QFrame#rule {{ background: {edge}; }}
    QWidget#content QPushButton {{ background: #e4e2e9; color: {ink}; border: 1px solid {design.BUTTON_EDGE}; }}
    QWidget#content QPushButton:hover {{ background: #eeecf2; }}
    QWidget#content QPushButton:focus {{ border: 2px solid {ink}; }}
    QWidget#content QPushButton[primary="true"] {{ background: {design.RAIL}; color: {design.RAIL_INK}; border-color: {design.RAIL}; }}
    QWidget#content QPushButton[primary="true"]:disabled {{ background: #c9c6cf; color: {design.QUIET}; border-color: #c9c6cf; }}
    QWidget#content QPushButton[link="true"] {{ background: transparent; border: none; color: {dim}; }}
    QWidget#content QPushButton[part] {{ background: transparent; border: 2px solid transparent; border-radius: 7px; padding: 7px 1px; font-size: 11pt; }}
    QWidget#content QPushButton[part]:hover {{ background: transparent; }}
    QWidget#content QPushButton[part]:checked {{ background: transparent; color: {design.RAIL_INK}; }}
    QWidget#content QPushButton[part]:focus {{ border-color: {ink}; }}
    QWidget#content QPushButton[corner="true"] {{ background: rgba(20,16,31,90); border: 2px solid #cfc9dc; border-radius: 6px; padding: 0; }}
    QWidget#content QPushButton[corner="true"]:hover {{ border-color: #ffffff; background: rgba(20,16,31,150); }}
    QWidget#content QPushButton[corner="true"]:checked {{ background: {fill}; border-color: #ffffff; image: url({_ASSETS}/check.png); }}
    QWidget#content QPushButton[corner="true"]:focus {{ border: 3px solid #ffffff; }}
    """


class _Panel(QWidget):
    """The pages' panel: a rounded sheet of its own colour on the window's darker ground. Painted, not styled, so a change
    of colour (the light Look page) does not restyle every page inside it."""

    RADIUS = 14.0

    def __init__(self) -> None:
        super().__init__()
        self.ground, self.edge = BG, EDGE_SOFT

    def set_ground(self, ground: str, edge: str) -> None:
        if (ground, edge) != (self.ground, self.edge):
            self.ground, self.edge = ground, edge
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QColor, QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(self.edge), 1))
        p.setBrush(QColor(self.ground))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)


class _Capsule(QWidget):
    """A dark rounded piece of the rail."""

    def paintEvent(self, _event) -> None:  # noqa: N802
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QLinearGradient, QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        for spread, alpha in ((4, 14), (2, 22)):  # it stands a little above the track
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, alpha))
            p.drawRoundedRect(r.adjusted(-spread * 0.3, spread * 0.6, spread * 0.3, spread), 17, 17)
        face = QLinearGradient(r.topLeft(), r.bottomLeft())
        face.setColorAt(0, QColor(design.tinted("#34313a")))
        face.setColorAt(1, QColor(design.tinted(design.RAIL)))
        p.setBrush(face)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(r, 16, 16)


def _row_name(row: QWidget) -> str:
    """The name a settings row shows: its first label with words, or its first box's text."""
    for label in row.findChildren(QLabel):
        if label.text().strip() and not label.property("role"):
            return f"«{label.text().strip()}»" if not en() else f"“{label.text().strip()}”"
    for box in row.findChildren(QCheckBox):
        if box.text().strip():
            return f"«{box.text().strip()}»" if not en() else f"“{box.text().strip()}”"
    return ""


class _GroupRail(QWidget):
    """The groups of the sidebar as a dark rail: a click opens the group's first section, the group of the open section is
    the lit square. The last group (System) sits apart at the bottom, as the settings of a desktop app do."""

    W = 76

    def __init__(self) -> None:
        super().__init__()
        self.setFixedWidth(self.W)
        self.buttons: dict[str, QPushButton] = {}
        self._column = QVBoxLayout(self)
        self._column.setContentsMargins(8, 8, 8, 8)
        self._column.setSpacing(12)
        self.top, self.bottom = _Capsule(), _Capsule()
        self._top = QVBoxLayout(self.top)
        self._bottom = QVBoxLayout(self.bottom)
        for inner in (self._top, self._bottom):
            inner.setContentsMargins(7, 9, 7, 9)
            inner.setSpacing(10)
        self._column.addWidget(self.top, 1)
        self._mark = QFrame()
        self._mark.setObjectName("railMark")
        self._mark.setFixedSize(26, 1)
        self._column.addWidget(self._mark, 0, Qt.AlignHCenter)
        self._column.addWidget(self.bottom)
        follow_accent(self, _GroupRail.recolour)  # follows a drone switch (IDEAS_PLAN item 16)

    def recolour(self, colour: str) -> None:
        self.setStyleSheet(self.sheet(colour))

    @staticmethod
    def sheet(colour: str) -> str:
        return design.tint_sheet(f"""
            QPushButton#railButton {{ background: transparent; border: 1px solid transparent; border-radius: 12px; padding: 0; }}
            QPushButton#railButton:hover {{ background: #3a3740; }}
            QPushButton#railButton:checked {{ background: {design.RAIL_ON}; border-color: rgba(255,255,255,30); }}
            QPushButton#railButton:focus {{ border-color: #cac6d1; }}
            QFrame#railMark {{ background: {design.BUTTON_EDGE}; border: none; }}
        """, colour)

    def build(self, groups: list[tuple[str, str]], go) -> None:
        """`groups`: (name, glyph) in sidebar order; `go(name)` opens that group."""
        for i, (name, glyph) in enumerate(groups):
            button = QPushButton()
            button.setObjectName("railButton")
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setFixedSize(46, 46)
            button.setIcon(chrome.glyph_icon(glyph, design.RAIL_INK, 22))
            button.setIconSize(QSize(22, 22))
            button.setToolTip(name)
            button.setAccessibleName(name)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(lambda _=False, n=name: go(n))
            last = i == len(groups) - 1 and len(groups) > 1
            (self._bottom if last else self._top).addWidget(button, 0, Qt.AlignHCenter)
            self.buttons[name] = button
        self._top.addStretch(1)
        self.bottom.setVisible(self._bottom.count() > 0)

    def light(self, group: str) -> None:
        for name, button in self.buttons.items():
            button.setChecked(name == group)
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802 - the pale track the capsules stand in
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QPen

        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(design.tinted(design.EDGE_SOFT)), 1))
        p.setBrush(QColor(design.tinted(design.SURFACE)))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 22, 22)


class SettingsDialog(UtilityDialog):
    """Sections on the left, one page of them on the right. Every setting says in plain words what it does (no hovering
    needed), sliders show their value, the search finds a setting by any word of its text, and a page can be put back to
    the standard values. Nothing is written until Save; the Look page also has Apply, which commits that page alone."""

    look_applied = Signal()  # Apply on the Look page: the settings hold the new look and place, the application shows them
    applied = Signal()  # Apply on any other page: the application takes every change, the window stays open

    CONTROL_W = 280
    SIDE_W, RAIL_W = 236, 70  # the sidebar with its names, and as icons alone when the window is narrow
    NARROW_W = 1040  # under it the dark rail goes and the sidebar becomes icons
    GROUP_GLYPHS = {"Компаньон": "person", "Companion": "person", "Управление": "grid", "Control": "grid",
                    "Модель и медиа": "computer", "Engine & media": "computer", "Система": "settings", "System": "settings"}
    _last_section = 0  # the section that was open last time, for this run of the application

    def __init__(self, settings: Settings, microphones: list[str], voice_status: str, ai_check, parent=None, place: look_page.Place | None = None,
                 hub=None, spot=None) -> None:
        """`ai_check(model)` -> the state of the local model; called on a thread of its own. `place`: the avatar on the
        desktop as it is now, for the previews of the Look and Player pages; `spot()` -> the player as it is now
        (player_spot.Spot, or None without one), for the Player page's, asked again when that page is opened. `hub`
        (live.Hub): the running application; without it there are only the settings, no drones, commands or connections."""
        super().__init__(parent)
        self.setWindowTitle("DroneDesk")
        self.setObjectName("layered")
        self.setStyleSheet(style())
        self.setMinimumSize(900, 580)
        self.settings, self.hub = settings, hub
        self._place = place or look_page.Place(QPixmap(), (170, 220), (settings.ui.x if settings.ui.x is not None else 10 ** 6, settings.ui.y if settings.ui.y is not None else 10 ** 6))
        self._spot_of = spot
        self._spot = self._player_now()
        self._light: set[int] = set()  # the light pages (Look, Player): a desktop in small and a column of settings beside it
        self._ai_check = ai_check
        self._ai_busy = False  # one check at a time
        self._ai_round = 0  # an answer to an older question is not shown
        self._ai_asked = ""  # the model the state on the screen is about
        self._ai_answer = _Answer()
        self._ai_answer.came.connect(self._ai_came)
        self._ai_again = QTimer(self, singleShot=True, interval=3000, timeout=self._check_ai)
        self._mic_testing, self._ticks = False, 0
        self._mic_stop = QTimer(self, singleShot=True, interval=15000, timeout=lambda: self._test_mic(False))
        self._live = QTimer(self, interval=70, timeout=self._tick)
        self._rows: list[tuple[int, QWidget, str]] = []  # (page, the row, its words for the search)
        self._subheads: list[QWidget] = []
        self._cards: list[QWidget] = []
        self._binds: dict[int, list] = {}  # page -> what puts a Settings object's values into its controls
        self._layouts: list[QVBoxLayout] = []
        self._into: QVBoxLayout | None = None  # the card the next settings go into
        self._acting: set[int] = set()  # the pages that act at once: there is nothing to save on them
        self._group = ""  # the sidebar group the next sections go under
        self._wake_words: dict[str, str] = {}  # what was typed for a drone before another one was chosen in this window
        from ..characters import current

        self.character = current(settings.ui.character, settings.ui.avatar)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)  # two panels on a darker ground, as the window of a desktop app
        outer.setSpacing(10)
        self.rail = _GroupRail()
        outer.addWidget(self.rail)
        bar = QWidget()
        bar.setObjectName("side")
        bar.setAttribute(Qt.WA_StyledBackground)
        bar.setFixedWidth(self.SIDE_W)
        self._bar = bar
        self._bar_width = Track(bar, float(self.SIDE_W), lambda v: bar.setFixedWidth(round(v)))
        side = QVBoxLayout(bar)
        side.setContentsMargins(10, 12, 10, 12)
        side.setSpacing(10)
        self.header = None
        if hub is not None:
            self.header = live.DroneHeader(hub)
            self.header.clicked.connect(lambda: self.open_page(self.drones))
            side.addWidget(self.header)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Найти настройку…", "Find a setting…"))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setMinimumHeight(32)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.find)
        self.sections = widgets.SectionList(cards=True)
        self.sections.setSpacing(1)
        self.sections.setIconSize(QSize(19, 19))
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sections.setAccessibleName(T("Разделы", "Sections"))
        self.nothing = QLabel(T("Ничего не нашлось. Попробуйте другое слово.", "Nothing found. Try another word."))
        self.nothing.setProperty("role", "note")
        self.nothing.setWordWrap(True)
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.hide()
        self.meant = QLabel()  # "voice is too quiet" -> which setting that is (IDEAS_PLAN item 17)
        self.meant.setProperty("role", "note")
        self.meant.setWordWrap(True)
        self.meant.hide()
        side.addWidget(self.search)
        side.addWidget(self.meant)
        side.addWidget(self.sections, 1)
        outer.addWidget(bar)

        self.content = _Panel()
        self.content.setObjectName("content")
        inside = QVBoxLayout(self.content)
        inside.setContentsMargins(4, 4, 4, 4)  # square pages stay inside the rounded corners
        inside.setSpacing(0)
        self.pages = QStackedWidget()
        inside.addWidget(self.pages, 1)
        inside.addWidget(self.nothing, 1)
        outer.addWidget(self.content, 1)

        self._group = T("Компаньон", "Companion")
        if hub is not None:
            self._drones()
        self._microphone(microphones)
        self._voice(voice_status)  # how she sounds belongs with how she hears
        self._look()
        self._manner()
        if hub is not None:
            self._group = T("Управление", "Control")
            self._commands()
            self._connections()
            if getattr(hub, "registry", None) is not None:
                self._agent_pages()
        self._group = T("Модель и медиа", "Engine & media")
        self._ai()
        self._player()
        self._group = T("Система", "System")
        self._general()
        self._schedule()  # the calendar and the battery are parts of General, not pages of a few rows each
        self._battery()
        for layout in self._layouts:
            layout.addStretch(1)

        self.footer = QWidget()
        self.footer.setObjectName("footer")
        self.footer.setAttribute(Qt.WA_StyledBackground)
        under = QVBoxLayout(self.footer)
        under.setContentsMargins(24, 0, 20, 14)
        under.setSpacing(12)
        under.addWidget(live.line())
        buttons = QHBoxLayout()
        buttons.setSpacing(12)
        self.foot_note = live.label(name="footNote")
        self.reset = QPushButton(T("Вернуть стандартные", "Restore defaults"))
        self.reset.setProperty("link", True)
        self.reset.setToolTip(T("Только поля этой страницы. Ничего не сохраняется, пока не нажата кнопка сохранения.",
                                "Only this page's fields. Nothing is saved until you save."))
        self.reset.clicked.connect(self.restore_page)
        self.credit = live.label(T("Рисунок персонажа: MegBanned", "Character art by MegBanned"), note=True)
        self.cancel = QPushButton(T("Отмена", "Cancel"))
        self.cancel.clicked.connect(self.reject)
        self.apply_look = QPushButton(T("Применить", "Apply"))  # the Look page: that page alone, enabled only when it changed
        self.apply_look.setToolTip(T("Сохранить место и вид аватара сейчас, не закрывая окно.", "Save the avatar's place and look now, without closing the window."))
        self.apply_look.clicked.connect(self._apply_look)
        self.apply_all = QPushButton(T("Применить", "Apply"))  # every other page: the same button in the same place
        self.apply_all.setToolTip(T("Сохранить изменения сейчас, не закрывая окно.", "Save the changes now, without closing the window."))
        self.apply_all.clicked.connect(self.applied.emit)
        self.save = QPushButton(T("Сохранить", "Save changes"))
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.foot_note)
        buttons.addWidget(self.reset)
        buttons.addStretch(1)
        buttons.addWidget(self.credit)
        for button, main in ((self.cancel, False), (self.apply_look, False), (self.apply_all, False), (self.save, True)):
            button.setProperty("primary", main)
            button.setMinimumSize(96, 36)
            buttons.addWidget(button)
        under.addLayout(buttons)
        inside.addWidget(self.footer)
        for button in self.findChildren(QPushButton):  # Enter in the search or in a field must not save and close the window
            button.setAutoDefault(False)
            button.setDefault(False)
        self._look_changed()

        self._count_sections()
        groups: list[tuple[str, str]] = []
        for i in range(self.sections.count()):
            group = self.sections.item(i).data(widgets.GROUP) or ""
            if group and group not in [g for g, _ in groups]:
                groups.append((group, self.GROUP_GLYPHS.get(group, "list")))
        self.rail.build(groups, self.open_group)
        self.sections.currentRowChanged.connect(self._show)
        self.search.textChanged.connect(self._filter)
        self.sections.setCurrentRow(min(type(self)._last_section, self.sections.count() - 1))
        self._check_ai()
        area = self.screen().availableGeometry() if self.screen() is not None else None
        self.resize(min(1290, int(area.width() * 0.95)) if area else 1290, min(680, int(area.height() * 0.9)) if area else 680)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._show(self.sections.currentRow())
        if self.hub is not None:
            self._live.start()
        page = getattr(self, "permissions_page", None)
        if page is not None and not page._built:  # its 175 rows are made while another page is shown, not when it is opened
            QTimer.singleShot(350, self, lambda: None if page._built else page.build())

    def done(self, result: int) -> None:  # accept, reject, or the window's close button
        self._ai_again.stop()
        self._live.stop()
        self._test_mic(False)
        super().done(result)

    # ------------------------------------------------------------------ the building blocks of a page
    def _page(self, name: str, intro: str = "", icon: str = "settings", card: bool = True, merge: bool = False) -> None:
        """A new section: its line in the sidebar and its page, opened by a title and what the page is about.
        `merge`: no section of its own; a titled card at the end of the page before it (fewer, fuller pages)."""
        if merge:
            self._card(name, intro)
            return
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(28, 18, 24, 12)
        layout.setSpacing(12)
        layout.addWidget(live.label(name, "pageTitle"))
        if intro:
            layout.addWidget(live.label(intro, note=True, wrap=True))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self._section(name, icon, scroll)
        self._layouts.append(layout)
        self._into = None
        if card:
            self._card()

    def _section(self, name: str, icon: str, page: QWidget) -> None:
        self.pages.addWidget(page)
        item = QListWidgetItem(chrome.glyph_icon(icon, size=19), name)
        item.setData(Qt.AccessibleTextRole, name)
        item.setData(widgets.GROUP, self._group)
        item.setData(widgets.GLYPH, icon)
        item.setSizeHint(QSize(0, 38))
        self.sections.addItem(item)

    def _acting_page(self, name: str, icon: str, page: QWidget, words: str) -> None:
        """A page with nothing to save: it takes the whole place, without the buttons under it."""
        self._section(name, icon, page)
        self._layouts.append(QVBoxLayout())  # the pages and their layouts are counted together
        self._acting.add(self._index)
        self._rows.append((self._index, page, f"{name} {words}".lower().replace("ё", "е")))

    def _card(self, title: str = "", hint: str = "", into: QVBoxLayout | None = None) -> QVBoxLayout:
        """A framed group: the settings added from now on go into it."""
        frame = QFrame()
        frame.setObjectName("card")
        column = QVBoxLayout(frame)
        column.setContentsMargins(20, 13, 20, 13)
        column.setSpacing(10)
        if title:
            head = QVBoxLayout()
            head.setSpacing(1)
            head.addWidget(live.label(title, "cardTitle"))
            if hint:
                head.addWidget(live.label(hint, note=True, wrap=True))
            column.addLayout(head)
        (into if into is not None else self._layouts[-1]).addWidget(frame)
        self._cards.append(frame)
        self._into = column
        return column

    @property
    def _index(self) -> int:
        return len(self._layouts) - 1

    def _add(self, row: QWidget, words: str) -> QWidget:
        (self._into if self._into is not None else self._layouts[-1]).addWidget(row)
        self._rows.append((self._index, row, words.lower().replace("ё", "е")))
        return row

    def _bind(self, load) -> None:
        """`load(settings)` fills a control. Run now with the user's settings, and again with the standard ones when the
        page is restored."""
        self._binds.setdefault(self._index, []).append(load)
        load(self.settings)

    @staticmethod
    def _hint(text: str, indent: int = 0) -> QLabel:
        hint = QLabel(text)
        hint.setProperty("role", "note")
        hint.setWordWrap(True)
        hint.setContentsMargins(indent, 0, 0, 0)
        return hint

    def _subhead(self, text: str) -> None:
        self._card(text)

    def _key_row(self, field, label: str, words: str) -> QWidget:
        """A shortcut: its name, the keys, and under them what the field has to say (what to do while it waits, why keys
        were refused)."""
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(3)
        top = QHBoxLayout()
        top.addWidget(QLabel(label), 1)
        top.addWidget(field)
        column.addLayout(top)
        note = self._hint("")
        note.hide()
        column.addWidget(note)

        def say(text: str, kind: str) -> None:
            note.setText(text)
            note.setStyleSheet(f"color: {DANGER};" if kind == "problem" else "")
            note.setVisible(bool(text))

        field.noted.connect(say)
        field.note = note
        return self._add(box, f"{label} {words}")

    def _row(self, label: str, control, hint: str = "", words: str = "") -> QWidget:
        """A name on the left, its control on the right in one column, and under them what the setting does."""
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(12)
        name = QLabel(label)
        name.setWordWrap(True)
        caption = QVBoxLayout()
        caption.setSpacing(3)
        caption.addWidget(name)
        if hint:
            caption.addWidget(self._hint(hint))
        top.addLayout(caption, 1)
        if isinstance(control, QHBoxLayout):
            holder = QWidget()
            control.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(control)
            control = holder
        if not control.accessibleName():
            control.setAccessibleName(label)
        name.setBuddy(control)
        control.setFixedWidth(self.CONTROL_W)
        top.addWidget(control, 0, Qt.AlignTop)
        column.addLayout(top)
        return self._add(box, f"{label} {hint} {words}")

    def _check(self, box: QCheckBox, hint: str = "", indent: bool = False, words: str = "") -> QWidget:
        """A switch and, under it, what it switches. `indent`: it belongs to the switch above it."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(26 if indent else 0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(box)
        if hint:
            column.addWidget(self._hint(hint, 0 if isinstance(box, widgets.Switch) else 26))  # under its words
        return self._add(holder, f"{box.text()} {hint} {words}")

    def _slider_row(self, label: str, slider: QSlider, show, hint: str = "") -> QWidget:
        """A slider with its value next to it: `show(value)` is the text."""
        value = QLabel(show(slider.value()))
        value.setObjectName("value")
        value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        value.setFixedWidth(52)
        slider.valueChanged.connect(lambda v: value.setText(show(v)))
        line = QHBoxLayout()
        line.addWidget(slider, 1)
        line.addWidget(value)
        return self._row(label, line, hint)

    @staticmethod
    def _pick(combo: QComboBox, data) -> None:
        combo.setCurrentIndex(max(0, combo.findData(data)))

    # ------------------------------------------------------------------ the pages
    def _general(self) -> None:
        s = self.settings
        self._page(T("Основное", "General"), T("Язык, формат времени и запуск.", "The language, the clock and starting up."), icon="settings")
        self.language = QComboBox()
        self.language.addItem("Русский", "ru")
        self.language.addItem("English", "en")
        self._pick(self.language, getattr(s.ui, "language", "ru"))  # not restored with the page: a window that changes its language under the hand
        self._row(T("Язык", "Language"), self.language,
                  T("Команды, её реплики, голос и меню. Применяется сразу после сохранения; голос перезагрузится за пару секунд.",
                    "Commands, her lines, the voice and the menus. Applies right after saving; the voice reloads in a few seconds."))
        self.clock_format = QComboBox()
        self.clock_format.addItem(T("Как принято для языка", "As usual for the language"), "auto")
        self.clock_format.addItem(T("24 часа (19:30)", "24-hour (19:30)"), "24h")
        self.clock_format.addItem(T("12 часов (7:30 вечера)", "12-hour (7:30 PM)"), "12h")
        self._bind(lambda v: self._pick(self.clock_format, getattr(v.ui, "clock_format", "auto")))
        self._row(T("Формат времени", "Clock"), self.clock_format,
                  T("Как она называет время. «Как принято»: 24 часа по-русски, 12 часов по-английски.",
                    "How she tells the time. “As usual”: 24-hour in Russian, 12-hour in English."))
        self.autostart = widgets.Switch(T("Запускать вместе с Windows", "Start with Windows"))
        self._bind(lambda v: self.autostart.setChecked(v.start_with_windows))
        self._check(self.autostart, T("DroneDesk будет появляться сам после включения компьютера.", "DroneDesk will appear by itself after the computer starts."),
                    words=T("автозапуск автозагрузка", "autostart startup"))

    # the pages that act at once
    def _drones(self) -> None:
        from .pages import DronesPage

        self.drones = DronesPage(self.hub)
        self.drones.used.connect(lambda _id: self.follow_drone())
        self._acting_page(T("Главная", "Home"), "home", self.drones, T("дрон выбрать сменить персонаж голос послушать", "drone choose switch character voice preview"))

    def _commands(self) -> None:
        from .pages import CommandsPage

        self.commands = CommandsPage(self.hub)
        self.commands.open_connections.connect(lambda: self.open_page(self.connections))
        self._acting_page(T("Команды", "Commands"), "grid", self.commands, T("что она умеет фразы справка", "what she can do phrases help"))

    def _connections(self) -> None:
        from .pages import ConnectionsPage

        self.connections = ConnectionsPage(self.hub)
        self._acting_page(T("Подключения", "Connections"), "link", self.connections, T("google гугл почта календарь диск файлы", "google gmail calendar drive files"))

    def _agent_pages(self) -> None:
        from .agent_pages import ActivityPage, PermissionsPage

        self.permissions_page = PermissionsPage(self.hub)
        self.activity_page = ActivityPage(self.hub)
        # one section: what she may do, and what she did; two views of the same rules
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 14, 0, 0)
        column.setSpacing(0)
        self.agent_views = widgets.Segmented(columns=2, joined=True)
        self.agent_views.addItem(T("Правила", "Rules"), 0)
        self.agent_views.addItem(T("Журнал", "Activity"), 1)
        self.agent_views.setFixedWidth(260)
        top = QHBoxLayout()
        top.setContentsMargins(26, 0, 26, 0)
        top.addWidget(self.agent_views)
        top.addStretch(1)
        column.addLayout(top)
        views = QStackedWidget()
        views.addWidget(self.permissions_page)
        views.addWidget(self.activity_page)
        column.addWidget(views, 1)
        self.agent_views.currentIndexChanged.connect(views.setCurrentIndex)
        self._agent_stack = views
        self._acting_page(T("Разрешения", "Permissions"), "shield", holder,
                          T("разрешения правила можно спросить никогда агент безопасность журнал действия история остановить",
                            "permissions rules allow ask never agent safety activity log history stop"))

    def open_page(self, page: QWidget) -> None:
        stack = getattr(self, "_agent_stack", None)
        if stack is not None and page in (self.permissions_page, self.activity_page):
            self.agent_views.setCurrentIndex(stack.indexOf(page))
        self.sections.setCurrentRow(next(i for i in range(self.pages.count()) if self.pages.widget(i) is page or self.pages.widget(i).isAncestorOf(page)))

    def refresh_connections(self) -> None:
        self.connections.refresh()
        self.commands.refresh_connections()
        self._count_sections()

    def _count_sections(self) -> None:
        """The small numbers in the sidebar: how many phrases she knows, how many services answer. Only what is true now."""
        if self.hub is None:
            return
        from .pages import connector_state

        numbers = {self.commands: self.commands.phrase_count()}
        items = getattr(self.hub.connectors, "items", {}) or {}
        ready = [c for c in items.values() if connector_state(c)[1] == design.OK]
        numbers[self.connections] = len(ready) or ""
        for i in range(self.sections.count()):
            page = self.pages.widget(i)
            if page in numbers:
                self.sections.item(i).setData(widgets.COUNT, numbers[page])

    def follow_drone(self) -> None:
        """Another drone was chosen while the window is open: what is about her, and her colour."""
        from ..characters import BY_ID

        self._wake_words[self.character.id] = self.wake_words.text()
        self.character = BY_ID[self.hub.current()]
        self._name_drone()
        self._load_wake_words(self.settings)
        self.drone_status.refresh()
        if self.header is not None:
            self.header.refresh()
        self.preview.set_place(self.hub.place())
        self._refresh_player_page()  # her picture there too, and the player in her colour
        self._show_size()
        self._look_changed()
        self.commands.recolour()
        self._paint_content()

    def _tick(self) -> None:
        """What moves by itself: the level of the microphone and what the drone is doing."""
        if not self.isVisible():
            return
        page = self.pages.currentWidget()
        self._ticks = (self._ticks + 1) % 40
        if self._ticks == 0 and self.pages.currentIndex() in self._acting:  # every three seconds: a sign-in has finished, say
            self.refresh_connections()
        activity = getattr(self, "activity_page", None)
        if activity is not None and self._ticks % 10 == 0 and (page is activity or page.isAncestorOf(activity)):
            activity.refresh()  # under a second after an action: the log only redraws when it has changed
        if page is self.drones:
            self.drones.tick()
        if self.header is not None and self._ticks % 4 == 0:
            self.header.tick()
        if page is self.drones:
            pass
        elif page.isAncestorOf(self.meter):
            self.drone_status.tick()
            self.meter.feed(self.hub.level() if self._mic_testing else 0.0)

    def _test_mic(self, on: bool) -> None:
        """The level of the microphone for fifteen seconds. Nothing said meanwhile is run."""
        if self.hub is None or on == self._mic_testing:
            return
        problem = self.hub.test_mic(on)
        self._mic_testing = on and not problem
        self._mic_stop.start() if self._mic_testing else self._mic_stop.stop()
        self.mic_test.setText(T("Остановить", "Stop") if self._mic_testing else T("Проверить", "Test mic"))
        self.mic_test.setIcon(chrome.glyph_icon("stop" if self._mic_testing else "play", size=14))
        self.mic_note.setText(problem or (T("Говорите: полоски должны двигаться. Команды сейчас не выполняются.", "Speak: the bars should move. Commands are not run now.")
                                          if self._mic_testing else ""))
        self.mic_note.setVisible(bool(self.mic_note.text()))

    def _microphone(self, microphones: list[str]) -> None:
        s = self.settings
        self._page(T("Голос и микрофон", "Voice Setup"), icon="mic", card=False)
        sides = QHBoxLayout()
        sides.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(16)
        sides.addLayout(left, 1)
        self._layouts[-1].addLayout(sides)

        card = self._card(T("Микрофон", "Microphone"), T("Выберите устройство и насколько тихую речь она слышит.", "Choose your input device and adjust how easily I hear you."), left)
        self.mic = QComboBox()
        self.mic.addItem(T("По умолчанию Windows", "Windows default"), None)
        for name in microphones:
            self.mic.addItem(name, name)
        self.mic.setMinimumHeight(34)
        self.mic.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.mic.setAccessibleName(T("Микрофон", "Microphone"))
        self.mic.setToolTip(T("Смена микрофона применится после перезапуска DroneDesk.", "A change of the microphone applies after DroneDesk restarts."))
        self._bind(lambda v: self._pick(self.mic, v.stt.input_device))
        device = QWidget()
        column = QVBoxLayout(device)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        top = QHBoxLayout()
        top.setSpacing(16)
        top.addWidget(self.mic, 1)
        self.mic_test = QPushButton(T("Проверить", "Test mic"))
        self.mic_test.setIcon(chrome.glyph_icon("play", size=14))
        self.mic_test.setMinimumSize(128, 34)
        self.mic_test.clicked.connect(lambda: self._test_mic(not self._mic_testing))
        top.addWidget(self.mic_test)
        column.addLayout(top)
        level = QHBoxLayout()
        level.setSpacing(14)
        mark = QLabel()
        mark.setPixmap(chrome.glyph_pixmap("mic", TEXT, 20))
        self.meter = live.LevelMeter()
        self.meter.setMaximumWidth(330)
        level.addWidget(mark)
        level.addWidget(self.meter, 1)
        level.addStretch(0)
        column.addLayout(level)
        self.mic_note = live.label(note=True, wrap=True)
        self.mic_note.hide()
        column.addWidget(self.mic_note)
        for w in (self.mic_test, self.meter, mark):
            w.setVisible(self.hub is not None)
        self._add(device, T("микрофон устройство проверить уровень", "microphone input device test level"))
        self.sensitivity = _slider(0, 100, s.stt.sensitivity)
        self._bind(lambda v: self.sensitivity.setValue(v.stt.sensitivity))
        self.sensitivity.setAccessibleName(T("Чувствительность", "Sensitivity"))
        sense = QWidget()
        sense.setToolTip(T("Выше — слышит тихую речь, но и шум. Ниже — говорить громче.",
                           "Higher hears quiet speech, and more noise. Lower: speak up."))
        row = QHBoxLayout(sense)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        value = QLabel(f"{self.sensitivity.value()}%")
        value.setFixedWidth(40)
        self.sensitivity.valueChanged.connect(lambda v: value.setText(f"{v}%"))
        row.addWidget(QLabel(T("Чувствительность", "Sensitivity")))
        row.addWidget(self.sensitivity, 1)
        row.addWidget(value)
        self._add(sense, T("чувствительность шум тихая речь", "sensitivity noise quiet speech"))
        self.max_phrase = _slider(3, 10, int(round(s.stt.max_phrase_s)))
        self._bind(lambda v: self.max_phrase.setValue(int(round(v.stt.max_phrase_s))))
        self.max_phrase.setAccessibleName(T("Длина команды", "Command length"))
        cap = QWidget()
        cap.setToolTip(T('В шумной комнате через столько секунд она перестаёт слушать и выполняет услышанное.', 'In a noisy room she stops listening after this many seconds and acts on what she heard.'))
        row = QHBoxLayout(cap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(18)
        seconds = QLabel(T(f"{self.max_phrase.value()} с", f"{self.max_phrase.value()} s"))
        seconds.setFixedWidth(40)
        self.max_phrase.valueChanged.connect(lambda v: seconds.setText(T(f"{v} с", f"{v} s")))
        row.addWidget(QLabel(T("Длина команды", "Command length")))
        row.addWidget(self.max_phrase, 1)
        row.addWidget(seconds)
        self._add(cap, T("длина команды шум таймер секунды слушать", "command length noise timer seconds listen"))

        card = self._card(T("Имя", "Wake word"), " ", left)
        self._wake_hint = card.itemAt(0).layout().itemAt(1).widget()
        self.voice_wake = widgets.Switch()
        self._bind(lambda v: self.voice_wake.setChecked(v.wake.enabled))
        self._check(self.voice_wake, words=T("просыпаться по имени позвать", "wake on her name call"))
        card.addWidget(live.line())
        self.hotkey = widgets.KeyField()
        self._bind(lambda v: self.hotkey.setText(v.wake.hotkey))
        self._key_row(self.hotkey, T("Голосовая команда", "Voice command"),
                      T("горячая клавиша сочетание позвать слушать", "hotkey keyboard shortcut call listen"))
        card.addWidget(live.line())
        self.chat_hotkey = widgets.KeyField()  # the typing box by her (ui/type_box.py; chat.hotkey in the settings)
        self._bind(lambda v: self.chat_hotkey.setText(v.chat.hotkey))
        self._key_row(self.chat_hotkey, T("Написать команду", "Type a command"),
                      T("чат горячая клавиша написать текстом поле", "chat hotkey type text box"))
        card.addWidget(live.line())
        self.tune = QPushButton(T("Подобрать по моему голосу", "Tune to my voice"))
        self.tune.setProperty("link", True)
        self.tune.setCursor(Qt.PointingHandCursor)
        self.tune.clicked.connect(self._tune)
        if self.hub is not None:
            self._add(self.tune, T("подобрать имя по голосу", "tune her name to my voice"))
            card.addWidget(live.line())
        self.advanced = QPushButton(T("Дополнительно", "Advanced"))
        self.advanced.setProperty("link", True)
        self.advanced.setCheckable(True)
        self.advanced.setStyleSheet(design.tint_sheet(f"color: {TEXT};"))
        self.advanced.toggled.connect(self._open_advanced)
        card.addWidget(self.advanced)
        self._details = QWidget()
        details = QVBoxLayout(self._details)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(13)
        self._into = details
        self._known = live.label(wrap=True)
        self._row(T("На что она откликается", "What she answers to"), self._known,
                  T("Имена других дронов её не будят.", "Other drones' names don't wake her."))
        self.wake_words = QLineEdit()
        self.wake_words.setPlaceholderText(T("слова через запятую", "words, separated by commas"))
        self._bind(self._load_wake_words)
        self._row(T("Свои варианты имени", "Your own forms of the name"), self.wake_words,
                  T("Если она не откликается: впишите через запятую, как ещё можно её звать. Только для этого дрона.",
                    "If she doesn't respond: type, separated by commas, what else she may be called. Only for this drone."))
        self._learned = live.label(wrap=True)
        self._row(T("Подобрано по вашему голосу", "Tuned to your voice"), self._learned)
        card.addWidget(self._details)
        self._open_advanced(False)
        self._name_drone()
        self._dictation_card(left)
        left.addStretch(1)
        if self.hub is not None:
            self.drone_status = live.DroneStatus(self.hub)
            sides.addWidget(self.drone_status, 0, Qt.AlignTop)

    def _dictation_card(self, column: QVBoxLayout) -> None:
        """Dictation anywhere (dronedesk/dictation.py): on or off, its language, the user's own words, its chime."""
        self._card(T("Диктовка", "Dictation"),
                   T("Держите клавиши диктовки и говорите: отпустите — слова появятся там, где курсор. Короткое нажатие — "
                     "диктовка до следующего нажатия. Esc — отмена.",
                     "Hold the dictation keys and speak; let go and the words appear where the cursor is. A short tap "
                     "dictates until the next tap. Esc cancels."), column)
        self.dictation_on = widgets.Switch(T("Диктовка в любом окне", "Dictation in any window"))
        self._bind(lambda v: self.dictation_on.setChecked(v.dictation.enabled))
        self._check(self.dictation_on, T("Слова вставляются через буфер обмена, а он потом возвращается как был; в историю "
                                         "буфера они не попадают. Пока вы диктуете, команды не выполняются.",
                                         "The words go in through the clipboard, which is then put back as it was; they "
                                         "stay out of the clipboard history. Nothing you say is a command meanwhile."),
                    words=T("диктовка буфер обмена", "dictation clipboard"))
        self.dictation_hotkey = widgets.KeyField()
        self._bind(lambda v: self.dictation_hotkey.setText(v.dictation.hotkey))
        self._key_row(self.dictation_hotkey, T("Клавиши диктовки", "Dictation keys"),
                      T("диктовка надиктовать текст курсор горячая клавиша", "dictation dictate text cursor hotkey"))
        self.dictation_on.toggled.connect(self.dictation_hotkey.setEnabled)
        self.dictation_hotkey.setEnabled(self.dictation_on.isChecked())
        # The three never share keys: the field refuses them with the reason, instead of Save quietly keeping the old ones.
        from .hotkey import hotkey_label

        def taken(spec: str, *others: tuple) -> str:
            for field_, ru, en in others:
                if spec == field_.text():
                    return T(f"{hotkey_label(spec)} уже {ru}. Выберите другие клавиши.", f"{hotkey_label(spec)} already {en}. Choose other keys.")
            return ""

        calls = (self.hotkey, "зовёт её голосом", "calls her by voice")
        types = (self.chat_hotkey, "открывает поле для команды", "opens the typing box")
        dictates = (self.dictation_hotkey, "включает диктовку", "starts dictation")
        self.hotkey.check = lambda spec: taken(spec, types, dictates)
        self.chat_hotkey.check = lambda spec: taken(spec, calls, dictates)
        self.dictation_hotkey.check = lambda spec: taken(spec, calls, types)
        self.dictation_language = widgets.Segmented(columns=3, joined=True)
        for value, ru, en in (("auto", "Сама", "Auto"), ("ru", "Русский", "Russian"), ("en", "Английский", "English")):
            self.dictation_language.addItem(T(ru, en), value)
        self._bind(lambda v: self._pick(self.dictation_language, v.dictation.language))
        self._row(T("Язык диктовки", "Dictation language"), self.dictation_language,
                  T("«Сама»: язык узнаётся по звуку.", "Auto: the language is told from the sound."))
        self.dictation_words = QLineEdit()
        self.dictation_words.setPlaceholderText(T("например: Узи, Дронедеск, Kubernetes", "for example: Uzi, DroneDesk, Kubernetes"))
        self._bind(lambda v: self.dictation_words.setText(", ".join(v.dictation.words or [])))
        self._row(T("Ваши слова", "Your words"), self.dictation_words,
                  T("Имена и термины через запятую: похожее на них пишется так, как здесь. Числа не меняются никогда.",
                    "Names and terms, separated by commas: what sounds close is written your way. Numbers are never changed."))
        self.dictation_sounds = widgets.Switch(T("Тихий звук в начале и в конце", "A soft sound at the start and the end"))
        self._bind(lambda v: self.dictation_sounds.setChecked(v.dictation.sounds))
        self._check(self.dictation_sounds, words=T("диктовка звук", "dictation sound chime"))

    def _open_advanced(self, on: bool) -> None:
        self._details.setVisible(on)
        self.advanced.setIcon(chrome.glyph_icon("up" if on else "down", size=14))

    def _name_drone(self) -> None:
        """The words of the voice page that are about the active drone."""
        c = self.character
        self._wake_hint.setText(T(f"Как позвать дрона: по имени «{c.call_name}» или сочетанием клавиш.", f"Set the wake word and a quick keyboard shortcut to start talking to {c.display_name}."))
        self.voice_wake.setText(T(f"Просыпаться по имени «{c.call_name}»", f"Wake on “{c.call_name}”"))
        self._known.setText(", ".join(dict.fromkeys((*c.en_wake_words, *c.en_aliases) if i18n.en() else (*c.wake_words, *c.aliases))))
        learned = self.settings.wake.learned.get(c.id, []) if isinstance(self.settings.wake.learned, dict) else []
        self._learned.setText(", ".join(learned) if learned else T("пока ничего", "nothing yet"))

    def _load_wake_words(self, v: Settings) -> None:
        c = self.character
        typed = self._wake_words.get(c.id) if v is self.settings else None
        self.wake_words.setText(typed if typed is not None else ", ".join(v.wake.extra.get(c.id, []) if c.id != "nori" else v.wake.strong))

    def _tune(self) -> None:
        self._test_mic(False)
        self.hub.tune()
        self._name_drone()

    def _voice(self, voice_status: str) -> None:
        s = self.settings
        self._page(T("Голос", "Her voice"), T("Как она звучит.", "How she sounds."), icon="volume", merge=True)
        self.speed = _slider(70, 150, int(s.voice.speed * 100))
        self._bind(lambda v: self.speed.setValue(int(v.voice.speed * 100)))
        self._slider_row(T("Скорость речи", "Speech speed"), self.speed, lambda v: f"×{v / 100:.2f}",
                         T("×1.00 — обычная. Больше — быстрее, меньше — медленнее.", "×1.00 is normal. More is faster, less is slower."))
        self.volume = _slider(10, 100, int(s.voice.volume * 100))
        self._bind(lambda v: self.volume.setValue(int(v.voice.volume * 100)))
        self._slider_row(T("Громкость голоса", "Voice volume"), self.volume, lambda v: f"{v} %",
                         T("Только её голос. Общая громкость Windows не меняется.", "Her voice only. The Windows volume does not change."))
        from .. import io_mode, tiers

        # docs/V3_PLAN.md Part A: how the user talks to her and how she answers. What a mode does not use leaves memory.
        self.io_input = widgets.Segmented(columns=3, joined=True)
        self.io_output = widgets.Segmented(columns=3, joined=True)
        for combo, kind in ((self.io_input, "input"), (self.io_output, "output")):
            for value in io_mode.MODES:
                combo.addItem(io_mode.label(kind, value), value)
        self._bind(lambda v: self._pick(self.io_input, io_mode.input_mode(v)))
        self._bind(lambda v: self._pick(self.io_output, io_mode.output_mode(v)))
        self._pair(T("Как я говорю", "How I talk"), self.io_input,
                   T("Голосом: её имя и горячая клавиша. Текстом: окно ввода, распознавание речи не загружается (около 2,7 ГБ "
                     "памяти свободны). Голос и текст: и так и так.",
                     "Voice: her name and the hotkey. Text: you type; speech recognition is not loaded (about 2.7 GB of "
                     "memory stays free). Voice and text: either."))
        self._pair(T("Как она отвечает", "How she answers"), self.io_output,
                   T("Голосом: она говорит, облачко показывает текст. Текстом: только текст, голоса не загружаются (около "
                     "1,6 ГБ свободны); таймеры показываются. Голос и текст: говорит, и текст остаётся.",
                     "Voice: she speaks, the bubble shows the words. Text: words only, no voice is loaded (about 1.6 GB "
                     "stays free); timers are shown. Voice and text: she speaks and the text stays."))
        self.night_text = widgets.Switch(T("Ночью отвечать текстом", "At night, answer in text"))
        self._bind(lambda v: self.night_text.setChecked(getattr(v.io, "night_text", False)))
        self._check(self.night_text, T("С 23:00 до 5:00 (когда включена ночная тишина) ответы только показываются.",
                                       "From 23:00 to 5:00 (with night quiet on) answers are only shown."),
                    words=T("ночь тишина текст", "night quiet text"))

        self.tier = widgets.Segmented(columns=4, joined=True)
        for name in tiers.CHOICES:
            self.tier.addItem(T(*tiers.label(name)), name)
        self._bind(lambda v: self._pick(self.tier, v.performance.tier))
        found = s.performance.detected if s.performance.detected in tiers.NAMES else "light"
        self._pair(T("Производительность", "Performance"), self.tier,
                   T(f"Лёгкий: быстрые голоса (Piper и RVC), меньше памяти. Средний и Высокий: живые голоса с эмоциями "
                     f"(Chatterbox, XTTS), им нужен мощный компьютер. Авто для этого ПК: {tiers.label(found)[0]}.",
                     f"Light: fast voices (Piper and RVC), less memory. Medium and High: expressive voices "
                     f"(Chatterbox, XTTS) for a strong PC. Auto on this PC: {tiers.label(found)[1]}."))
        self._subhead(T("Сведения", "About"))
        engine = {"xtts": T("XTTS-v2 (голос дрона)", "XTTS-v2 (Russian only; RVC speaks in English)"),
                  "rvc": T("RVC (голос дрона)", "RVC (drone voice)")}.get(s.voice.backend) or _piper_words(s.voice.model_path)
        self._row(T("Чем озвучивается", "Voiced by"), QLabel(engine))
        status = QLabel(voice_status)
        status.setWordWrap(True)
        self._row(T("Состояние голоса", "Voice status"), status)

    def _manner(self) -> None:
        s = self.settings
        self._page(T("Характер", "Manner"), T("Сколько она говорит сама, без вашей просьбы.", "How much she says on her own, unasked."), icon="smile")
        self.idle_remarks = widgets.Switch(T("Реплики от себя, когда долго тихо", "Her own remarks when it's quiet for long"))
        self._bind(lambda v: self.idle_remarks.setChecked(v.ui.idle_remarks))
        self._check(self.idle_remarks, T("Раз в 15–30 минут одна фраза в облачке над аватаром.", "One line in the bubble over the avatar every 15–30 minutes."))
        self.idle_voice = widgets.Switch(T("Произносить их вслух", "Say them out loud"))
        self._bind(lambda v: self.idle_voice.setChecked(v.ui.idle_voice))
        self._check(self.idle_voice, T("Иначе такие реплики только показываются, без звука.", "Otherwise such remarks are only shown, without sound."), indent=True)
        self.idle_remarks.toggled.connect(self.idle_voice.setEnabled)
        self.idle_voice.setEnabled(self.idle_remarks.isChecked())
        self.distractions = QLineEdit()
        self.distractions.setMinimumHeight(40)
        self.distractions.setPlaceholderText(T("например: YouTube, Steam, TikTok", "for example: YouTube, Steam, TikTok"))
        self._bind(lambda v: self.distractions.setText(", ".join(v.focus.distractions)))
        self._pair(T("Что отвлекает в фокусе", "Distractions in focus"), self.distractions,
                   T("«Фокус на 50 минут»: она молчит, а если впереди окажется что-то из этого списка, один раз мягко "
                     "напомнит. Сама ничего не закрывает.",
                     "“Focus for 50 minutes”: she stays quiet, and if a window from this list comes to the front she "
                     "gently says so once. She never closes anything herself."))
        self.easter_eggs = widgets.Switch(T("Пасхалки", "Easter eggs"))
        self._bind(lambda v: self.easter_eggs.setChecked(v.ui.easter_eggs))
        self._check(self.easter_eggs, T("Секретные фразы и реакция на частые клики по аватару.", "Secret phrases and reactions to many clicks on the avatar."),
                    words=T("сюрпризы секреты", "surprises secrets"))
        self.egg_minimal = widgets.Switch(T("Только в ответ на прямую фразу", "Only in answer to a direct phrase"))
        self._bind(lambda v: self.egg_minimal.setChecked(getattr(v.ui, "egg_mode", "full") == "minimal"))
        self._check(self.egg_minimal, T("Минимум вмешательств: сама она ничего неожиданного не делает.", "Minimal: she does nothing unexpected by herself."), indent=True)
        self.easter_eggs.toggled.connect(self.egg_minimal.setEnabled)
        self.egg_minimal.setEnabled(self.easter_eggs.isChecked())
        self.night_quiet = widgets.Switch(T("Ночью говорить меньше", "Say less at night"))
        self._bind(lambda v: self.night_quiet.setChecked(getattr(v.ui, "night_quiet", True)))
        self._check(self.night_quiet, T("С 23:00 до 5:00: никаких реплик от себя, ответы короче.", "From 11 PM to 5 AM: no remarks of her own, shorter answers."))
        self.usage_stats = widgets.Switch(T("Считать, что я открываю", "Count what I open"))
        self._bind(lambda v: self.usage_stats.setChecked(getattr(v.ui, "usage_stats", False)))
        self._check(self.usage_stats, T("Раз в неделю она расскажет, чем вы пользовались чаще. Хранятся только названия, и только на этом компьютере.",
                                        "Once a week she tells what you used most. Only names are kept, and only on this computer."),
                    words=T("статистика", "statistics stats"))

    def _ai(self) -> None:
        s = self.settings
        self._page(T("Разговор (ИИ)", "Local conversation"), icon="chat", card=False)
        self._ai_index = self._index
        self._layouts[-1].setSpacing(20)
        self.ai_enabled = widgets.Switch()
        self.ai_enabled.setAccessibleName(T("Локальная модель", "Use local model"))
        self._bind(lambda v: self.ai_enabled.setChecked(v.ai.enabled))
        self._pair(T("Локальная модель", "Use local model"), self.ai_enabled,
                   T("Для разговора и просьб своими словами. Работает на этом ПК через Ollama, ничего не уходит в интернет.",
                     "For talk and requests in your own words. Runs on this PC through Ollama; nothing goes online."))

        self.ai_box = QFrame()
        self.ai_box.setObjectName("aiBox")
        row = QHBoxLayout(self.ai_box)
        row.setContentsMargins(20, 15, 20, 16)
        row.setSpacing(16)
        words = QVBoxLayout()
        words.setSpacing(5)
        self.ai_status = QLabel()
        self.ai_advice = QLabel()
        self.ai_advice.setWordWrap(True)
        self.ai_advice.setTextInteractionFlags(Qt.TextSelectableByMouse)  # the command for the terminal can be copied
        words.addWidget(self.ai_status)
        words.addWidget(self.ai_advice)
        row.addLayout(words, 1)
        self.ai_again = QPushButton(T("Проверить снова", "Check again"))
        self.ai_again.setAutoDefault(False)
        self.ai_again.setMinimumHeight(38)
        self.ai_again.clicked.connect(self._check_ai)
        row.addWidget(self.ai_again, 0, Qt.AlignVCenter)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(18)
        column.addWidget(self.ai_box)
        still = live.label(T("Обычные голосовые команды работают и без модели.", "Voice commands are available."), "aiStill")
        still.setStyleSheet(design.tint_sheet(f"color: {DIM}; font-size: 11pt;"))
        column.addWidget(still)
        self._add(holder, T("состояние модели проверить ollama голосовые команды", "model status check ollama voice commands"))
        self._layouts[-1].addWidget(live.line(strong=True))

        self.ai_model = QLineEdit()
        self.ai_model.setMinimumHeight(40)
        self._bind(lambda v: self.ai_model.setText(v.ai.model))
        self._pair(T("Модель Ollama", "Ollama model"), self.ai_model,
                   T("Название модели, как в Ollama. Не меняйте, если всё работает.", "The model's name as in Ollama. Leave it if everything works."))
        self.ai_model.editingFinished.connect(lambda: self._check_ai() if self.ai_model.text().strip() != self._ai_asked else None)
        self.ai_remember = widgets.Switch()
        self._bind(lambda v: self.ai_remember.setChecked(v.ai.remember_chat))
        self._pair(T("Помнить разговор", "Keep chat history"), self.ai_remember,
                   T("Последние реплики сохраняются на этом компьютере. Пароли и ключи в историю не попадают.",
                     "The last lines are kept on this computer. Passwords and keys never get into the history."))
        self.ai_enabled.toggled.connect(self.ai_model.setEnabled)
        self.ai_enabled.toggled.connect(lambda _on: self._check_ai())
        self.ai_model.setEnabled(self.ai_enabled.isChecked())
        self._agent_settings()

    def _agent_settings(self) -> None:
        """The agent's part of the AI page: on or off, what hands a request to it, how many steps, the activity log."""
        self._layouts[-1].addWidget(live.line(strong=True))
        self._add(live.label(T("Агент", "Agent"), "cardTitle"), T("агент задачи шаги", "agent tasks steps"))
        self._add(live.label(T('Задачи в несколько шагов, по правилам «Разрешений». Например: «сделай тише и напомни через час позвонить папе».', 'Tasks of several steps, under the Permissions rules. For example: “turn it down and remind me in an hour to call Dad”.'), note=True, wrap=True),
                  T("агент задача несколько шагов разрешения", "agent task several steps permissions"))
        self.agent_enabled = widgets.Switch()
        self._bind(lambda v: self.agent_enabled.setChecked(v.agent.enabled))
        self._pair(T("Агент", "Agent"), self.agent_enabled,
                   T('Просьбы из нескольких шагов и непонятые командами выполняет агент.', "Requests of several steps, and ones the commands don't understand, go to the agent."))
        self.agent_backend = widgets.Segmented(columns=2, joined=True)
        self.agent_backend.addItem(T("Локально", "Local"), "local")
        self.agent_backend.addItem(T("Облако (Claude)", "Cloud (Claude)"), "cloud")
        self._bind(lambda v: self._pick(self.agent_backend, v.agent.backend))
        self._pair(T("Где думает", "Where it thinks"), self.agent_backend,
                   T('Локально — Ollama на этом ПК, ничего не уходит в интернет. Облако — Claude: умнее, но текст задачи и результаты шагов уходят Anthropic, платно, по вашему ключу. Действия в обоих случаях выполняются здесь.', 'Local: Ollama on this PC, nothing goes online. Cloud: Claude, smarter, but the task and step results go to Anthropic, paid, on your key. Actions run here either way.'))
        self.agent_model = QLineEdit()
        self.agent_model.setMinimumHeight(40)
        self.agent_model.setPlaceholderText(T("как у разговора", "same as the conversation"))
        self._bind(lambda v: self.agent_model.setText(v.agent.model))
        local_rows = [self._pair(T("Модель для сложных задач", "Model for hard tasks"), self.agent_model,
                                 T("Несколько действий, чтение страниц и документов, код. Пусто: модель разговора.",
                                   "Several actions, reading pages and documents, code. Empty: the conversation's model."))]
        self.agent_fast = QLineEdit()
        self.agent_fast.setMinimumHeight(40)
        self.agent_fast.setPlaceholderText(T("та же", "the same"))
        self._bind(lambda v: self.agent_fast.setText(v.agent.fast_model))
        local_rows.append(self._pair(T("Быстрая модель для простых", "Fast model for simple tasks"), self.agent_fast,
                                     T("Одно действие, читать ничего не нужно: например qwen3:1.7b. Ошибётся — задачу "
                                       "доделает модель для сложных.",
                                       "One action, nothing to read first: for example qwen3:1.7b. If it fumbles, the model "
                                       "for hard tasks finishes the task.")))
        self._backend_rows = (local_rows, self._cloud_rows())
        self.agent_backend.currentIndexChanged.connect(lambda _i: self._show_backend())
        self._show_backend()
        self.agent_steps = QSpinBox()
        self.agent_steps.setRange(1, 12)
        self.agent_steps.setMinimumHeight(40)
        self._bind(lambda v: self.agent_steps.setValue(max(1, min(12, int(v.agent.max_steps)))))
        self._pair(T("Шагов в задаче", "Steps per task"), self.agent_steps,
                   T("Сколько действий агент делает в одной задаче, потом останавливается и говорит, что сделал.",
                     "How many actions the agent takes in one task; then it stops and says what it did."))
        self.agent_speed = widgets.Segmented(columns=3, joined=True)
        from ..hands import SPEED_NAMES

        for key, (ru, en) in SPEED_NAMES.items():
            self.agent_speed.addItem(T(ru, en), key)
        self._bind(lambda v: self._pick(self.agent_speed, v.agent.speed))
        self._pair(T("Скорость рук на экране", "Hand speed on screen"), self.agent_speed,
                   T("Как быстро она нажимает и печатает за тебя. Каждую цель она сначала показывает; двинешь мышь — "
                     "она ждёт, Esc два раза — стоп.",
                     "How fast she clicks and types for you. She shows each target first; move the mouse and she waits, "
                     "Esc twice stops her."))
        self.agent_log = widgets.Switch()
        self._bind(lambda v: self.agent_log.setChecked(v.agent.activity_log))
        self._pair(T("Журнал действий", "Activity log"), self.agent_log,
                   T("Каждое действие, кто его попросил и чем кончилось, на странице «Журнал». Хранится на этом компьютере 30 дней.",
                     "Every action, who asked for it and how it ended, on the Activity page. Kept on this computer for 30 days."))
        for control in (self.agent_backend, self.agent_model, self.agent_fast, self.agent_steps, self.agent_speed):
            self.agent_enabled.toggled.connect(control.setEnabled)
            control.setEnabled(self.agent_enabled.isChecked())

    def _cloud_rows(self) -> list[QWidget]:
        """The cloud's key and models. The key goes straight to Windows Credential Manager, never into settings.json; the
        field shows only whether one is kept."""
        from ..agent import cloud

        self.cloud_key = QLineEdit()
        self.cloud_key.setMinimumHeight(40)
        self.cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.cloud_key_state = QLabel()
        self.cloud_key_state.setStyleSheet(design.tint_sheet(f"color: {DIM};"))
        forget = QPushButton(T("Удалить ключ", "Remove key"))
        forget.clicked.connect(self._forget_cloud_key)
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        line.addWidget(self.cloud_key, 1)
        line.addWidget(forget)
        self._show_key_state(bool(cloud.load_key()))
        rows = [self._pair(T("Ключ Anthropic", "Anthropic key"), holder,
                           T('Ключ с console.anthropic.com. Хранится в диспетчере учётных данных Windows, не в настройках. Пусто — ключ не меняется.', 'A key from console.anthropic.com. Kept in Windows Credential Manager, never in the settings. Empty keeps the saved key.')),
                self._add(self.cloud_key_state, T("ключ anthropic облако", "key anthropic cloud"))]
        self.cloud_model = QLineEdit()
        self.cloud_model.setMinimumHeight(40)
        self._bind(lambda v: self.cloud_model.setText(v.agent.cloud_model))
        rows.append(self._pair(T("Модель для сложных задач", "Model for hard tasks"), self.cloud_model,
                               T("Например claude-opus-5-5.", "For example claude-opus-5-5.")))
        self.cloud_fast = QLineEdit()
        self.cloud_fast.setMinimumHeight(40)
        self.cloud_fast.setPlaceholderText(T("та же", "the same"))
        self._bind(lambda v: self.cloud_fast.setText(v.agent.cloud_fast_model))
        rows.append(self._pair(T("Быстрая модель для простых", "Fast model for simple tasks"), self.cloud_fast,
                               T("Например claude-haiku-5-5: дешевле и быстрее. Пусто: модель для сложных во всём.",
                                 "For example claude-haiku-5-5: cheaper and faster. Empty: the hard-task model for everything.")))
        if not cloud.available():
            for control in (self.cloud_key, self.cloud_model, self.cloud_fast, forget):
                control.setEnabled(False)
            self.cloud_key_state.setText(T("Пакет anthropic не установлен.", "The anthropic package isn't installed."))
        return rows

    def _show_key_state(self, kept: bool) -> None:
        self.cloud_key.setPlaceholderText(T("ключ сохранён", "a key is saved") if kept else T("вставьте ключ", "paste the key"))
        self.cloud_key_state.setText(T("Ключ сохранён в Windows.", "A key is saved in Windows.") if kept
                                     else T("Ключа нет.", "No key yet."))

    def _forget_cloud_key(self) -> None:
        from ..agent import cloud

        try:
            cloud.forget_key()
        except Exception:  # noqa: BLE001 - nothing kept is the same as removed
            pass
        self.cloud_key.clear()
        self._show_key_state(False)

    def _show_backend(self, hide_only: bool = False) -> None:
        """Only the chosen side's rows. hide_only: after a search, which already decided what of the chosen side shows."""
        local_rows, cloud_rows = self._backend_rows
        cloud = self.agent_backend.currentData() == "cloud"
        for row in (local_rows if cloud else cloud_rows):
            row.setVisible(False)
        if not hide_only:
            for row in (cloud_rows if cloud else local_rows):
                row.setVisible(True)

    def _pair(self, name: str, control: QWidget, hint: str) -> QWidget:
        """A name with its control beside it, as wide as the column (segmented choices and fields that need the room), and
        under them what it does, in words: the same row as everywhere else (_row, _check). It used to have a label of its
        own size, a switch in the middle of the row and the explanation only in a tooltip (design pass, 2026-12-25)."""
        control.setAccessibleName(name)
        control.setAccessibleDescription(hint)
        if isinstance(control, widgets.Switch):
            control.setText(name)  # a switch carries its own words and sits at the right, like every other switch row
            return self._check(control, hint)
        box = QWidget()
        column = QVBoxLayout(box)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        row = QHBoxLayout()
        row.setSpacing(12)
        words = QLabel(name)
        words.setFixedWidth(210)
        words.setWordWrap(True)  # a long Russian name takes two lines instead of being cut
        words.setBuddy(control)
        row.addWidget(words)
        row.addWidget(control, 1)
        column.addLayout(row)
        if hint:
            column.addWidget(self._hint(hint))
        return self._add(box, f"{name} {hint}")

    def _look(self) -> None:
        box = self._look_box = QWidget()
        box.setObjectName("lookBox")
        box.setAttribute(Qt.WA_StyledBackground)
        sides = QHBoxLayout(box)
        sides.setContentsMargins(0, 0, 0, 0)
        sides.setSpacing(0)
        self._section(T("Внешний вид", "Appearance"), "palette", box)
        self._layouts.append(QVBoxLayout())
        self._look_index = self._index
        self._light.add(self._index)

        left = QVBoxLayout()
        left.setContentsMargins(20, 20, 20, 18)
        self.preview = look_page.DesktopPreview(self._place)
        left.addWidget(self.preview)
        sides.addLayout(left, 1)
        edge = QFrame()
        edge.setObjectName("rule")
        edge.setFixedWidth(1)
        sides.addWidget(edge)

        panel = QWidget()
        panel.setFixedWidth(322)
        column = QVBoxLayout(panel)
        column.setContentsMargins(20, 22, 18, 18)
        column.setSpacing(14)
        column.addWidget(live.label(T("Внешний вид", "Appearance"), "pageTitle"))
        column.addSpacing(6)
        column.addWidget(live.label(T("Анимация", "Animation"), "lookLabel"))
        self.animation = widgets.Segmented(joined=True)
        for name, value in ((T("Яркая", "Vivid"), "enhanced"), (T("Обычная", "Normal"), "full"), (T("Мягкая", "Subtle"), "reduced"), (T("Выкл.", "Off"), "off")):
            self.animation.addItem(name, value)
        self._bind(lambda v: self._pick(self.animation, v.ui.animation))
        column.addWidget(self.animation)
        column.addSpacing(10)
        self.on_top = widgets.Switch(T("Поверх всех окон", "Always on top"), light=True)
        self._bind(lambda v: self.on_top.setChecked(v.ui.always_on_top))
        column.addWidget(self.on_top)
        self.intro_on_start = widgets.Switch(T("Заставка при запуске", "Startup intro"), light=True)
        self._bind(lambda v: self.intro_on_start.setChecked(v.ui.intro_on_start))
        column.addWidget(self.intro_on_start)
        self.intro_note = self._hint("")
        column.addWidget(self.intro_note)
        column.addSpacing(6)
        self._sizes(column)
        column.addStretch(1)
        panel.setObjectName("lookPanel")
        scroll = QScrollArea()  # a low window
        scroll.setObjectName("lookScroll")
        scroll.setStyleSheet(design.tint_sheet("QScrollArea#lookScroll, QWidget#lookPanel { background: transparent; border: none; }"))
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(330)
        scroll.setWidget(panel)
        sides.addWidget(scroll)
        self._rows.append((self._index, box, T("внешний вид аватар анимация яркая обычная мягкая сдержанная выключена батарея поверх всех окон заставка при запуске место угол рабочий стол монитор размер больше меньше масштаб аватара",
                                              "look appearance avatar animation vivid normal subtle off battery always on top startup intro place corner desktop monitor size bigger smaller scale avatar")))
        # The standard place is the bottom right corner of the main monitor, as on the first start.
        self._bind(lambda v: None if v is self.settings else self.preview.to_standard())
        self.animation.currentIndexChanged.connect(self._look_changed)
        self.on_top.toggled.connect(self._look_changed)
        self.intro_on_start.toggled.connect(self._look_changed)
        self.preview.moved.connect(self._look_changed)
        self._show_size()

    def _sizes(self, column) -> None:
        """How large each drone is (the player's size is on its own page, beside its picture)."""
        from ..characters import ROSTER

        column.addWidget(live.label(T("Размер", "Size"), "lookLabel"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        self.sizes: dict[str, QSlider] = {}  # avatar folder -> her size

        def add(name: str, limits: tuple[int, int], read) -> QSlider:
            slider = _slider(limits[0], limits[1], read(self.settings))
            slider.setSingleStep(5)
            slider.setPageStep(10)
            slider.setAccessibleName(T("Размер: ", "Size: ") + name)
            shown = QLabel(f"{slider.value()} %")
            shown.setObjectName("value")
            shown.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            shown.setFixedWidth(46)
            slider.valueChanged.connect(lambda v: shown.setText(f"{v} %"))
            slider.valueChanged.connect(self._size_changed)
            self._bind(lambda v: slider.setValue(read(v)))
            row = grid.rowCount()
            for i, part in enumerate((QLabel(name), slider, shown)):
                grid.addWidget(part, row, i)
            return slider

        for c in ROSTER:
            folder = self.settings.ui.avatar if c.id == self.character.id and self.settings.ui.avatar else c.avatar
            if folder and folder not in self.sizes:
                self.sizes[folder] = add(c.display_name, AVATAR_SIZES, lambda v, f=folder: v.ui.size_of(f))
        column.addLayout(grid)
        self.size_note = self._hint("")
        column.addWidget(self.size_note)

    def _size_changed(self, value: int) -> None:
        slider = self.sender()
        if isinstance(slider, QSlider) and value % 5:  # in steps of five, also under the mouse
            slider.setValue(5 * round(value / 5))
            return
        self._show_size()
        self._look_changed()

    def _show_size(self) -> None:
        """The preview shows the active drone, as large as her slider says."""
        mine = self.sizes.get(self.settings.ui.avatar)
        if mine is not None:
            self.preview.resize_her(mine.value() / 100)
        self.size_note.setText(T(f"Слева показан размер активного дрона: {self.character.display_name}. Всё меняется после «Применить».",
                                 f"The picture shows the active drone, {self.character.display_name}. Everything changes when you press Apply."))

    def _look_changed(self, *_args) -> None:
        """Something on the Look page moved: what depends on it, and whether there is anything to apply."""
        u = self.settings.ui
        shown = self.animation.currentData() not in ("reduced", "off")  # app.py shows the short intro only then
        self.intro_on_start.setEnabled(shown)
        self.intro_note.setText(T("Около трёх секунд, любая клавиша пропускает.", "About three seconds, any key skips it.") if shown else
                                T("При мягкой и выключенной анимации заставки нет.", "No intro with Subtle or Off animation."))
        if hasattr(self, "apply_look"):
            self.apply_look.setEnabled(self.preview.changed or (self.animation.currentData(), self.on_top.isChecked(), self.intro_on_start.isChecked())
                                       != (u.animation, u.always_on_top, u.intro_on_start)
                                       or any(s.value() != u.size_of(f) for f, s in self.sizes.items()))

    def _commit_look(self) -> None:
        u = self.settings.ui
        u.animation, u.always_on_top, u.intro_on_start = self.animation.currentData(), self.on_top.isChecked(), self.intro_on_start.isChecked()
        u.sizes = {**(u.sizes if isinstance(u.sizes, dict) else {}), **{f: s.value() for f, s in self.sizes.items()}}
        if self.preview.changed:  # an untouched place stays as it was saved
            u.x, u.y = self.preview.pos_now
            u.corner = self.preview.corner_now
            self.preview.keep()

    def _apply_look(self) -> None:
        """Apply: this page alone, at once; the window stays open and Cancel no longer takes it back."""
        self._commit_look()
        self.settings.save()
        self._look_changed()
        self.look_applied.emit()

    def _player(self) -> None:
        """The Player page, made as the Look page is: the desktop in small on the left with the player in its place beside
        her (player_spot.py), and everything about the player in the column on the right. Applied with the other pages."""
        m = self.settings.media
        box = self._player_box = QWidget()
        box.setObjectName("playerBox")
        box.setAttribute(Qt.WA_StyledBackground)
        sides = QHBoxLayout(box)
        sides.setContentsMargins(0, 0, 0, 0)
        sides.setSpacing(0)
        self._section(T("Плеер", "Player"), "music", box)
        self._layouts.append(QVBoxLayout())
        self._player_index = index = self._index
        self._light.add(index)

        left = QVBoxLayout()
        left.setContentsMargins(20, 20, 20, 18)
        own = m.placement == "manual" and m.x is not None and m.y is not None
        self.player_preview = player_spot.PlayerPreview(self._place, self._spot, follow=not own, pos=(m.x, m.y) if own else None)
        left.addWidget(self.player_preview)
        sides.addLayout(left, 1)
        edge = QFrame()
        edge.setObjectName("rule")
        edge.setFixedWidth(1)
        sides.addWidget(edge)

        panel = QWidget()
        panel.setObjectName("playerPanel")
        column = QVBoxLayout(panel)
        column.setContentsMargins(20, 22, 16, 18)
        column.setSpacing(10)
        column.addWidget(live.label(T("Плеер", "Player"), "pageTitle"))
        into = [column]  # where the rows go: the column, then the group under the last heading

        def add(widget: QWidget, words: str) -> QWidget:
            into[0].addWidget(widget)
            self._rows.append((index, widget, words.lower().replace("ё", "е")))
            return widget

        def head(text: str) -> None:
            group = QWidget()
            lines = QVBoxLayout(group)
            lines.setContentsMargins(0, 8, 0, 0)
            lines.setSpacing(10)
            lines.addWidget(live.label(text, "lookLabel"))
            column.addWidget(group)
            self._cards.append(group)  # the search hides a heading with nothing found under it
            into[0] = lines

        def switch(text: str, hint: str = "", words: str = "") -> widgets.Switch:
            control = widgets.Switch(text, light=True)
            holder = QWidget()
            lines = QVBoxLayout(holder)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(1)
            lines.addWidget(control)
            if hint:
                lines.addWidget(self._hint(hint, 0))
            add(holder, f"{text} {hint} {words}")
            return control

        def field(name: str, control, hint: str = "", words: str = "") -> QWidget:
            """Its name over the control (the column has no room beside it), and what it does under them."""
            holder = QWidget()
            lines = QVBoxLayout(holder)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(4)
            title = QLabel(name)
            title.setWordWrap(True)
            if name:
                lines.addWidget(title)
            if isinstance(control, QHBoxLayout):
                inner = QWidget()
                control.setContentsMargins(0, 0, 0, 0)
                inner.setLayout(control)
                control = inner
            if name and not control.accessibleName():
                control.setAccessibleName(name)
            title.setBuddy(control)
            lines.addWidget(control)
            if hint:
                lines.addWidget(self._hint(hint))
            return add(holder, f"{name} {hint} {words}")

        def slider_line(slider: QSlider, show) -> QHBoxLayout:
            value = QLabel(show(slider.value()))
            value.setObjectName("value")
            value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            value.setFixedWidth(46)
            slider.valueChanged.connect(lambda v: value.setText(show(v)))
            line = QHBoxLayout()
            line.setSpacing(10)
            line.addWidget(slider, 1)
            line.addWidget(value)
            return line

        def in_fives(slider: QSlider) -> None:
            slider.setSingleStep(5)
            slider.setPageStep(10)
            slider.valueChanged.connect(lambda v: slider.setValue(5 * round(v / 5)) if v % 5 else None)  # also under the mouse

        add(self._hint(T("Маленький плеер рядом с аватаром: ваши файлы и то, что играет в других приложениях.",
                         "The small player next to the avatar: your files and what plays in other apps.")),
            T("плеер музыка медиа", "player music media"))
        self.media_enabled = switch(T("Показывать плеер", "Show the player"),
                                    words=T("показывать плеер рядом с аватаром скрыть убрать", "show the player next to the avatar hide remove"))
        self._bind(lambda v: self.media_enabled.setChecked(v.media.enabled))

        head(T("Где он стоит", "Where it stands"))
        self.media_follow = switch(T("Следовать за аватаром", "Follow the avatar"),
                                   T("Выключите или просто перетащите его на картинке. Он всегда остаётся на её экране.",
                                     "Switch it off, or just drag the player in the picture. It always stays on her screen."),
                                   T("место угол рядом слева справа перетащить", "place corner beside left right drag"))
        self._bind(lambda v: self.media_follow.setChecked(not (v.media.placement == "manual" and v.media.x is not None and v.media.y is not None)))
        self.media_on_top = switch(T("Плеер поверх всех окон", "Player always on top"))
        self._bind(lambda v: self.media_on_top.setChecked(v.media.always_on_top))
        self.media_auto_hide = switch(T("Сворачивать в кнопку", "Collapse to a button"),
                                      T("Когда мышь долго не подходит к плееру.", "When the mouse stays away from it for a while."),
                                      T("автоскрытие скрывать мышь далеко", "auto-hide hide mouse away"))
        self._bind(lambda v: self.media_auto_hide.setChecked(v.media.auto_hide))
        self.media_auto_hide_s = _slider(5, 60, 10)
        in_fives(self.media_auto_hide_s)
        self._bind(lambda v: self.media_auto_hide_s.setValue(max(5, min(60, int(v.media.auto_hide_s)))))
        hide_row = field(T("Свернуть через", "Collapse after"), slider_line(self.media_auto_hide_s, lambda v: T(f"{v} с", f"{v} s")),
                         words=T("секунд автоскрытие", "seconds auto-hide"))
        self.media_auto_hide.toggled.connect(hide_row.setEnabled)
        hide_row.setEnabled(self.media_auto_hide.isChecked())

        head(T("Размер", "Size"))
        self.player_size = _slider(PLAYER_SIZES[0], PLAYER_SIZES[1], percent(m.size, *PLAYER_SIZES))
        in_fives(self.player_size)
        self.player_size.setAccessibleName(T("Размер плеера", "Player size"))
        self._bind(lambda v: self.player_size.setValue(percent(v.media.size, *PLAYER_SIZES)))
        field("", slider_line(self.player_size, lambda v: f"{v} %"),
              T("На картинке он уже в этом размере. Всё меняется после «Применить».",
                "The picture already shows this size. Everything changes when you press Apply."),
              T("размер плеера больше меньше масштаб", "player size bigger smaller scale"))
        self.player_size.valueChanged.connect(lambda v: None if v % 5 else self.player_preview.resize_player(v))

        head(T("Музыка", "Music"))
        self.media_folders = QLineEdit()
        self.media_folders.setPlaceholderText(T("Музыка и папка Media", "Music and the Media folder"))
        self._bind(lambda v: self.media_folders.setText("; ".join(v.media.folders)))
        browse = QPushButton(T("Добавить…", "Add…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._add_folder)
        line = QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(self.media_folders, 1)
        line.addWidget(browse)
        field(T("Папки с музыкой", "Music folders"), line,
              T("Пусто — папка «Музыка» Windows и Media DroneDesk. Несколько — через точку с запятой.",
                "Empty: Windows Music and DroneDesk's Media folder. Several: separate with semicolons."))
        self.folder_names = live.label(note=True, wrap=True)  # what the field holds, by folder name: a long path shows only its tail
        into[0].addWidget(self.folder_names)
        self.media_folders.textChanged.connect(self._name_folders)
        self._name_folders(self.media_folders.text())
        self.media_source = QComboBox()
        for label, value in ((T("Авто (то, что играет)", "Auto (what plays)"), "auto"), (T("Мои файлы", "My files"), "local"),
                             (T("Яндекс Музыка", "Yandex Music"), "yandex"), ("Spotify", "spotify"), (T("Браузер", "Browser"), "browser")):
            self.media_source.addItem(label, value)
        self._bind(lambda v: self._pick(self.media_source, v.media.source))
        field(T("Чем управлять", "What to control"), self.media_source,
              T("Что показывает плеер и к чему относятся «пауза» и «следующий трек». «Авто» выбирает то, что играет сейчас.",
                "What the player shows and what “pause” and “next track” act on. “Auto” picks what plays now."))
        self.media_external = switch(T("Музыка других приложений", "Other apps' music"),
                                     T("Плеер покажет трек из Яндекс Музыки, Spotify и браузеров и сможет ставить его на паузу.",
                                       "The player shows the track from Yandex Music, Spotify and browsers, and can pause it."),
                                     T("видеть яндекс музыку spotify браузеры", "see yandex music spotify browsers"))
        self._bind(lambda v: self.media_external.setChecked(v.media.show_external))
        self.media_resume = switch(T("Помнить трек и место", "Remember the track"),
                                   T("После перезапуска музыка продолжится с того же места.", "After a restart the music goes on from the same place."),
                                   T("помнить место в нём", "remember the place in it"))
        self._bind(lambda v: self.media_resume.setChecked(v.media.resume))
        self.media_lyrics = switch(T("Искать тексты песен", "Find lyrics online"),
                                   T("Название и исполнитель песни уходят на lrclib.net (видео из браузера — только по кнопке). Найденное хранится на этом ПК.",
                                     "The song's title and artist are sent to lrclib.net (browser videos only on a button press). What's found stays on this PC."),
                                   T("тексты песен в интернете слова", "lyrics words"))
        self._bind(lambda v: self.media_lyrics.setChecked(v.media.lyrics_online))
        self.media_look = switch(T("Цвета песни", "Song colours"),
                                 T("Плеер берёт цвета обложки того, что играет: ваших файлов, Яндекс Музыки, Spotify, браузера.",
                                   "The player takes the colours of the cover that plays: your files, Yandex Music, Spotify, a browser."),
                                 T("плеер в цветах песни обложка", "song colours in the player cover"))
        self._bind(lambda v: self.media_look.setChecked(v.media.show_look))

        head(T("Пока она говорит", "While she speaks"))
        self.media_duck = switch(T("Приглушать музыку", "Lower the music"),
                                 T("Чтобы её ответ было слышно поверх музыки.", "So that her answer is heard over the music."),
                                 T("пока дрон говорит", "while the drone speaks"))
        self._bind(lambda v: self.media_duck.setChecked(v.media.duck))
        self.media_duck_level = _slider(5, 100, m.duck_level)
        self._bind(lambda v: self.media_duck_level.setValue(v.media.duck_level))
        duck_row = field(T("Громкость музыки при речи", "Music volume while she speaks"), slider_line(self.media_duck_level, lambda v: f"{v} %"),
                         T("Сколько остаётся от громкости музыки, пока она говорит.", "How much of the music's volume stays while she speaks."))
        self.media_duck_external = switch(T("И в Яндексе и Spotify", "Also in Yandex and Spotify"),
                                          T("Меняется громкость самого приложения в микшере. Общая громкость Windows не трогается.",
                                            "The app's own mixer volume changes. The Windows volume is never touched."),
                                          T("и музыку в яндексе", "and the music in yandex"))
        self._bind(lambda v: self.media_duck_external.setChecked(v.media.duck_external))
        for dependent in (duck_row, self.media_duck_external.parentWidget()):
            self.media_duck.toggled.connect(dependent.setEnabled)
            dependent.setEnabled(self.media_duck.isChecked())

        head(T("Танец и цвет", "Dance and colour"))
        self.media_dance = switch(T("Аватар двигается под музыку", "The avatar moves to the music"), words=T("танец", "dance"))
        self._bind(lambda v: self.media_dance.setChecked(v.media.dance))
        self.media_dance_level = _slider(0, 100, m.dance_intensity)
        self._bind(lambda v: self.media_dance_level.setValue(v.media.dance_intensity))
        dance_row = field(T("Сила движений", "Movement strength"), slider_line(self.media_dance_level, lambda v: f"{v} %"))
        self.media_dance.toggled.connect(dance_row.setEnabled)
        dance_row.setEnabled(self.media_dance.isChecked())
        self.media_nori_accent = QLineEdit()
        self.media_nori_accent.setMaxLength(7)
        self.swatch = QLabel()
        self.swatch.setFixedSize(24, 24)
        self.media_nori_accent.textChanged.connect(self._paint_swatch)
        self._bind(lambda v: self.media_nori_accent.setText(v.media.nori_accent))
        choose = QPushButton(T("Выбрать…", "Choose…"))
        choose.setAutoDefault(False)
        choose.clicked.connect(self._choose_colour)
        line = QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(self.swatch)
        line.addWidget(self.media_nori_accent, 1)
        line.addWidget(choose)
        field(T("Цвет плеера у Нори", "Nori's player colour"), line,
              T("У Узи плеер фиолетовый, у остальных дронов золотой; свой цвет выбирается только для Нори.",
                "Uzi's player is purple, the other drones' is gold; only Nori's colour is yours to choose."))
        column.addStretch(1)

        scroll = QScrollArea()  # the column is long: it scrolls, the picture stays
        scroll.setObjectName("playerScroll")
        scroll.setStyleSheet(design.tint_sheet("QScrollArea#playerScroll, QWidget#playerPanel { background: transparent; border: none; }"))
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(356)
        scroll.setWidget(panel)
        sides.addWidget(scroll)

        preview = self.player_preview
        self.media_follow.toggled.connect(preview.set_follow)
        preview.followed.connect(self.media_follow.setChecked)
        self.media_enabled.toggled.connect(preview.set_shown)
        preview.set_shown(self.media_enabled.isChecked())
        preview.resize_player(self.player_size.value())

    def _player_now(self) -> player_spot.Spot:
        """The player as it is now; without one (none started, the tests) or if its picture fails, its frame stands in."""
        try:
            spot = self._spot_of() if callable(self._spot_of) else self._spot_of
        except Exception:  # noqa: BLE001 - the page still works without the picture
            spot = None
        return spot or player_spot.Spot.frame(self.settings.media.size)

    def _refresh_player_page(self) -> None:
        """The Player page opened again: her place and the player's picture as they are now (another drone, the Look page
        applied, the player opened or closed since). What was proposed here stays: its place, "follow" and its size."""
        if self.hub is not None:
            self.player_preview.set_her(self.hub.place())
        self.player_preview.set_spot(self._player_now())
        self.player_preview.resize_player(self.player_size.value())

    def _schedule(self) -> None:
        s = self.settings
        self._page(T("Календарь", "Calendar"), T("Она предупредит о встрече заранее. Необязательно.",
                                                "She warns you before a meeting. Optional."), icon="calendar", merge=True)
        self.remind_minutes = QSpinBox()
        self.remind_minutes.setRange(1, 120)
        self.remind_minutes.setSuffix(T(" мин", " min"))
        self._bind(lambda v: self.remind_minutes.setValue(v.calendar.remind_minutes))
        self._row(T("Напоминать о встрече за", "Remind about a meeting"), self.remind_minutes)
        self.morning_brief = widgets.Switch(T("Утренняя сводка", "Morning brief"))
        self._bind(lambda v: self.morning_brief.setChecked(getattr(v.calendar, "morning_brief", False)))
        self._check(self.morning_brief, T("Первый раз за утро позовёте её по имени — она коротко скажет план на день, задачи и "
                                          "просроченное. «Доброе утро» просит сводку в любое время.",
                                          "The first time you call her by name in the morning, she briefly says the day's plan, "
                                          "tasks and anything overdue. “Good morning” asks for it any time."),
                    words=T("утро сводка брифинг план день", "morning brief briefing plan day"))
        self.ics = QLineEdit()
        self.ics.setPlaceholderText(T("Адрес iCal или файл .ics", "An iCal address or an .ics file"))
        self._bind(lambda v: self.ics.setText(", ".join(v.calendar.ics)))
        browse = QPushButton(T("Файл…", "File…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._add_calendar)
        line = QHBoxLayout()
        line.addWidget(self.ics, 1)
        line.addWidget(browse)
        self._row(T("Календари", "Calendars"), line,
                  T('Google Календарь → настройки → «Закрытый адрес в формате iCal». Адрес секретный: хранится только на этом ПК, читается раз в час.', "Google Calendar → settings → “Secret address in iCal format”. It's secret: kept only on this PC, read once an hour."))

    def _battery(self) -> None:
        self._page(T("Батарея", "Battery"),
                   T("Ожидание имени нагружает процессор и батарею больше всего.",
                     "Waiting for her name is what uses the processor and battery most."), icon="battery", merge=True)
        self.power_saver = widgets.Switch(T("Экономить заряд", "Save battery"))
        self._bind(lambda v: self.power_saver.setChecked(v.power.saver))
        self._check(self.power_saver, T('При низком заряде она слушает только после клика по аватару или горячей клавиши.', 'On low battery she listens only after a click on the avatar or the hotkey.'))
        self.power_below = QSpinBox()
        self.power_below.setRange(5, 60)
        self.power_below.setSuffix(" %")
        self._bind(lambda v: self.power_below.setValue(v.power.below_percent))
        below = self._row(T("Считать заряд низким при", "Battery counts as low at"), self.power_below)
        self.power_saver.toggled.connect(below.setEnabled)
        below.setEnabled(self.power_saver.isChecked())

    # ------------------------------------------------------------------ what the window does
    def _show(self, row: int) -> None:
        if row < 0:
            return
        before = self.pages.currentIndex()
        changed = row != before
        swap = PageSwap.of(self.content)
        if changed:
            swap.remember(design.LIGHT if before in self._light else BG)
        width = self._bar.width()
        self.pages.setCurrentIndex(row)
        look = row == self._look_index
        light = row in self._light  # the Look and Player pages: her picture is on them
        acting = row in self._acting
        self.footer.setVisible(True)  # every page ends the same way; a page that acts at once says so there
        self.apply_look.setVisible(look)
        self.apply_all.setVisible(not look and not acting)
        self.save.setVisible(not acting)
        self.reset.setVisible(not acting)
        self.cancel.setText(T("Закрыть", "Close") if acting else T("Отмена", "Cancel"))
        self.credit.setVisible(light)
        self.save.setText(T("Сохранить", "Save changes"))
        self.foot_note.setVisible(light or acting)
        self._paint_content()
        self._side(rail=self._narrow())
        self.rail.light(self.sections.item(row).data(widgets.GROUP) or "")
        if changed:
            self._test_mic(False)
        if self.hub is not None and row in self._acting:
            self.refresh_connections()
        if changed and row == getattr(self, "_player_index", -1) and self.isVisible():
            self._refresh_player_page()
        if changed:
            self.layout().activate()
            swap.play(dy=1 if row > before else -1, back=design.LIGHT if light else BG)
            wanted = self._bar.width()
            if wanted != width and self.isVisible() and duration(260, True):
                self._bar_width.snap(float(width))
                self._bar_width.to(float(wanted), 260, movement=True, curve=SETTLE)
            if not duration(PageSwap.SPAN, True) and duration(design.TRANSITION):  # "Subtle": nothing travels, it only comes up
                title = self.pages.currentWidget().findChild(QLabel, "pageTitle")
                if title is not None:
                    reveal(title)
        type(self)._last_section = row

    def _side(self, rail: bool) -> None:
        """The drones, the commands and the preview of the desktop need the width: beside them the sidebar is a column of icons, each with its name in a tooltip."""
        self._bar_width.snap(float(self.RAIL_W if rail else self.SIDE_W))
        self.rail.setVisible(not rail)  # two columns of icons side by side would be one too many
        self.search.setVisible(not rail)
        if self.header is not None:
            self.header.set_compact(rail)
        for i in range(self.sections.count()):
            item = self.sections.item(i)
            item.setText("" if rail else item.data(Qt.AccessibleTextRole))
            item.setToolTip(item.data(Qt.AccessibleTextRole) if rail else "")
        self.sections.sync()

    def _narrow(self) -> bool:
        """One rule for every page: the sidebar shows its names unless the window is too narrow for them."""
        return self.hub is not None and not self.search.text() and self.width() < self.NARROW_W

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        rail = self._narrow()
        if rail != (self.search.isHidden() and self.hub is not None):
            self._side(rail=rail)

    def open_group(self, group: str) -> None:
        """The rail: the first section of this group that the search has not hidden."""
        for i in range(self.sections.count()):
            item = self.sections.item(i)
            if item.data(widgets.GROUP) == group and not item.isHidden():
                self.sections.setCurrentRow(i)
                return
        self.search.clear()
        for i in range(self.sections.count()):
            if self.sections.item(i).data(widgets.GROUP) == group:
                self.sections.setCurrentRow(i)
                return

    def find(self) -> None:
        """Ctrl+F: on a page with the narrow sidebar the search has to come back first."""
        self._side(rail=False)
        self.search.setFocus()

    def _paint_content(self) -> None:
        """The Look and Player pages are light, the others are dark: the page with its buttons changes, the sidebar stays."""
        from ..characters import BY_ID

        index = self.pages.currentIndex()
        look = index in self._light
        self.content.set_ground(design.LIGHT if look else BG, design.LIGHT_EDGE if look else EDGE_SOFT)
        # Only the page itself and the row under it are dressed: a sheet on what holds all the pages would restyle every one of them.
        light = _light_style()
        parts = [(self._look_box, light.replace("QWidget#content", "QWidget#lookBox")),
                 (self.footer, light.replace("QWidget#content", "QWidget#footer") if look else "")]
        if getattr(self, "_player_box", None) is not None:
            parts.append((self._player_box, light.replace("QWidget#content", "QWidget#playerBox")))
        for part, sheet in parts:
            if part.styleSheet() != sheet:
                part.setStyleSheet(design.tint_sheet(sheet))
        self.reset.setText(T("Сбросить", "Reset") if look else T("Вернуть стандартные", "Restore defaults"))
        name = BY_ID[self.character.id].display_name
        if index in self._acting:
            self.foot_note.setText(T("Изменения здесь действуют сразу.", "Changes here take effect at once."))
        elif index == getattr(self, "_player_index", -1):
            self.foot_note.setText(T("Перетащите плеер.", "Drag the player."))  # short: at 900 px the buttons beside it still fit
        else:
            self.foot_note.setText(T("Перетащите её на место.", f"Drag {name} to place her."))

    def _filter(self, text: str) -> None:
        """The search: only the rows with these letters stay, and only the sections that still have a row. Words that are
        no setting's name but say what is wrong ("голос слишком тихий", "she talks too much") open the setting they mean."""
        from .settings_search import answer

        needle = text.strip().lower().replace("ё", "е")
        meant = None
        if needle and not any(needle in words for _p, _row, words in self._rows):
            meant = answer(needle)
            if meant and any(meant in words for _p, _row, words in self._rows):
                needle = meant
            else:
                meant = None
        if meant:
            row = next(row for _p, row, words in self._rows if meant in words)
            self.meant.setText(T(f"Похоже, вам сюда: {_row_name(row)}", f"This may be it: {_row_name(row)}"))
        self.meant.setVisible(bool(meant))
        hits: dict[int, int] = {}
        for page, row, words in self._rows:
            hit = not needle or needle in words
            if page not in self._acting and page != self._look_index:  # those are one whole: shown or not by their section
                row.setVisible(hit)
            hits[page] = hits.get(page, 0) + int(hit)
        for frame in self._cards:
            frame.setVisible(not needle or any(needle in words and frame.isAncestorOf(row) for _p, row, words in self._rows))
        inside = bool(needle) and any(needle in words and self._details.isAncestorOf(row) for _p, row, words in self._rows)
        self._details.setVisible(inside or self.advanced.isChecked())
        if hasattr(self, "_backend_rows"):
            self._show_backend(hide_only=True)  # the search shows rows; the Local / Cloud choice hides the other side's
        first = None
        for i in range(self.sections.count()):
            empty = bool(needle) and not hits.get(i)
            self.sections.item(i).setHidden(empty)
            if first is None and not empty:
                first = i
        self.nothing.setVisible(first is None)
        self.pages.setVisible(first is not None)
        self.footer.setVisible(first is not None)
        if first is not None and (self.sections.currentRow() < 0 or self.sections.item(self.sections.currentRow()).isHidden()):
            self.sections.setCurrentRow(first)
        if meant:
            self._show_row(next(row for _p, row, words in self._rows if meant in words))
        self.sections.sync()

    def _show_row(self, row: QWidget) -> None:
        """The section of this row open and the row scrolled into view (the search answered a complaint)."""
        for i in range(self.pages.count()):
            page = self.pages.widget(i)
            if page is row or page.isAncestorOf(row):
                if not self.sections.item(i).isHidden():
                    self.sections.setCurrentRow(i)
                scroll = row.parentWidget()  # the page, or a column of it that scrolls on its own (the Player page's)
                while scroll is not None and not isinstance(scroll, QScrollArea) and scroll is not page:
                    scroll = scroll.parentWidget()
                if isinstance(scroll, QScrollArea):
                    QTimer.singleShot(0, lambda scroll=scroll, row=row: scroll.ensureWidgetVisible(row, 0, 40))
                return

    def restore_page(self) -> None:
        """The standard values into the open page's controls. Saved only by Save, like any other change."""
        standard = Settings()
        for load in self._binds.get(self.pages.currentIndex(), []):
            load(standard)

    def _name_folders(self, text: str) -> None:
        names = [Path(f.strip()).name or f.strip() for f in text.split(";") if f.strip()]
        self.folder_names.setText(T("Папки: ", "Folders: ") + ", ".join(names) if names else "")
        self.folder_names.setVisible(bool(names))
        self.media_folders.setToolTip("\n".join(f.strip() for f in text.split(";") if f.strip()))
        if not self.media_folders.hasFocus():
            self.media_folders.setCursorPosition(0)  # the start of the path, where its drive and first folders are

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, T("Папка с музыкой", "A folder with music"))
        if folder:
            known = [f.strip() for f in self.media_folders.text().split(";") if f.strip()]
            if folder not in known:
                self.media_folders.setText("; ".join([*known, folder]))

    def _add_calendar(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T("Файл календаря", "A calendar file"), "", T("Календарь (*.ics)", "Calendar (*.ics)"))
        if path:
            known = [p.strip() for p in self.ics.text().split(",") if p.strip()]
            if path not in known:
                self.ics.setText(", ".join([*known, path]))

    def _paint_swatch(self, text: str) -> None:
        from PySide6.QtGui import QColor

        ok = len(text) == 7 and text.startswith("#") and QColor(text).isValid()
        self.swatch.setStyleSheet(design.tint_sheet(f"background: {text if ok else 'transparent'}; border: 1px solid {EDGE}; border-radius: 6px;"))

    def _choose_colour(self) -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QColorDialog

        colour = QColorDialog.getColor(QColor(self.media_nori_accent.text()), self, T("Цвет плеера у Нори", "Nori's player colour"))
        if colour.isValid():
            self.media_nori_accent.setText(colour.name())

    def _check_ai(self) -> None:
        """Ask about the model in the field, on a thread: Ollama may take seconds to answer. One check at a time."""
        if not self.ai_enabled.isChecked():
            self._ai_round += 1  # what is still being asked no longer matters
            self._ai_again.stop()
            self._show_ai("off")
            return
        if self._ai_busy:
            return
        self._ai_again.stop()
        self._ai_busy = True
        self._ai_round += 1
        self._ai_asked = model = self.ai_model.text().strip()
        self._show_ai("checking")
        answer, number, check = self._ai_answer, self._ai_round, self._ai_check

        def ask() -> None:
            try:
                status = check(model)
            except Exception:  # noqa: BLE001 - a check that breaks is a failed check, said as one
                status = "error"
            answer.came.emit(number, status)

        threading.Thread(target=ask, name="dronedesk-ai-check", daemon=True).start()

    def _ai_came(self, number: int, status: str) -> None:
        self._ai_busy = False
        if number != self._ai_round or self.ai_model.text().strip() != self._ai_asked:
            self._check_ai()  # switched off and on again, or another model typed meanwhile: that one is what counts
            return
        self._show_ai(status)
        if status == "loading" and self.isVisible():
            self._ai_again.start()

    def _show_ai(self, status: str) -> None:
        title, advice, colour = _ai_words(status, self._ai_asked or self.ai_model.text().strip())
        if self.ai_status.text() != title:
            reveal(self.ai_status)
        self.ai_status.setText(title)
        self.ai_advice.setText(advice)
        self.ai_advice.setVisible(bool(advice))
        self.ai_again.setVisible(status != "off")
        self.ai_again.setEnabled(status != "checking")
        plain = status in ("off", "checking")
        tint = QColor(colour if not plain else SURFACE)
        back = QColor.fromRgbF(*(a * 0.15 + b * 0.85 for a, b in zip(tint.getRgbF()[:3], QColor(BG).getRgbF()[:3]))).name() if not plain else SURFACE
        self.ai_box.setStyleSheet(design.tint_sheet(f"QFrame#aiBox {{ background: {back}; border: 1px solid {EDGE if plain else colour}; border-radius: 10px; }}"))
        self.ai_status.setStyleSheet(design.tint_sheet(f"color: {colour if status != 'off' else TEXT}; font-size: 14pt; font-weight: 600;"))
        self.ai_advice.setStyleSheet(design.tint_sheet("font-size: 11pt;"))

    def apply(self) -> None:
        s = self.settings
        s.stt.input_device = self.mic.currentData()
        s.stt.sensitivity = self.sensitivity.value()
        s.stt.max_phrase_s = float(self.max_phrase.value())
        s.wake.enabled = self.voice_wake.isChecked()
        for who, typed in {**self._wake_words, self.character.id: self.wake_words.text()}.items():
            words = [w.strip().lower() for w in typed.split(",") if w.strip()]
            if who != "nori":
                s.wake.extra = {**s.wake.extra, who: words}
            elif words:
                s.wake.strong = words
        s.wake.hotkey = self.hotkey.text().strip() or s.wake.hotkey
        chat_keys = self.chat_hotkey.text().strip().lower()
        if chat_keys and chat_keys != s.wake.hotkey.strip().lower():  # the same keys as hers: the old ones stay
            s.chat.hotkey = chat_keys
        dictation_keys = self.dictation_hotkey.text().strip().lower()
        if dictation_keys and dictation_keys not in (s.wake.hotkey.strip().lower(), s.chat.hotkey.strip().lower()):
            s.dictation.hotkey = dictation_keys
        s.dictation.enabled = self.dictation_on.isChecked()
        s.dictation.language = self.dictation_language.currentData() or "auto"
        s.dictation.words = [w.strip() for w in self.dictation_words.text().split(",") if w.strip()][:200]
        s.dictation.sounds = self.dictation_sounds.isChecked()
        s.power.saver = self.power_saver.isChecked()
        s.power.below_percent = self.power_below.value()
        s.voice.speed = self.speed.value() / 100
        s.voice.volume = self.volume.value() / 100
        s.performance.tier = self.tier.currentData() or "auto"
        s.io.input = self.io_input.currentData() or "both"
        s.io.output = self.io_output.currentData() or "voice"
        s.io.night_text = self.night_text.isChecked()
        s.ai.enabled = self.ai_enabled.isChecked()
        s.ai.model = self.ai_model.text().strip() or s.ai.model
        s.ai.remember_chat = self.ai_remember.isChecked()
        s.agent.enabled = self.agent_enabled.isChecked()
        s.agent.model = self.agent_model.text().strip()
        s.agent.fast_model = self.agent_fast.text().strip()
        s.agent.backend = self.agent_backend.currentData() or "local"
        s.agent.cloud_model = self.cloud_model.text().strip() or "claude-opus-5-5"
        s.agent.cloud_fast_model = self.cloud_fast.text().strip()
        key = self.cloud_key.text().strip()
        if key:  # straight to Windows Credential Manager; settings.json never sees it
            from ..agent import cloud

            try:
                cloud.save_key(key)
                self._show_key_state(True)
            except Exception as error:  # noqa: BLE001 - said, not raised: the rest of the settings still save
                self.cloud_key_state.setText(T("Не удалось сохранить ключ: ", "Couldn't save the key: ") + type(error).__name__)
            self.cloud_key.clear()
        s.agent.max_steps = self.agent_steps.value()
        s.agent.activity_log = self.agent_log.isChecked()
        s.agent.speed = self.agent_speed.currentData() or "normal"
        s.calendar.remind_minutes = self.remind_minutes.value()
        s.calendar.morning_brief = self.morning_brief.isChecked()
        s.calendar.ics = [part.strip() for part in self.ics.text().split(",") if part.strip()]
        self._commit_look()
        s.ui.easter_eggs = self.easter_eggs.isChecked()
        s.ui.idle_remarks = self.idle_remarks.isChecked()
        s.ui.idle_voice = self.idle_voice.isChecked()
        s.focus.distractions = [w.strip() for w in self.distractions.text().split(",") if w.strip()][:30]
        s.ui.egg_mode = "minimal" if self.egg_minimal.isChecked() else "full"
        s.ui.night_quiet = self.night_quiet.isChecked()
        s.ui.usage_stats = self.usage_stats.isChecked()
        s.start_with_windows = self.autostart.isChecked()
        s.ui.language = self.language.currentData() or "ru"
        s.ui.clock_format = self.clock_format.currentData() or "auto"
        m = s.media
        m.enabled = self.media_enabled.isChecked()
        m.folders = [f.strip() for f in self.media_folders.text().split(";") if f.strip()]
        m.source = self.media_source.currentData() or "auto"
        m.show_external = self.media_external.isChecked()
        m.always_on_top = self.media_on_top.isChecked()
        m.size = self.player_size.value()
        spot = self.player_preview
        if spot.follow:
            m.placement = "follow"
        elif spot.changed or m.placement != "manual" or m.x is None or m.y is None:  # an untouched place stays as it was saved
            m.placement, (m.x, m.y) = "manual", spot.pos_now
        spot.keep()
        m.auto_hide = self.media_auto_hide.isChecked()
        m.auto_hide_s = self.media_auto_hide_s.value()
        m.resume = self.media_resume.isChecked()
        m.lyrics_online = self.media_lyrics.isChecked()
        m.show_look = self.media_look.isChecked()
        m.duck = self.media_duck.isChecked()
        m.duck_level = self.media_duck_level.value()
        m.duck_external = self.media_duck_external.isChecked()
        m.dance = self.media_dance.isChecked()
        m.dance_intensity = self.media_dance_level.value()
        m.nori_accent = self.media_nori_accent.text().strip() or m.nori_accent
        s.save()


class AliasDialog(UtilityDialog):
    def __init__(self, store: AliasStore, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Мои названия", "My names"))
        self.setStyleSheet(style())
        self.resize(560, 400)
        self.store = store
        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE_LG, SPACE_LG, SPACE_LG, SPACE_MD)
        title = QLabel(self.windowTitle())
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        hint = QLabel(T("Сказать: «Нори, запомни YouTube Music под названием музыка» — и потом «открой музыку».", "Say: “remember YouTube Music as music”, and then “open music”."))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([T("Название", "Name"), T("Что открывает", "What it opens")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide()  # row numbers say nothing here
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setShowGrid(False)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        delete = QPushButton(T("Удалить", "Delete"))
        delete.clicked.connect(self._delete)
        delete.setEnabled(False)
        self.table.itemSelectionChanged.connect(lambda: delete.setEnabled(bool(self.table.selectedItems())))
        export = QPushButton(T("Сохранить копию…", "Save a copy…"))
        export.clicked.connect(self._export)
        close = QPushButton(T("Закрыть", "Close"))
        close.clicked.connect(self.accept)
        row.addWidget(delete)
        row.addWidget(export)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self.empty = EmptyHint(self.table, T("Пока ни одного названия.", "No names yet."))
        self._fill()

    def _fill(self) -> None:
        aliases = self.store.all()
        self.table.setRowCount(len(aliases))
        for i, alias in enumerate(aliases):
            self.table.setItem(i, 0, QTableWidgetItem(alias.name))
            self.table.setItem(i, 1, QTableWidgetItem(f"{alias.label}  ({alias.value})"))
        self.empty.refresh()

    def _delete(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        name = self.table.item(row, 0).text()
        if QMessageBox.question(self, T("Удалить", "Delete"), T(f"Забыть название «{name}»?", f"Forget the name “{name}”?")) == QMessageBox.Yes:
            self.store.remove(name)
            self._fill()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, T("Сохранить копию", "Save a copy"), "dronedesk-названия.json", "JSON (*.json)")
        if path and self.store.path.exists():
            shutil.copy2(self.store.path, path)
        elif path:
            Path(path).write_text(json.dumps({"aliases": []}, ensure_ascii=False), encoding="utf-8")


class CommandsDialog(UtilityDialog):
    """The user's own commands (commands/custom.py): a phrase and the ordinary commands it stands for, one per line.
    `check(phrase, steps, replaces)` is the engine's verdict: "" or the reason it cannot be saved."""

    def __init__(self, store: CustomStore, check, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Мои команды", "My commands"))
        self.setStyleSheet(style())
        self.resize(620, 540)
        self.store, self.check = store, check
        self._editing = ""  # the phrase of the command in the fields, "" = a new one
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        heading = QLabel(self.windowTitle())
        heading.setObjectName("pageTitle")
        layout.addWidget(heading)
        hint = QLabel(T("Своя фраза запускает несколько обычных команд по порядку — распорядок. Например: «время учёбы» → "
                        "«открой блокнот», «включи музыку», «тихий режим», «фокус на 50 минут». Шаг — только то, что она и так "
                        "понимает; команды с подтверждением в цепочку не входят.",
                        "A phrase of your own runs a few ordinary commands in order: a routine. For example: “study time” → "
                        "“open notepad”, “play music”, “quiet mode”, “focus for 50 minutes”. A step is only something she "
                        "already understands; commands that need a confirmation cannot be part of a chain."))
        hint.setProperty("role", "note")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([T("Фраза", "Phrase"), T("Что делает", "What it does")])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._picked)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.table.setShowGrid(False)
        layout.addWidget(self.table, 1)
        self.phrase = QLineEdit()
        self.phrase.setPlaceholderText(T("Фраза, например: рабочий режим", "The phrase, for example: work mode"))
        phrase_label = QLabel(T("Голосовая фраза", "Voice phrase"))
        phrase_label.setBuddy(self.phrase)
        layout.addWidget(phrase_label)
        layout.addWidget(self.phrase)
        self.steps = QPlainTextEdit()
        self.steps.setPlaceholderText(T(f"Команды, по одной в строке (до {MAX_STEPS})", f"Commands, one per line (up to {MAX_STEPS})"))
        self.steps.setFixedHeight(110)
        steps_label = QLabel(T("Шаги по порядку", "Steps in order"))
        steps_label.setBuddy(self.steps)
        layout.addWidget(steps_label)
        layout.addWidget(self.steps)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setProperty("role", "note")
        layout.addWidget(self.note)
        row = QHBoxLayout()
        self.save_button = QPushButton(T("Сохранить", "Save"))
        self.save_button.setProperty("primary", True)
        self.save_button.clicked.connect(self._save)
        new = QPushButton(T("Новая", "New"))
        new.clicked.connect(self._new)
        delete = QPushButton(T("Удалить", "Delete"))
        delete.clicked.connect(self._delete)
        delete.setEnabled(False)
        self.table.itemSelectionChanged.connect(lambda: delete.setEnabled(bool(self._editing)))
        self.delete_button = delete
        close = QPushButton(T("Закрыть", "Close"))
        close.clicked.connect(self.accept)
        for button in (self.save_button, new, delete):
            row.addWidget(button)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self.empty = EmptyHint(self.table, T("Пока ни одной своей команды. Впишите фразу и шаги ниже.", "No commands of your own yet. Type a phrase and its steps below."))
        self._fill()

    def _fill(self) -> None:
        commands = self.store.all()
        self.table.blockSignals(True)
        self.table.setRowCount(len(commands))
        for i, command in enumerate(commands):
            self.table.setItem(i, 0, QTableWidgetItem(command.phrase))
            self.table.setItem(i, 1, QTableWidgetItem(" → ".join(command.steps)))
        self.table.clearSelection()
        self.table.blockSignals(False)
        self.empty.refresh()

    def _picked(self) -> None:
        row = self.table.currentRow()
        commands = self.store.all()
        if not self.table.selectedItems() or not 0 <= row < len(commands):
            return
        reveal(self.phrase)
        self._editing = commands[row].phrase
        self.phrase.setText(commands[row].phrase)
        self.steps.setPlainText("\n".join(commands[row].steps))
        self.note.setText("")

    def _new(self) -> None:
        self._editing = ""
        self.delete_button.setEnabled(False)
        self.table.clearSelection()
        self.phrase.clear()
        self.steps.clear()
        self.note.setText("")
        self.phrase.setFocus()

    def _note(self, text: str, error: bool = False) -> None:
        self.note.setProperty("role", "error" if error else "note")
        self.note.style().unpolish(self.note)  # the colour follows the property
        self.note.style().polish(self.note)
        self.note.setText(text)
        reveal(self.note)

    def _say(self, russian: str) -> None:
        self._note(i18n.localize(russian) or "This command can't be saved as it is.", error=True)

    def _save(self) -> None:
        phrase = self.phrase.text().strip()
        steps = [line.strip() for line in self.steps.toPlainText().splitlines() if line.strip()]
        problem = self.check(phrase, steps, self._editing)
        if problem:
            self._say(problem)
            return
        try:
            self.store.save(phrase, steps, replaces=self._editing)
        except (OSError, ValueError):
            self._note(T("Не удалось сохранить команду.", "The command could not be saved."), error=True)
            return
        self._fill()
        self._new()
        self._note(T(f"Сохранила. Скажите: «{phrase}».", f"Saved. Say: “{phrase}”."))

    def _delete(self) -> None:
        if not self._editing:
            return
        name = self._editing
        if QMessageBox.question(self, T("Удалить", "Delete"), T(f"Удалить команду «{name}»?", f"Delete the command “{name}”?")) == QMessageBox.Yes:
            try:
                self.store.remove(name)
            except OSError:
                self._note(T("Не удалось сохранить изменения.", "The change could not be saved."), error=True)
                return
            self._fill()
            self._new()
