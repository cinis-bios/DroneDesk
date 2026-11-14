"""Settings and alias manager - plain, in her language (Russian or English), only what a user actually changes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QScrollArea, QWidget, 
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from .. import i18n
from ..config import Settings
from ..i18n import T
from ..commands.custom import MAX_STEPS, CustomStore
from ..memory import AliasStore

# One look for every window with controls (settings, lists, panels, the help). The tokens: what each colour is for.
BG, SURFACE, RAISED = "#120e1f", "#1c1630", "#241c3c"  # the window, a field or a list, a header or a pressed thing
EDGE, EDGE_SOFT = "#3a3058", "#2e2648"  # the outline of something you can type or click in; a group's frame
TEXT, DIM, ACCENT = "#ece6ff", "#9a90b8", "#bd8dfb"  # words; notes and hints; what is chosen, focused or a title
BUTTON, BUTTON_HOVER, BUTTON_EDGE = "#2a2045", "#352a58", "#4a3d70"
DANGER = "#ff8fa3"  # why something could not be done
_ASSETS = (Path(__file__).parent / "assets").as_posix()

STYLE = f"""
QDialog {{ background: {BG}; color: {TEXT}; }}
QLabel, QCheckBox, QGroupBox, QRadioButton {{ color: {TEXT}; font-size: 10pt; }}
QLabel[role="note"] {{ color: {DIM}; font-size: 9pt; }}
QLabel[role="error"] {{ color: {DANGER}; }}
QLabel:disabled, QCheckBox:disabled {{ color: #6f6690; }}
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
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {{ color: #6f6690; border-color: {EDGE_SOFT}; }}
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
QPushButton:disabled {{ color: #6f6690; border-color: {EDGE_SOFT}; }}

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
QSlider::sub-page:horizontal {{ background: {BUTTON_EDGE}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; margin: -6px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #d3b3ff; }}

QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px 6px; }}

QListWidget#sections {{ background: transparent; border: none; font-size: 10pt; }}
QListWidget#sections::item {{ padding: 8px 10px; border-radius: 6px; border-left: 3px solid transparent; }}
QListWidget#sections::item:hover {{ background: {SURFACE}; }}
QListWidget#sections::item:selected {{ background: {BUTTON}; color: {TEXT}; border-left: 3px solid {ACCENT}; }}
QLabel#pageTitle {{ font-size: 15pt; font-weight: 600; }}
QLabel#subhead {{ color: {ACCENT}; font-weight: 600; padding-top: 6px; }}
QLabel#value {{ color: {DIM}; }}
"""

MENU_STYLE = f"""
QMenu {{ background: #160f26; color: {TEXT}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 10px; border-radius: 6px; }}
QMenu::item:selected {{ background: {BUTTON_HOVER}; }}
QMenu::item:disabled {{ color: #6f6690; }}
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
        _accent = color.lower()


def accent() -> str:
    return _accent


def _in_accent(sheet: str) -> str:
    if _accent == ACCENT:
        return sheet
    from PySide6.QtGui import QColor

    return sheet.replace("#d3b3ff", QColor(_accent).lighter(125).name()).replace(ACCENT, _accent)


def style() -> str:
    """The shared look in the active drone's colour. Windows take it when they open (an open one keeps its colour)."""
    return _in_accent(STYLE)


def menu_style() -> str:
    return _in_accent(MENU_STYLE)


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


AI_STATUS_EN = {"ready": "Ready", "not_installed": "Model not installed", "unavailable": "Ollama is not running",
                "unknown": "Not checked", "loading": "Loading", "error": "Error"}
AI_STATUS = {
    "ready": "Готова",
    "not_installed": "Модель не установлена",
    "unavailable": "Ollama не запущена",
    "unknown": "Не проверена",
    "loading": "Загружается",
    "error": "Ошибка",
}


def _slider(minimum: int, maximum: int, value: int) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(minimum, maximum)
    s.setValue(value)
    return s


def _ai_advice(status: str, model: str) -> str:
    """What to do about the state of the local model, in one line a newcomer can follow."""
    return {
        "ready": T("Всё в порядке: с ней можно разговаривать.", "All good: you can talk to her."),
        "unavailable": T("Программа Ollama не запущена. Запустите её (значок ламы в трее) и нажмите «Проверить».",
                         "The Ollama program is not running. Start it (the llama icon in the tray) and press “Check”."),
        "not_installed": T(f"Модель ещё не скачана. Откройте терминал и выполните: ollama pull {model}",
                           f"The model is not downloaded yet. Open a terminal and run: ollama pull {model}"),
        "loading": T("Модель загружается, подождите немного.", "The model is loading, wait a little."),
        "error": T("Модель не ответила. Перезапустите Ollama и проверьте ещё раз.", "The model did not answer. Restart Ollama and check again."),
    }.get(status, "")


class SettingsDialog(QDialog):
    """Sections on the left, one page of them on the right. Every setting says in plain words what it does (no hovering
    needed), sliders show their value, the search finds a setting by any word of its text, and a page can be put back to
    the standard values. Nothing is written until Save."""

    CONTROL_W = 280
    _last_section = 0  # the section that was open last time, for this run of the application

    def __init__(self, settings: Settings, microphones: list[str], voice_status: str, ai_check, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Настройки DroneDesk", "DroneDesk settings"))
        self.setStyleSheet(style())
        self.setMinimumSize(700, 420)
        self.settings = settings
        self._ai_check = ai_check
        self._rows: list[tuple[int, QWidget, str]] = []  # (page, the row, its words for the search)
        self._subheads: list[QWidget] = []
        self._binds: dict[int, list] = {}  # page -> what puts a Settings object's values into its controls
        self._layouts: list[QVBoxLayout] = []
        from ..characters import current

        self.character = current(settings.ui.character, settings.ui.avatar)

        outer = QVBoxLayout(self)
        body = QHBoxLayout()
        body.setSpacing(14)
        side = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(T("Найти настройку…", "Find a setting…"))
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(196)
        self.sections = QListWidget()
        self.sections.setObjectName("sections")
        self.sections.setFixedWidth(196)
        self.sections.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nothing = QLabel(T("Ничего не нашлось. Попробуйте другое слово.", "Nothing found. Try another word."))
        self.nothing.setProperty("role", "note")
        self.nothing.setWordWrap(True)
        self.nothing.setFixedWidth(196)
        self.nothing.hide()
        side.addWidget(self.search)
        side.addWidget(self.sections, 1)
        side.addWidget(self.nothing)
        self.pages = QStackedWidget()
        body.addLayout(side)
        body.addWidget(self.pages, 1)
        outer.addLayout(body, 1)

        self._general()
        self._microphone(microphones)
        self._voice(voice_status)
        self._manner()
        self._ai()
        self._look()
        self._player()
        self._schedule()
        self._battery()
        for layout in self._layouts:
            layout.addStretch(1)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(T("Сохранить", "Save"))
        buttons.button(QDialogButtonBox.Cancel).setText(T("Отмена", "Cancel"))
        self.reset = buttons.addButton(T("Вернуть стандартные на этой странице", "Restore this page's defaults"), QDialogButtonBox.ResetRole)
        self.reset.setToolTip(T("Только поля этой страницы. Ничего не сохраняется, пока не нажата «Сохранить».",
                                "Only this page's fields. Nothing is saved until “Save” is pressed."))
        self.reset.clicked.connect(self.restore_page)
        for button in buttons.buttons():  # Enter in the search or in a field must not save and close the window
            button.setAutoDefault(False)
            button.setDefault(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.sections.currentRowChanged.connect(self._show)
        self.search.textChanged.connect(self._filter)
        self.sections.setCurrentRow(min(type(self)._last_section, self.sections.count() - 1))
        self._check_ai()
        area = self.screen().availableGeometry() if self.screen() is not None else None
        self.resize(820, min(600, int(area.height() * 0.9)) if area else 600)

    # ------------------------------------------------------------------ the building blocks of a page
    def _page(self, name: str, intro: str) -> None:
        """A new section: its line in the list on the left and its page, opened by a title and what the page is about."""
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 0, 12, 8)
        layout.setSpacing(14)
        title = QLabel(name)
        title.setObjectName("pageTitle")
        layout.addWidget(title)
        about = QLabel(intro)
        about.setProperty("role", "note")
        about.setWordWrap(True)
        layout.addWidget(about)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        self.pages.addWidget(scroll)
        self.sections.addItem(name)
        self._layouts.append(layout)

    @property
    def _index(self) -> int:
        return len(self._layouts) - 1

    def _add(self, row: QWidget, words: str) -> QWidget:
        self._layouts[-1].addWidget(row)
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
        label = QLabel(text)
        label.setObjectName("subhead")
        self._layouts[-1].addWidget(label)
        self._subheads.append(label)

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
        top.addWidget(name, 1)
        if isinstance(control, QHBoxLayout):
            holder = QWidget()
            control.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(control)
            control = holder
        control.setFixedWidth(self.CONTROL_W)
        top.addWidget(control, 0, Qt.AlignTop)
        column.addLayout(top)
        if hint:
            column.addWidget(self._hint(hint))
        return self._add(box, f"{label} {hint} {words}")

    def _check(self, box: QCheckBox, hint: str = "", indent: bool = False, words: str = "") -> QWidget:
        """A switch and, under it, what it switches. `indent`: it belongs to the switch above it."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(26 if indent else 0, 0, 0, 0)
        column.setSpacing(2)
        column.addWidget(box)
        if hint:
            column.addWidget(self._hint(hint, 26))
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
        self._page(T("Основное", "General"), T("Язык, формат времени и запуск.", "The language, the clock and starting up."))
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
        self.autostart = QCheckBox(T("Запускать вместе с Windows", "Start with Windows"))
        self._bind(lambda v: self.autostart.setChecked(v.start_with_windows))
        self._check(self.autostart, T("DroneDesk будет появляться сам после включения компьютера.", "DroneDesk will appear by itself after the computer starts."),
                    words=T("автозапуск автозагрузка", "autostart startup"))

    def _microphone(self, microphones: list[str]) -> None:
        s, c = self.settings, self.character
        self._page(T("Микрофон и имя", "Microphone and name"),
                   T(f"Как она вас слышит и как её позвать. Сейчас активна {c.name}: скажите «{c.call_name}» и сразу команду.",
                     f"How she hears you and how to call her. {c.display_name} is active now: say “{c.call_name}” and then a command."))
        self.mic = QComboBox()
        self.mic.addItem(T("По умолчанию Windows", "Windows default"), None)
        for name in microphones:
            self.mic.addItem(name, name)
        self._bind(lambda v: self._pick(self.mic, v.stt.input_device))
        self._row(T("Микрофон", "Microphone"), self.mic,
                  T("Если не уверены, оставьте «По умолчанию Windows». Смена микрофона применится после перезапуска DroneDesk.",
                    "If unsure, keep “Windows default”. A change of the microphone applies after DroneDesk restarts."))
        self.sensitivity = _slider(0, 100, s.stt.sensitivity)
        self._bind(lambda v: self.sensitivity.setValue(v.stt.sensitivity))
        self._slider_row(T("Чувствительность", "Sensitivity"), self.sensitivity, str,
                         T("Выше: слышит тихую речь, но чаще реагирует на шум. Ниже: не замечает фон, но говорить нужно громче.",
                           "Higher: hears quiet speech but reacts to noise more often. Lower: ignores the background, but you have to speak up."))

        self._subhead(T("Как её позвать", "How to call her"))
        self.voice_wake = QCheckBox(T(f"Просыпаться по имени «{c.call_name}»", f"Wake on her name “{c.call_name}”"))
        self._bind(lambda v: self.voice_wake.setChecked(v.wake.enabled))
        self._check(self.voice_wake, T("Выключите, если хотите звать её только кликом по аватару или горячей клавишей.",
                                       "Switch off to call her only with a click on the avatar or the hotkey."))
        known = QLabel(", ".join(dict.fromkeys((*c.en_wake_words, *c.en_aliases) if i18n.en() else (*c.wake_words, *c.aliases))))
        known.setWordWrap(True)
        self._row(T("На что она откликается", "What she answers to"), known,
                  T("Имена других дронов её не будят. Сменить дрона: «переключись на Джей» или меню в трее.",
                    "Other drones' names don't wake her. To switch drones: “switch to J” or the tray menu."))
        self.wake_words = QLineEdit()
        self.wake_words.setPlaceholderText(T("слова через запятую", "words, separated by commas"))
        self._bind(lambda v: self.wake_words.setText(", ".join(v.wake.extra.get(c.id, []) if c.id != "nori" else v.wake.strong)))
        self._row(T("Свои варианты имени", "Your own forms of the name"), self.wake_words,
                  T("Если она не откликается: впишите через запятую, как ещё можно её звать. Действует только для этого дрона.",
                    "If she doesn't respond: type, separated by commas, what else she may be called. Only for this drone."))
        learned = s.wake.learned.get(c.id, []) if isinstance(s.wake.learned, dict) else []
        found = QLabel(", ".join(learned) if learned else T("пока ничего", "nothing yet"))
        found.setWordWrap(True)
        self._row(T("Подобрано по вашему голосу", "Tuned to your voice"), found,
                  T("Как её имя записывается на вашем голосе. Подобрать: значок в трее → Дополнительно → «Подобрать имя по голосу…».",
                    "How her name is written in your voice. To tune it: the tray icon → More → “Tune her name to my voice…”."))
        self.hotkey = QLineEdit()
        self.hotkey.setPlaceholderText("ctrl+alt+n")
        self._bind(lambda v: self.hotkey.setText(v.wake.hotkey))
        self._row(T("Горячая клавиша", "Hotkey"), self.hotkey,
                  T("Нажмите это сочетание, и она слушает без имени. Пишется через плюс: ctrl+alt+n. Применится после перезапуска DroneDesk.",
                    "Press this combination and she listens without her name. Written with pluses: ctrl+alt+n. Applies after DroneDesk restarts."))

    def _voice(self, voice_status: str) -> None:
        s = self.settings
        self._page(T("Голос", "Voice"), T("Как она звучит.", "How she sounds."))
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
        self._page(T("Характер", "Manner"), T("Сколько она говорит сама, без вашей просьбы.", "How much she says on her own, unasked."))
        self.idle_remarks = QCheckBox(T("Реплики от себя, когда долго тихо", "Her own remarks when it's quiet for long"))
        self._bind(lambda v: self.idle_remarks.setChecked(v.ui.idle_remarks))
        self._check(self.idle_remarks, T("Раз в 15–30 минут одна фраза в облачке над аватаром.", "One line in the bubble over the avatar every 15–30 minutes."))
        self.idle_voice = QCheckBox(T("Произносить их вслух", "Say them out loud"))
        self._bind(lambda v: self.idle_voice.setChecked(v.ui.idle_voice))
        self._check(self.idle_voice, T("Иначе такие реплики только показываются, без звука.", "Otherwise such remarks are only shown, without sound."), indent=True)
        self.idle_remarks.toggled.connect(self.idle_voice.setEnabled)
        self.idle_voice.setEnabled(self.idle_remarks.isChecked())
        self.easter_eggs = QCheckBox(T("Пасхалки", "Easter eggs"))
        self._bind(lambda v: self.easter_eggs.setChecked(v.ui.easter_eggs))
        self._check(self.easter_eggs, T("Секретные фразы и реакция на частые клики по аватару.", "Secret phrases and reactions to many clicks on the avatar."),
                    words=T("сюрпризы секреты", "surprises secrets"))
        self.egg_minimal = QCheckBox(T("Только в ответ на прямую фразу", "Only in answer to a direct phrase"))
        self._bind(lambda v: self.egg_minimal.setChecked(getattr(v.ui, "egg_mode", "full") == "minimal"))
        self._check(self.egg_minimal, T("Минимум вмешательств: сама она ничего неожиданного не делает.", "Minimal: she does nothing unexpected by herself."), indent=True)
        self.easter_eggs.toggled.connect(self.egg_minimal.setEnabled)
        self.egg_minimal.setEnabled(self.easter_eggs.isChecked())
        self.night_quiet = QCheckBox(T("Ночью говорить меньше", "Say less at night"))
        self._bind(lambda v: self.night_quiet.setChecked(getattr(v.ui, "night_quiet", True)))
        self._check(self.night_quiet, T("С 23:00 до 5:00: никаких реплик от себя, ответы короче.", "From 11 PM to 5 AM: no remarks of her own, shorter answers."))
        self.usage_stats = QCheckBox(T("Считать, что я открываю", "Count what I open"))
        self._bind(lambda v: self.usage_stats.setChecked(getattr(v.ui, "usage_stats", False)))
        self._check(self.usage_stats, T("Раз в неделю она расскажет, чем вы пользовались чаще. Хранятся только названия, и только на этом компьютере.",
                                        "Once a week she tells what you used most. Only names are kept, and only on this computer."),
                    words=T("статистика", "statistics stats"))

    def _ai(self) -> None:
        s = self.settings
        self._page(T("Разговор (ИИ)", "Conversation (AI)"),
                   T("Команды работают и без этого. Локальная модель нужна, чтобы просто поговорить и чтобы она понимала сказанное своими словами. "
                     "Модель работает на этом компьютере через бесплатную программу Ollama, в интернет ничего не уходит.",
                     "Commands work without this. The local model is for plain talk and for understanding things said in your own words. "
                     "It runs on this computer through the free Ollama program; nothing goes to the internet."))
        self.ai_enabled = QCheckBox(T("Использовать локальную модель", "Use the local model"))
        self._bind(lambda v: self.ai_enabled.setChecked(v.ai.enabled))
        self._check(self.ai_enabled, T("Без неё она выполняет только известные ей команды.", "Without it she runs only the commands she knows."))
        self.ai_status = QLabel("—")
        check = QPushButton(T("Проверить", "Check"))
        check.setAutoDefault(False)
        check.clicked.connect(self._check_ai)
        line = QHBoxLayout()
        line.addWidget(self.ai_status, 1)
        line.addWidget(check)
        row = self._row(T("Состояние модели", "Model status"), line)
        self.ai_advice = self._hint("")
        row.layout().addWidget(self.ai_advice)
        self.ai_remember = QCheckBox(T("Помнить разговор между запусками", "Remember the conversation between runs"))
        self._bind(lambda v: self.ai_remember.setChecked(v.ai.remember_chat))
        self._check(self.ai_remember, T("Последние реплики сохраняются на этом компьютере. Пароли и ключи в историю не попадают.",
                                        "The last lines are kept on this computer. Passwords and keys never get into the history."))
        self._subhead(T("Для опытных", "For the experienced"))
        self.ai_model = QLineEdit()
        self._bind(lambda v: self.ai_model.setText(v.ai.model))
        self._row(T("Модель Ollama", "Ollama model"), self.ai_model,
                  T("Название модели, как в Ollama. Не меняйте, если всё работает.", "The model's name as in Ollama. Leave it if everything works."))
        self.ai_enabled.toggled.connect(self.ai_model.setEnabled)
        self.ai_model.setEnabled(self.ai_enabled.isChecked())

    def _look(self) -> None:
        s = self.settings
        self._page(T("Внешний вид", "Look"), T("Аватар на экране и его движения.", "The avatar on the screen and how it moves."))
        self.animation = QComboBox()
        for label, value in ((T("Яркая", "Vivid"), "enhanced"), (T("Обычная", "Normal"), "full"), (T("Сдержанная", "Subtle"), "reduced"), (T("Выключена", "Off"), "off")):
            self.animation.addItem(label, value)
        self._bind(lambda v: self._pick(self.animation, v.ui.animation))
        self._row(T("Анимация", "Animation"), self.animation,
                  T("«Сдержанная» и «Выключена» берегут батарею и убирают заставку при запуске.",
                    "“Subtle” and “Off” save the battery and remove the intro at startup."))
        self.on_top = QCheckBox(T("Аватар поверх всех окон", "Avatar always on top"))
        self._bind(lambda v: self.on_top.setChecked(v.ui.always_on_top))
        self._check(self.on_top, T("Её видно всегда, даже поверх развёрнутых окон.", "She is always visible, even over maximised windows."))
        self.intro_on_start = QCheckBox(T("Короткая заставка при запуске", "Short intro at startup"))
        self._bind(lambda v: self.intro_on_start.setChecked(v.ui.intro_on_start))
        self._check(self.intro_on_start, T("Около трёх секунд; любая клавиша её пропускает.", "About three seconds; any key skips it."))

    def _player(self) -> None:
        m = self.settings.media
        self._page(T("Плеер", "Player"), T("Маленький плеер рядом с аватаром: ваши файлы и то, что играет в других приложениях.",
                                           "The small player next to the avatar: your files and what plays in other apps."))
        self.media_enabled = QCheckBox(T("Показывать плеер рядом с аватаром", "Show the player next to the avatar"))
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
                  T("Где искать ваши файлы. Пусто: папка «Музыка» Windows и папка Media самого DroneDesk. Саундтрек Murder Drones уже в программе. Несколько папок разделяются точкой с запятой.",
                    "Where to look for your files. Empty: the Windows Music folder and DroneDesk's own Media folder. The Murder Drones soundtrack is already in the program. Several folders are separated by semicolons."))
        self.media_source = QComboBox()
        for label, value in ((T("Авто (то, что играет)", "Auto (what plays)"), "auto"), (T("Мои файлы", "My files"), "local"),
                             (T("Яндекс Музыка", "Yandex Music"), "yandex"), ("Spotify", "spotify"), (T("Браузер", "Browser"), "browser")):
            self.media_source.addItem(label, value)
        self._bind(lambda v: self._pick(self.media_source, v.media.source))
        self._row(T("Чем управлять", "What to control"), self.media_source,
                  T("Что показывает плеер и к чему относятся «пауза» и «следующий трек». «Авто» выбирает то, что играет сейчас.",
                    "What the player shows and what “pause” and “next track” act on. “Auto” picks what plays now."))
        self.media_external = QCheckBox(T("Видеть Яндекс Музыку, Spotify и браузеры", "See Yandex Music, Spotify and browsers"))
        self._bind(lambda v: self.media_external.setChecked(v.media.show_external))
        self._check(self.media_external, T("Плеер покажет трек из этих приложений и сможет ставить его на паузу.", "The player shows the track from these apps and can pause it."))

        self._subhead(T("Где и как он стоит", "Where and how it sits"))
        self.media_follow = QCheckBox(T("Следовать за аватаром", "Follow the avatar"))
        self._bind(lambda v: self.media_follow.setChecked(v.media.placement == "follow"))
        self._check(self.media_follow, T("Выключите, чтобы поставить плеер мышью куда угодно.", "Switch off to drag the player anywhere."))
        self.media_on_top = QCheckBox(T("Плеер поверх всех окон", "Player always on top"))
        self._bind(lambda v: self.media_on_top.setChecked(v.media.always_on_top))
        self._check(self.media_on_top)
        self.media_auto_hide = QCheckBox(T("Сворачивать в кнопку, когда мышь далеко", "Collapse to a button when the mouse is away"))
        self._bind(lambda v: self.media_auto_hide.setChecked(v.media.auto_hide))
        self._check(self.media_auto_hide)
        self.media_resume = QCheckBox(T("Помнить трек и место в нём", "Remember the track and the place in it"))
        self._bind(lambda v: self.media_resume.setChecked(v.media.resume))
        self._check(self.media_resume, T("После перезапуска музыка продолжится с того же места.", "After a restart the music goes on from the same place."))

        self._subhead(T("Пока она говорит", "While she speaks"))
        self.media_duck = QCheckBox(T("Приглушать музыку, пока дрон говорит", "Lower the music while the drone speaks"))
        self._bind(lambda v: self.media_duck.setChecked(v.media.duck))
        self._check(self.media_duck, T("Чтобы её ответ было слышно поверх музыки.", "So that her answer is heard over the music."))
        self.media_duck_level = _slider(5, 100, m.duck_level)
        self._bind(lambda v: self.media_duck_level.setValue(v.media.duck_level))
        duck_row = self._slider_row(T("Громкость музыки при речи", "Music volume while she speaks"), self.media_duck_level, lambda v: f"{v} %",
                                    T("Сколько остаётся от громкости музыки, пока она говорит.", "How much of the music's volume stays while she speaks."))
        self.media_duck_external = QCheckBox(T("И музыку в Яндексе и Spotify", "And the music in Yandex and Spotify"))
        self._bind(lambda v: self.media_duck_external.setChecked(v.media.duck_external))
        external_row = self._check(self.media_duck_external, T("Меняется громкость самого приложения в микшере. Общая громкость Windows не трогается.",
                                                               "The app's own mixer volume changes. The Windows volume is never touched."), indent=True)
        for dependent in (duck_row, external_row):
            self.media_duck.toggled.connect(dependent.setEnabled)
            dependent.setEnabled(self.media_duck.isChecked())

        self._subhead(T("Танец и цвет", "Dance and colour"))
        self.media_dance = QCheckBox(T("Аватар двигается под музыку", "The avatar moves to the music"))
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
                                                 "Meetings from your calendar: she warns you ahead. Optional."))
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
                     "Listening for her name means recognising every phrase in the room: that is what loads the processor and the battery most."))
        self.power_saver = QCheckBox(T("Экономить заряд", "Save battery"))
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
        if row >= 0:
            self.pages.setCurrentIndex(row)
            type(self)._last_section = row

    def _filter(self, text: str) -> None:
        """The search: only the rows with these letters stay, and only the sections that still have a row."""
        needle = text.strip().lower().replace("ё", "е")
        hits: dict[int, int] = {}
        for page, row, words in self._rows:
            hit = not needle or needle in words
            row.setVisible(hit)
            hits[page] = hits.get(page, 0) + int(hit)
        for label in self._subheads:
            label.setVisible(not needle)
        first = None
        for i in range(self.sections.count()):
            empty = bool(needle) and not hits.get(i)
            self.sections.item(i).setHidden(empty)
            if first is None and not empty:
                first = i
        self.nothing.setVisible(first is None)
        if first is not None and (self.sections.currentRow() < 0 or self.sections.item(self.sections.currentRow()).isHidden()):
            self.sections.setCurrentRow(first)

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
        model = self.ai_model.text().strip()
        status = self._ai_check(model)
        self.ai_status.setText((AI_STATUS_EN if i18n.en() else AI_STATUS).get(status, "—"))
        self.ai_advice.setText(_ai_advice(status, model))
        self.ai_advice.setVisible(bool(self.ai_advice.text()))

    def apply(self) -> None:
        s = self.settings
        s.stt.input_device = self.mic.currentData()
        s.stt.sensitivity = self.sensitivity.value()
        s.wake.enabled = self.voice_wake.isChecked()
        words = [w.strip().lower() for w in self.wake_words.text().split(",") if w.strip()]
        if self.character.id == "nori":
            if words:
                s.wake.strong = words
        else:
            s.wake.extra = {**s.wake.extra, self.character.id: words}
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
        s.ui.animation = self.animation.currentData()
        s.ui.always_on_top = self.on_top.isChecked()
        s.ui.intro_on_start = self.intro_on_start.isChecked()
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
        m.duck = self.media_duck.isChecked()
        m.duck_level = self.media_duck_level.value()
        m.duck_external = self.media_duck_external.isChecked()
        m.dance = self.media_dance.isChecked()
        m.dance_intensity = self.media_dance_level.value()
        m.nori_accent = self.media_nori_accent.text().strip() or m.nori_accent
        s.save()


class AliasDialog(QDialog):
    def __init__(self, store: AliasStore, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Мои названия", "My names"))
        self.setStyleSheet(style())
        self.resize(520, 360)
        self.store = store
        layout = QVBoxLayout(self)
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
        path, _ = QFileDialog.getSaveFileName(self, T("Сохранить копию", "Save a copy"), "nori-названия.json", "JSON (*.json)")
        if path and self.store.path.exists():
            shutil.copy2(self.store.path, path)
        elif path:
            Path(path).write_text(json.dumps({"aliases": []}, ensure_ascii=False), encoding="utf-8")


class CommandsDialog(QDialog):
    """The user's own commands (commands/custom.py): a phrase and the ordinary commands it stands for, one per line.
    `check(phrase, steps, replaces)` is the engine's verdict: "" or the reason it cannot be saved."""

    def __init__(self, store: CustomStore, check, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Мои команды", "My commands"))
        self.setStyleSheet(style())
        self.resize(560, 480)
        self.store, self.check = store, check
        self._editing = ""  # the phrase of the command in the fields, "" = a new one
        layout = QVBoxLayout(self)
        hint = QLabel(T("Своя фраза запускает несколько обычных команд по порядку. Например: «рабочий режим» → «открой хром», "
                        "«громкость 30». Шаг — только то, что она и так понимает; команды с подтверждением в цепочку не входят.",
                        "A phrase of your own runs a few ordinary commands in order. For example: “work mode” → “open chrome”, "
                        "“volume 30”. A step is only something she already understands; commands that need a confirmation "
                        "cannot be part of a chain."))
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
        layout.addWidget(self.phrase)
        self.steps = QPlainTextEdit()
        self.steps.setPlaceholderText(T(f"Команды, по одной в строке (до {MAX_STEPS})", f"Commands, one per line (up to {MAX_STEPS})"))
        self.steps.setFixedHeight(110)
        layout.addWidget(self.steps)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setProperty("role", "note")
        layout.addWidget(self.note)
        row = QHBoxLayout()
        self.save_button = QPushButton(T("Сохранить", "Save"))
        self.save_button.clicked.connect(self._save)
        new = QPushButton(T("Новая", "New"))
        new.clicked.connect(self._new)
        delete = QPushButton(T("Удалить", "Delete"))
        delete.clicked.connect(self._delete)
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
        self._editing = commands[row].phrase
        self.phrase.setText(commands[row].phrase)
        self.steps.setPlainText("\n".join(commands[row].steps))
        self.note.setText("")

    def _new(self) -> None:
        self._editing = ""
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
