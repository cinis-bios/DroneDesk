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
from ..i18n import T
from ..commands.custom import MAX_STEPS, CustomStore
from ..memory import AliasStore
from . import design, look_page, widgets

# One look for every window with controls (settings, lists, panels, the help). The tokens: what each colour is for.
from .design import (ACCENT, BG, BUTTON, BUTTON_EDGE, BUTTON_HOVER, DANGER, DIM, EDGE, EDGE_SOFT,
                     FONT_TITLE, OK, RAISED, SPACE_LG, SPACE_MD, SURFACE, TEXT, WARN)
from .utility_motion import SETTLE, PageSwap, UtilityDialog, Track, duration, reveal
_ASSETS = (Path(__file__).parent / "assets").as_posix()
_FILL, _INK = widgets.filled(ACCENT)[0], "#fffffe"  # a filled button in the accent, and the words on it (_in_accent swaps both)

STYLE = f"""
QDialog {{ background: {BG}; color: {TEXT}; font-family: "Segoe UI"; }}
QDialog QWidget {{ font-family: "Segoe UI"; }}
QTableWidget:focus, QListWidget:focus {{ border-color: {ACCENT}; }}
QCheckBox:focus, QRadioButton:focus {{ color: {ACCENT}; }}
QTableWidget::item:hover:!selected, QListWidget::item:hover:!selected {{ background: {RAISED}; }}
QPushButton:checked {{ background: {BUTTON_HOVER}; border-color: {ACCENT}; }}
QLabel, QCheckBox, QGroupBox, QRadioButton {{ color: {TEXT}; font-size: 11pt; }}
QPushButton, QLineEdit, QComboBox, QListWidget, QSpinBox {{ font-size: 11pt; }}
QLabel[role="note"] {{ color: {DIM}; font-size: 10pt; }}
QLabel[role="error"] {{ color: {DANGER}; }}
QLabel:disabled, QCheckBox:disabled {{ color: {DIM}; }}
QGroupBox {{ border: 1px solid {EDGE_SOFT}; border-radius: 10px; margin-top: 14px; padding: 10px 8px 8px 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 4px; color: {ACCENT}; }}

QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {EDGE}; border-radius: 3px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {BUTTON_EDGE}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {EDGE}; border-radius: 3px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {EDGE}; border-radius: 6px; padding: 4px 6px;
    selection-background-color: {BUTTON_EDGE}; selection-color: {TEXT}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {ACCENT}; }}
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: {DIM}; border-color: {EDGE_SOFT}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox::down-arrow {{ image: url({_ASSETS}/down.png); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {EDGE}; outline: none;
    selection-background-color: {BUTTON_HOVER}; selection-color: {TEXT}; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 20px; }}
QSpinBox::up-arrow {{ image: url({_ASSETS}/up.png); width: 12px; height: 12px; }}
QSpinBox::down-arrow {{ image: url({_ASSETS}/down.png); width: 12px; height: 12px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {BUTTON_EDGE}; border-radius: 4px; background: {SURFACE}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({_ASSETS}/check.png); }}
QCheckBox::indicator:disabled {{ border-color: {EDGE_SOFT}; background: {BG}; }}

QPushButton {{ background: {BUTTON}; color: {TEXT}; border: 1px solid {BUTTON_EDGE}; border-radius: 6px; padding: 5px 12px; }}
QPushButton:hover {{ background: {BUTTON_HOVER}; }}
QPushButton:pressed {{ background: {RAISED}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:default {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: {DIM}; border-color: {EDGE_SOFT}; }}

QTableWidget, QListWidget {{ background: {SURFACE}; color: {TEXT}; gridline-color: {EDGE_SOFT}; border: 1px solid {EDGE};
    border-radius: 6px; outline: none; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {BUTTON_HOVER}; color: {TEXT}; }}
QHeaderView {{ background: {RAISED}; }}
QHeaderView::section {{ background: {RAISED}; color: {ACCENT}; border: none; padding: 6px 8px; }}
QTableWidget::item {{ padding: 2px 8px; }}
QTableCornerButton::section {{ background: {RAISED}; border: none; }}

QTabWidget::pane {{ border: 1px solid {EDGE_SOFT}; border-radius: 8px; }}
QTabBar::tab {{ background: {SURFACE}; color: {ACCENT}; padding: 5px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background: {BUTTON}; color: {TEXT}; }}

QSlider::groove:horizontal {{ height: 4px; background: {EDGE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; margin: -6px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #d3b3ff; }}

QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px 6px; }}

QPushButton[primary="true"] {{ background: {_FILL}; color: {_INK}; border: 1px solid {_FILL}; border-radius: 8px; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ border-color: {ACCENT}; }}
QPushButton[primary="true"]:focus {{ border: 2px solid {TEXT}; }}
QPushButton[primary="true"]:pressed {{ background: {BUTTON_HOVER}; color: {TEXT}; }}
QPushButton[primary="true"]:disabled {{ background: {BUTTON}; color: {DIM}; border-color: {EDGE_SOFT}; }}
QPushButton[next="true"] {{ border: 1px solid {ACCENT}; background: {BUTTON_HOVER}; }}
QPushButton[flat="true"] {{ background: transparent; border: 1px solid transparent; padding: 5px 8px; }}
QPushButton[flat="true"]:hover {{ background: {BUTTON}; }}
QPushButton[flat="true"]:focus {{ border-color: {ACCENT}; }}
QPushButton[link="true"] {{ background: transparent; border: none; color: {ACCENT}; text-align: left; padding: 4px 4px; font-size: 11pt; }}
QPushButton[link="true"]:hover, QPushButton[link="true"]:focus {{ text-decoration: underline; }}
QPushButton[link="true"]:disabled {{ color: {DIM}; }}

QWidget#side {{ background: {SURFACE}; border-right: 1px solid {EDGE_SOFT}; }}
QListWidget#sections {{ background: transparent; border: none; font-size: 11pt; }}
QListWidget#sections::item {{ padding: 7px 9px; border-radius: 7px; border: none; }}
QListWidget#sections::item:hover {{ background: {BUTTON}; }}
QListWidget#sections::item:selected {{ background: transparent; color: {TEXT}; }}
QListWidget#sections[solid="true"]::item:selected {{ background: transparent; color: {_INK}; }}
QFrame#card, QFrame#panel {{ background: {SURFACE}; border: 1px solid {EDGE_SOFT}; border-radius: 10px; }}
QFrame#panel {{ border-color: {SURFACE}; }}
QFrame#tableHead {{ background: {RAISED}; border-top-left-radius: 9px; border-top-right-radius: 9px; }}
QFrame#rule {{ background: {EDGE_SOFT}; border: none; }}
QFrame#ruleStrong {{ background: {EDGE}; border: none; }}
QFrame#speech {{ background: {RAISED}; border: 1px solid {BUTTON_EDGE}; border-radius: 8px; }}
QLabel#example {{ font-style: italic; }}
QFrame#livePill {{ background: {BG}; border: 1px solid {ACCENT}; border-radius: 12px; }}
QLabel#liveState {{ color: {ACCENT}; font-size: 14pt; }}
QFrame#phrase {{ background: {SURFACE}; border: 1px solid {EDGE}; border-radius: 7px; }}
QFrame#phrase[chosen="true"] {{ border: 1px solid {ACCENT}; background: {RAISED}; }}
QLabel#spoken {{ font-family: "Cascadia Mono", "Consolas"; font-size: 11pt; }}
QLabel#groupTitle {{ font-size: 13pt; font-weight: 600; }}
QLabel#cardTitle {{ font-size: 15pt; font-weight: 600; }}
QLabel#columnHead {{ font-size: 12pt; font-weight: 600; }}
QLabel#pageTitleSmall {{ font-size: 18pt; font-weight: 600; }}
QLabel#droneTitle {{ font-size: 28pt; font-weight: 700; }}
QLabel#droneRole {{ color: {ACCENT}; font-size: 14pt; }}
QLineEdit#bigSearch {{ border-radius: 8px; font-size: 11pt; padding-left: 8px; }}
QLabel#keyHint {{ color: {ACCENT}; border: 1px solid {ACCENT}; border-radius: 5px; padding: 1px 6px; font-size: 9pt; }}
QLabel#pageTitle {{ font-size: {FONT_TITLE}pt; font-weight: 600; }}
QLabel#subhead {{ color: {ACCENT}; font-weight: 600; padding-top: 6px; }}
QLabel#value {{ color: {DIM}; }}
"""

MENU_STYLE = f"""
QMenu {{ background: {BG}; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 8px 24px 8px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {BUTTON_HOVER}; }}
QMenu::item:disabled {{ color: {DIM}; }}
QMenu::separator {{ height: 1px; background: {EDGE_SOFT}; margin: 4px 8px; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; border: 1px solid {EDGE}; border-radius: 4px; }}
QMenu::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({_ASSETS}/check.png); }}
QMenu::right-arrow {{ width: 12px; height: 12px; margin-right: 6px; }}
"""

_accent = ACCENT  # the active drone's colour (media/theme.py); the application sets it when she changes


def set_accent(color: str) -> None:
    """The colour of what is chosen, focused or a title in every window opened from now on: the active drone's."""
    global _accent
    if isinstance(color, str) and len(color) == 7 and color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:]):
        previous, _accent = _accent, color.lower()
        app = QApplication.instance()
        if app is not None and previous != _accent:
            for window in app.topLevelWidgets():
                if not window.isVisible():
                    continue
                sheet = window.styleSheet()
                if sheet == _in_accent(STYLE, previous) or getattr(window, "_accent_track", None):
                    _transition_theme(window, previous)


def accent() -> str:
    return _accent


def _transition_theme(window, previous):
    track = getattr(window, "_accent_track", None)
    if track is None:
        def paint(value):
            window.setStyleSheet(_in_accent(STYLE, value.name()))
        track = window._accent_track = Track(window, QColor(previous), paint)
    track.to(QColor(_accent), 160)


def _in_accent(sheet: str, color=None) -> str:
    color = color or _accent
    if color == ACCENT:
        return sheet
    from PySide6.QtGui import QColor

    ink = QColor(color)
    while widgets._luminance(ink) < 0.40:
        ink = QColor.fromRgbF(*(v * .9 + .1 for v in ink.getRgbF()[:3]))
    fill, words = widgets.filled(QColor(color).name())
    return sheet.replace(_FILL, fill).replace(_INK, words).replace("#d3b3ff", ink.lighter(125).name()).replace(ACCENT, ink.name())


def style() -> str:
    """The shared look in the active drone's colour. It follows the current accent."""
    return _in_accent(STYLE)


def menu_style() -> str:
    return _in_accent(MENU_STYLE)


from . import chrome, live  # noqa: E402 - they use the accent above


class EmptyHint(QLabel):
    """What an empty list or table says instead of being a blank box: one quiet line in its middle.
    `refresh()` after the view was filled shows or hides it."""

    def __init__(self, view, text: str) -> None:
        super().__init__(text, view.viewport())
        self.view = view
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
        self.setGeometry(area.adjusted(16, 8, -16, -8))

    def _changed(self, *_args) -> None:
        self.refresh()

    def refresh(self) -> None:
        try:
            model = self.view.model()
            self.setVisible(model is None or model.rowCount() == 0)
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
    QWidget#content QPushButton {{ background: #ffffff; color: {ink}; border: 1px solid #a9a2b5; }}
    QWidget#content QPushButton:hover {{ background: #ece7ef; }}
    QWidget#content QPushButton:focus {{ border: 2px solid {ink}; }}
    QWidget#content QPushButton[primary="true"] {{ background: {fill}; color: {words}; border-color: {fill}; }}
    QWidget#content QPushButton[primary="true"]:disabled {{ background: #ddd7e2; color: #7a7388; border-color: #ddd7e2; }}
    QWidget#content QPushButton[link="true"] {{ background: transparent; border: none; color: {dim}; }}
    QWidget#content QPushButton[part] {{ background: transparent; border: 2px solid transparent; border-radius: 7px; padding: 7px 1px; font-size: 11pt; }}
    QWidget#content QPushButton[part]:hover {{ background: transparent; }}
    QWidget#content QPushButton[part]:checked {{ background: transparent; color: {words}; }}
    QWidget#content QPushButton[part]:focus {{ border-color: {ink}; }}
    QWidget#content QPushButton[corner="true"] {{ background: rgba(20,16,31,90); border: 2px solid #cfc9dc; border-radius: 6px; padding: 0; }}
    QWidget#content QPushButton[corner="true"]:hover {{ border-color: #ffffff; background: rgba(20,16,31,150); }}
    QWidget#content QPushButton[corner="true"]:checked {{ background: {fill}; border-color: #ffffff; image: url({_ASSETS}/check.png); }}
    QWidget#content QPushButton[corner="true"]:focus {{ border: 3px solid #ffffff; }}
    """


class SettingsDialog(UtilityDialog):
    """Sections on the left, one page of them on the right. Every setting says in plain words what it does (no hovering
    needed), sliders show their value, the search finds a setting by any word of its text, and a page can be put back to
    the standard values. Nothing is written until Save; the Look page also has Apply, which commits that page alone."""

    look_applied = Signal()  # Apply on the Look page: the settings hold the new look and place, the application shows them

    CONTROL_W = 280
    SIDE_W, RAIL_W = 206, 62  # the sidebar with its names, and as icons alone beside the pages that need the width
    _last_section = 0  # the section that was open last time, for this run of the application

    def __init__(self, settings: Settings, microphones: list[str], voice_status: str, ai_check, parent=None, place: look_page.Place | None = None,
                 hub=None) -> None:
        """`ai_check(model)` -> the state of the local model; called on a thread of its own. `place`: the avatar on the
        desktop as it is now, for the preview of the Look page. `hub` (live.Hub): the running application; without it there
        are only the settings, no drones, commands or connections."""
        super().__init__(parent)
        self.setWindowTitle("DroneDesk")
        self.setStyleSheet(style())
        self.setMinimumSize(940, 560)
        self.settings, self.hub = settings, hub
        self._place = place or look_page.Place(QPixmap(), (170, 220), (settings.ui.x if settings.ui.x is not None else 10 ** 6, settings.ui.y if settings.ui.y is not None else 10 ** 6))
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
        self._wake_words: dict[str, str] = {}  # what was typed for a drone before another one was chosen in this window
        from ..characters import current

        self.character = current(settings.ui.character, settings.ui.avatar)

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        bar = QWidget()
        bar.setObjectName("side")
        bar.setAttribute(Qt.WA_StyledBackground)
        bar.setFixedWidth(self.SIDE_W)
        self._bar = bar
        self._bar_width = Track(bar, float(self.SIDE_W), lambda v: bar.setFixedWidth(round(v)))
        side = QVBoxLayout(bar)
        side.setContentsMargins(10, 14, 10, 12)
        side.setSpacing(10)
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Найти настройку…", "Find a setting…"))
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName(self.search.placeholderText())
        self.search.setMinimumHeight(32)
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self.find)
        self.sections = widgets.SectionList()
        self.sections.setSpacing(1)
        self.sections.setIconSize(QSize(19, 19))
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.sections.setAccessibleName(T("Разделы", "Sections"))
        self.nothing = QLabel(T("Ничего не нашлось. Попробуйте другое слово.", "Nothing found. Try another word."))
        self.nothing.setProperty("role", "note")
        self.nothing.setWordWrap(True)
        self.nothing.setAlignment(Qt.AlignCenter)
        self.nothing.hide()
        side.addWidget(self.search)
        side.addWidget(self.sections, 1)
        outer.addWidget(bar)

        self.content = QWidget()
        self.content.setObjectName("content")
        self.content.setAttribute(Qt.WA_StyledBackground)
        inside = QVBoxLayout(self.content)
        inside.setContentsMargins(0, 0, 0, 0)
        inside.setSpacing(0)
        self.pages = QStackedWidget()
        inside.addWidget(self.pages, 1)
        inside.addWidget(self.nothing, 1)
        outer.addWidget(self.content, 1)

        if hub is not None:
            self._drones()
        self._microphone(microphones)
        self._look()
        if hub is not None:
            self._commands()
            self._connections()
        self._ai()
        self._general()
        self._voice(voice_status)
        self._manner()
        self._player()
        self._schedule()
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
        self.apply_look = QPushButton(T("Применить", "Apply"))
        self.apply_look.setToolTip(T("Сохранить место и вид аватара сейчас, не закрывая окно.", "Save the avatar's place and look now, without closing the window."))
        self.apply_look.clicked.connect(self._apply_look)
        self.save = QPushButton(T("Сохранить", "Save changes"))
        self.save.clicked.connect(self.accept)
        buttons.addWidget(self.foot_note)
        buttons.addWidget(self.reset)
        buttons.addStretch(1)
        buttons.addWidget(self.credit)
        for button, main in ((self.cancel, False), (self.apply_look, True), (self.save, True)):
            button.setProperty("primary", main)
            button.setMinimumSize(96, 36)
            buttons.addWidget(button)
        under.addLayout(buttons)
        inside.addWidget(self.footer)
        for button in self.findChildren(QPushButton):  # Enter in the search or in a field must not save and close the window
            button.setAutoDefault(False)
            button.setDefault(False)
        self._look_changed()

        self.sections.currentRowChanged.connect(self._show)
        self.search.textChanged.connect(self._filter)
        self.sections.setCurrentRow(min(type(self)._last_section, self.sections.count() - 1))
        self._check_ai()
        area = self.screen().availableGeometry() if self.screen() is not None else None
        self.resize(min(1080, int(area.width() * 0.95)) if area else 1080, min(660, int(area.height() * 0.9)) if area else 660)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._show(self.sections.currentRow())
        if self.hub is not None:
            self._live.start()

    def done(self, result: int) -> None:  # accept, reject, or the window's close button
        self._ai_again.stop()
        self._live.stop()
        self._test_mic(False)
        super().done(result)

    # ------------------------------------------------------------------ the building blocks of a page
    def _page(self, name: str, intro: str = "", icon: str = "settings", card: bool = True) -> None:
        """A new section: its line in the sidebar and its page, opened by a title and what the page is about."""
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
            column.addWidget(self._hint(hint, 4 if isinstance(box, widgets.Switch) else 26))  # under its words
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

    def open_page(self, page: QWidget) -> None:
        self.sections.setCurrentRow(next(i for i in range(self.pages.count()) if self.pages.widget(i) is page or self.pages.widget(i).isAncestorOf(page)))

    def refresh_connections(self) -> None:
        self.connections.refresh()
        self.commands.refresh_connections()

    def follow_drone(self) -> None:
        """Another drone was chosen while the window is open: what is about her, and her colour."""
        from ..characters import BY_ID

        self._wake_words[self.character.id] = self.wake_words.text()
        self.character = BY_ID[self.hub.current()]
        self._name_drone()
        self._load_wake_words(self.settings)
        self.drone_status.refresh()
        self.preview.set_place(self.hub.place())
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
        if page is self.drones:
            self.drones.tick()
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
        self._page(T("Микрофон и имя", "Voice Setup"), icon="mic", card=False)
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
        sense.setToolTip(T("Выше: слышит тихую речь, но чаще реагирует на шум. Ниже: не замечает фон, но говорить нужно громче.",
                           "Higher: hears quiet speech but reacts to noise more often. Lower: ignores the background, but you have to speak up."))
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
        cap.setToolTip(T("В шуме тишина после слов может не наступить: через столько секунд она перестаёт слушать и выполняет "
                         "то, что услышала.",
                         "In a noisy room the silence after your words may never come: after this many seconds she stops "
                         "listening and acts on what she heard."))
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
        keys = QWidget()
        row = QHBoxLayout(keys)
        row.setContentsMargins(4, 0, 4, 0)
        row.addWidget(QLabel(T("Горячая клавиша", "Keyboard shortcut")), 1)
        row.addWidget(self.hotkey)
        self._add(keys, T("горячая клавиша сочетание", "hotkey keyboard shortcut"))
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
        self.advanced.setStyleSheet(f"color: {TEXT};")
        self.advanced.toggled.connect(self._open_advanced)
        card.addWidget(self.advanced)
        self._details = QWidget()
        details = QVBoxLayout(self._details)
        details.setContentsMargins(4, 0, 0, 0)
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
        left.addStretch(1)
        if self.hub is not None:
            self.drone_status = live.DroneStatus(self.hub)
            sides.addWidget(self.drone_status, 0, Qt.AlignTop)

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
        self._page(T("Голос", "Voice"), T("Как она звучит.", "How she sounds."), icon="volume")
        self.speed = _slider(70, 150, int(s.voice.speed * 100))
        self._bind(lambda v: self.speed.setValue(int(v.voice.speed * 100)))
        self._slider_row(T("Скорость речи", "Speech speed"), self.speed, lambda v: f"×{v / 100:.2f}",
                         T("×1.00 — обычная. Больше — быстрее, меньше — медленнее.", "×1.00 is normal. More is faster, less is slower."))
        self.volume = _slider(10, 100, int(s.voice.volume * 100))
        self._bind(lambda v: self.volume.setValue(int(v.voice.volume * 100)))
        self._slider_row(T("Громкость голоса", "Voice volume"), self.volume, lambda v: f"{v} %",
                         T("Только её голос. Общая громкость Windows не меняется.", "Her voice only. The Windows volume does not change."))
        self._subhead(T("Сведения", "About"))
        engine = {"xtts": T("XTTS-v2 (голос дрона)", "XTTS-v2 (Russian only; RVC speaks in English)"),
                  "rvc": T("RVC (голос дрона)", "RVC (drone voice)")}.get(s.voice.backend, Path(s.voice.model_path).name)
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
                   T("Для простого разговора и для сказанного своими словами. Работает на этом компьютере через Ollama, в интернет ничего не уходит.",
                     "For plain talk and for things said in your own words. It runs on this computer through Ollama; nothing goes to the internet."))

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
        still.setStyleSheet(f"color: {DIM}; font-size: 11pt;")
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

    def _pair(self, name: str, control: QWidget, hint: str) -> QWidget:
        """A name and, right beside it in one column, its control. What it does is in the tooltip."""
        box = QWidget()
        box.setToolTip(hint)
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        words = QLabel(name)
        words.setStyleSheet("font-size: 13pt;")
        words.setFixedWidth(210)
        words.setBuddy(control)
        control.setAccessibleName(name)
        control.setAccessibleDescription(hint)
        row.addWidget(words)
        if isinstance(control, widgets.Switch):
            control.setFixedWidth(control.W + 12)
            row.addWidget(control)
            row.addStretch(1)
        else:
            row.addWidget(control, 1)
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
        scroll.setStyleSheet("QScrollArea#lookScroll, QWidget#lookPanel { background: transparent; border: none; }")
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setFixedWidth(330)
        scroll.setWidget(panel)
        sides.addWidget(scroll)
        self._rows.append((self._index, box, T("внешний вид аватар анимация яркая обычная мягкая сдержанная выключена батарея поверх всех окон заставка при запуске место угол рабочий стол монитор размер больше меньше масштаб аватара плеера",
                                              "look appearance avatar animation vivid normal subtle off battery always on top startup intro place corner desktop monitor size bigger smaller scale avatar player")))
        # The standard place is the bottom right corner of the main monitor, as on the first start.
        self._bind(lambda v: None if v is self.settings else self.preview.to_standard())
        self.animation.currentIndexChanged.connect(self._look_changed)
        self.on_top.toggled.connect(self._look_changed)
        self.intro_on_start.toggled.connect(self._look_changed)
        self.preview.moved.connect(self._look_changed)
        self._show_size()

    def _sizes(self, column) -> None:
        """How large each drone is, and the player."""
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
        self.player_size = add(T("Плеер", "Player"), PLAYER_SIZES, lambda v: percent(v.media.size, *PLAYER_SIZES))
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
                                       or self.player_size.value() != percent(self.settings.media.size, *PLAYER_SIZES)
                                       or any(s.value() != u.size_of(f) for f, s in self.sizes.items()))

    def _commit_look(self) -> None:
        u = self.settings.ui
        u.animation, u.always_on_top, u.intro_on_start = self.animation.currentData(), self.on_top.isChecked(), self.intro_on_start.isChecked()
        u.sizes = {**(u.sizes if isinstance(u.sizes, dict) else {}), **{f: s.value() for f, s in self.sizes.items()}}
        self.settings.media.size = self.player_size.value()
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
        m = self.settings.media
        self._page(T("Плеер", "Player"), T("Маленький плеер рядом с аватаром: ваши файлы и то, что играет в других приложениях.",
                                           "The small player next to the avatar: your files and what plays in other apps."), icon="music")
        self.media_enabled = widgets.Switch(T("Показывать плеер рядом с аватаром", "Show the player next to the avatar"))
        self._bind(lambda v: self.media_enabled.setChecked(v.media.enabled))
        self._check(self.media_enabled)
        self.media_folders = QLineEdit()
        self.media_folders.setPlaceholderText(T("Музыка и папка Media", "Music and the Media folder"))
        self._bind(lambda v: self.media_folders.setText("; ".join(v.media.folders)))
        browse = QPushButton(T("Добавить…", "Add…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._add_folder)
        line = QHBoxLayout()
        line.addWidget(self.media_folders, 1)
        line.addWidget(browse)
        self._row(T("Папки с музыкой", "Music folders"), line,
                  T("Где искать ваши файлы. Пусто: папка «Музыка» Windows и папка Media самого DroneDesk. Несколько папок разделяются точкой с запятой.",
                    "Where to look for your files. Empty: the Windows Music folder and DroneDesk's own Media folder. Several folders are separated by semicolons."))
        self.media_source = QComboBox()
        for label, value in ((T("Авто (то, что играет)", "Auto (what plays)"), "auto"), (T("Мои файлы", "My files"), "local"),
                             (T("Яндекс Музыка", "Yandex Music"), "yandex"), ("Spotify", "spotify"), (T("Браузер", "Browser"), "browser")):
            self.media_source.addItem(label, value)
        self._bind(lambda v: self._pick(self.media_source, v.media.source))
        self._row(T("Чем управлять", "What to control"), self.media_source,
                  T("Что показывает плеер и к чему относятся «пауза» и «следующий трек». «Авто» выбирает то, что играет сейчас.",
                    "What the player shows and what “pause” and “next track” act on. “Auto” picks what plays now."))
        self.media_external = widgets.Switch(T("Видеть Яндекс Музыку, Spotify и браузеры", "See Yandex Music, Spotify and browsers"))
        self._bind(lambda v: self.media_external.setChecked(v.media.show_external))
        self._check(self.media_external, T("Плеер покажет трек из этих приложений и сможет ставить его на паузу.", "The player shows the track from these apps and can pause it."))

        self.media_lyrics = widgets.Switch(T("Искать тексты песен в интернете", "Find lyrics online"))
        self._bind(lambda v: self.media_lyrics.setChecked(v.media.lyrics_online))
        self._check(self.media_lyrics, T("Пока плеер на экране, на сайт lrclib.net уходят название и исполнитель песни: ваши файлы, Яндекс Музыка, Spotify. Видео из браузера только по кнопке. Найденное хранится на этом компьютере.",
                                         "While the player is on screen, the song's title and artist are sent to lrclib.net: your files, Yandex Music, Spotify. Browser videos only when you press the button. What is found is kept on this computer."))
        self.media_look = widgets.Switch(T("Плеер в цветах песни", "Song colours in the player"))
        self._bind(lambda v: self.media_look.setChecked(v.media.show_look))
        self._check(self.media_look, T("Плеер берёт цвета обложки того, что играет: ваших файлов, Яндекс Музыки, Spotify, браузера.",
                                       "The player takes the colours of the cover that plays: your files, Yandex Music, Spotify, a browser."))

        self._subhead(T("Где и как он стоит", "Where and how it sits"))
        self.media_follow = widgets.Switch(T("Следовать за аватаром", "Follow the avatar"))
        self._bind(lambda v: self.media_follow.setChecked(v.media.placement == "follow"))
        self._check(self.media_follow, T("Выключите, чтобы поставить плеер мышью куда угодно.", "Switch off to drag the player anywhere."))
        self.media_on_top = widgets.Switch(T("Плеер поверх всех окон", "Player always on top"))
        self._bind(lambda v: self.media_on_top.setChecked(v.media.always_on_top))
        self._check(self.media_on_top)
        self.media_auto_hide = widgets.Switch(T("Сворачивать в кнопку, когда мышь далеко", "Collapse to a button when the mouse is away"))
        self._bind(lambda v: self.media_auto_hide.setChecked(v.media.auto_hide))
        self._check(self.media_auto_hide)
        self.media_resume = widgets.Switch(T("Помнить трек и место в нём", "Remember the track and the place in it"))
        self._bind(lambda v: self.media_resume.setChecked(v.media.resume))
        self._check(self.media_resume, T("После перезапуска музыка продолжится с того же места.", "After a restart the music goes on from the same place."))

        self._subhead(T("Пока она говорит", "While she speaks"))
        self.media_duck = widgets.Switch(T("Приглушать музыку, пока дрон говорит", "Lower the music while the drone speaks"))
        self._bind(lambda v: self.media_duck.setChecked(v.media.duck))
        self._check(self.media_duck, T("Чтобы её ответ было слышно поверх музыки.", "So that her answer is heard over the music."))
        self.media_duck_level = _slider(5, 100, m.duck_level)
        self._bind(lambda v: self.media_duck_level.setValue(v.media.duck_level))
        duck_row = self._slider_row(T("Громкость музыки при речи", "Music volume while she speaks"), self.media_duck_level, lambda v: f"{v} %",
                                    T("Сколько остаётся от громкости музыки, пока она говорит.", "How much of the music's volume stays while she speaks."))
        self.media_duck_external = widgets.Switch(T("И музыку в Яндексе и Spotify", "And the music in Yandex and Spotify"))
        self._bind(lambda v: self.media_duck_external.setChecked(v.media.duck_external))
        external_row = self._check(self.media_duck_external, T("Меняется громкость самого приложения в микшере. Общая громкость Windows не трогается.",
                                                               "The app's own mixer volume changes. The Windows volume is never touched."), indent=True)
        for dependent in (duck_row, external_row):
            self.media_duck.toggled.connect(dependent.setEnabled)
            dependent.setEnabled(self.media_duck.isChecked())

        self._subhead(T("Танец и цвет", "Dance and colour"))
        self.media_dance = widgets.Switch(T("Аватар двигается под музыку", "The avatar moves to the music"))
        self._bind(lambda v: self.media_dance.setChecked(v.media.dance))
        self._check(self.media_dance)
        self.media_dance_level = _slider(0, 100, m.dance_intensity)
        self._bind(lambda v: self.media_dance_level.setValue(v.media.dance_intensity))
        dance_row = self._slider_row(T("Сила движений", "Movement strength"), self.media_dance_level, lambda v: f"{v} %")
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
        line.addWidget(self.swatch)
        line.addWidget(self.media_nori_accent, 1)
        line.addWidget(choose)
        self._row(T("Цвет плеера у Нори", "Nori's player colour"), line,
                  T("У Узи плеер фиолетовый, у остальных дронов золотой; свой цвет выбирается только для Нори.",
                    "Uzi's player is purple, the other drones' is gold; only Nori's colour is yours to choose."))

    def _schedule(self) -> None:
        s = self.settings
        self._page(T("Расписание", "Schedule"), T("Встречи из вашего календаря: она предупредит заранее. Необязательно.",
                                                 "Meetings from your calendar: she warns you ahead. Optional."), icon="calendar")
        self.remind_minutes = QSpinBox()
        self.remind_minutes.setRange(1, 120)
        self.remind_minutes.setSuffix(T(" мин", " min"))
        self._bind(lambda v: self.remind_minutes.setValue(v.calendar.remind_minutes))
        self._row(T("Напоминать о встрече за", "Remind about a meeting"), self.remind_minutes)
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
                  T("В Google Календаре: настройки календаря → «Закрытый адрес в формате iCal», вставьте его сюда. Несколько — через запятую. "
                    "Этот адрес — ваш секрет: он хранится только на этом компьютере. Календарь читается раз в час, ничего не отправляется.",
                    "In Google Calendar: calendar settings → “Secret address in iCal format”, paste it here. Several: separated by commas. "
                    "This address is your secret: it is kept only on this computer. The calendar is read once an hour; nothing is sent."))

    def _battery(self) -> None:
        self._page(T("Батарея", "Battery"),
                   T("Слушать имя значит распознавать каждую фразу в комнате: это больше всего нагружает процессор и батарею.",
                     "Listening for her name means recognising every phrase in the room: that is what loads the processor and the battery most."), icon="battery")
        self.power_saver = widgets.Switch(T("Экономить заряд", "Save battery"))
        self._bind(lambda v: self.power_saver.setChecked(v.power.saver))
        self._check(self.power_saver, T("Когда заряд низкий (или включена экономия Windows), она слушает только после клика по аватару или горячей клавиши. "
                                        "С зарядкой снова откликается на имя.",
                                        "When the battery is low (or Windows battery saver is on) she listens only after a click on the avatar or the hotkey. "
                                        "On the charger she answers to her name again."))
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
            swap.remember(design.LIGHT if before == self._look_index else BG)
        width = self._bar.width()
        self.pages.setCurrentIndex(row)
        look = row == self._look_index
        self.footer.setVisible(row not in self._acting)
        self.apply_look.setVisible(look)
        self.save.setVisible(not look)
        self.credit.setVisible(look)
        self.save.setText(T("Сохранить", "Save") if row == self._ai_index else T("Сохранить", "Save changes"))
        self.foot_note.setVisible(look)
        self._paint_content()
        self._side(rail=self.hub is not None and not self.search.text() and (look or self.pages.currentWidget() in (self.drones, self.commands)))
        if changed:
            self._test_mic(False)
        if self.hub is not None and row in self._acting:
            self.refresh_connections()
        if changed:
            self.layout().activate()
            swap.play(dy=1 if row > before else -1, back=design.LIGHT if look else BG)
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
        self.search.setVisible(not rail)
        for i in range(self.sections.count()):
            item = self.sections.item(i)
            item.setText("" if rail else item.data(Qt.AccessibleTextRole))
            item.setToolTip(item.data(Qt.AccessibleTextRole) if rail else "")
        self.sections.sync()

    def find(self) -> None:
        """Ctrl+F: on a page with the narrow sidebar the search has to come back first."""
        self._side(rail=False)
        self.search.setFocus()

    def _paint_content(self) -> None:
        """The Look page is light, the others are dark: the page with its buttons changes, the sidebar stays."""
        from ..characters import BY_ID

        look = self.pages.currentIndex() == self._look_index
        # Only the page itself and the row under it are dressed: a sheet on what holds all the pages would restyle every one of them.
        light = _light_style()
        for part, sheet in ((self._look_box, light.replace("QWidget#content", "QWidget#lookBox")),
                            (self.footer, light.replace("QWidget#content", "QWidget#footer") if look else "")):
            if part.styleSheet() != sheet:
                part.setStyleSheet(sheet)
        self.reset.setText(T("Сбросить", "Reset") if look else T("Вернуть стандартные", "Restore defaults"))
        name = BY_ID[self.character.id].display_name
        self.foot_note.setText(T("Перетащите её на место.", f"Drag {name} to place her."))

    def _filter(self, text: str) -> None:
        """The search: only the rows with these letters stay, and only the sections that still have a row."""
        needle = text.strip().lower().replace("ё", "е")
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
        first = None
        for i in range(self.sections.count()):
            empty = bool(needle) and not hits.get(i)
            self.sections.item(i).setHidden(empty)
            if first is None and not empty:
                first = i
        self.nothing.setVisible(first is None)
        self.pages.setVisible(first is not None)
        self.footer.setVisible(first is not None and self.sections.currentRow() not in self._acting)
        if first is not None and (self.sections.currentRow() < 0 or self.sections.item(self.sections.currentRow()).isHidden()):
            self.sections.setCurrentRow(first)
        self.sections.sync()

    def restore_page(self) -> None:
        """The standard values into the open page's controls. Saved only by Save, like any other change."""
        standard = Settings()
        for load in self._binds.get(self.pages.currentIndex(), []):
            load(standard)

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
        self.swatch.setStyleSheet(f"background: {text if ok else 'transparent'}; border: 1px solid {EDGE}; border-radius: 6px;")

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
        self.ai_box.setStyleSheet(f"QFrame#aiBox {{ background: {back}; border: 1px solid {EDGE if plain else colour}; border-radius: 10px; }}")
        self.ai_status.setStyleSheet(f"color: {colour if status != 'off' else TEXT}; font-size: 14pt; font-weight: 600;")
        self.ai_advice.setStyleSheet("font-size: 11pt;")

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
        s.power.saver = self.power_saver.isChecked()
        s.power.below_percent = self.power_below.value()
        s.voice.speed = self.speed.value() / 100
        s.voice.volume = self.volume.value() / 100
        s.ai.enabled = self.ai_enabled.isChecked()
        s.ai.model = self.ai_model.text().strip() or s.ai.model
        s.ai.remember_chat = self.ai_remember.isChecked()
        s.calendar.remind_minutes = self.remind_minutes.value()
        s.calendar.ics = [part.strip() for part in self.ics.text().split(",") if part.strip()]
        self._commit_look()
        s.ui.easter_eggs = self.easter_eggs.isChecked()
        s.ui.idle_remarks = self.idle_remarks.isChecked()
        s.ui.idle_voice = self.idle_voice.isChecked()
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
        if self.media_follow.isChecked():
            m.placement = "follow"
        elif m.placement == "follow":
            m.placement = "manual"
        m.auto_hide = self.media_auto_hide.isChecked()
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
        hint = QLabel(T("Своя фраза запускает несколько обычных команд по порядку. Например: «рабочий режим» → «открой хром», "
                        "«громкость 30». Шаг — только то, что она и так понимает; команды с подтверждением в цепочку не входят.",
                        "A phrase of your own runs a few ordinary commands in order. For example: “work mode” → “open chrome”, "
                        "“volume 30”. A step is only something she already understands; commands that need a confirmation "
                        "cannot be part of a chain."))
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
