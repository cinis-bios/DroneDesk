"""Settings and alias manager - plain, in her language (Russian or English), only what a user actually changes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QScrollArea, QWidget, 
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTableWidget,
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


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, microphones: list[str], voice_status: str, ai_check, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Настройки DroneDesk", "DroneDesk settings"))
        self.setStyleSheet(style())
        self.setMinimumWidth(460)
        self.settings = settings
        self._ai_check = ai_check
        outer = QVBoxLayout(self)
        # Many groups: on a small screen the buttons must stay reachable, so the groups scroll and the buttons do not.
        page = QWidget()
        layout = QVBoxLayout(page)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        outer.addWidget(scroll)

        # --- language
        language = QGroupBox(T("Язык", "Language"))
        form = QFormLayout(language)
        self.language = QComboBox()
        self.language.addItem("Русский", "ru")
        self.language.addItem("English", "en")
        self.language.setCurrentIndex(max(0, self.language.findData(getattr(settings.ui, "language", "ru"))))
        self.language.setToolTip(T("Команды, её реплики, голос и меню. Применяется сразу, голос перезагружается за пару секунд.",
                                   "Commands, her lines, the voice and the menus. Applies at once; the voice reloads in a few seconds."))
        form.addRow(T("Язык:", "Language:"), self.language)
        self.clock_format = QComboBox()
        self.clock_format.addItem(T("Как принято для языка (RU: 24 ч, EN: 12 ч)", "As usual for the language (RU: 24 h, EN: 12 h)"), "auto")
        self.clock_format.addItem(T("24 часа (19:30)", "24-hour (19:30)"), "24h")
        self.clock_format.addItem(T("12 часов (7:30 PM / 7:30 вечера)", "12-hour (7:30 PM)"), "12h")
        self.clock_format.setCurrentIndex(max(0, self.clock_format.findData(getattr(settings.ui, "clock_format", "auto"))))
        form.addRow(T("Время:", "Clock:"), self.clock_format)
        layout.addWidget(language)

        # --- microphone
        mic = QGroupBox(T("Микрофон и пробуждение", "Microphone and wake-up"))
        form = QFormLayout(mic)
        self.mic = QComboBox()
        self.mic.addItem(T("По умолчанию Windows", "Windows default"), None)
        for name in microphones:
            self.mic.addItem(name, name)
        index = self.mic.findData(settings.stt.input_device)
        self.mic.setCurrentIndex(max(0, index))
        form.addRow(T("Микрофон:", "Microphone:"), self.mic)
        self.sensitivity = _slider(0, 100, settings.stt.sensitivity)
        form.addRow(T("Чувствительность:", "Sensitivity:"), self.sensitivity)
        from ..characters import current

        self.character = current(settings.ui.character, settings.ui.avatar)
        c = self.character
        self.voice_wake = QCheckBox(T(f"Просыпаться по имени «{c.call_name}»", f"Wake on her name “{c.call_name}”"))
        self.voice_wake.setChecked(settings.wake.enabled)
        form.addRow(self.voice_wake)
        known = QLabel(", ".join(dict.fromkeys((*c.en_wake_words, *c.en_aliases) if i18n.en() else (*c.wake_words, *c.aliases))))
        known.setWordWrap(True)
        known.setToolTip(T("Имена других дронов её не будят. Сменить дрона: «переключись на Джей» или меню трея.", "Other drones' names don't wake her. To switch drones: “switch to J” or the tray menu."))
        form.addRow(T(f"Имя ({c.name}):", f"Name ({c.display_name}):"), known)
        own = settings.wake.extra.get(c.id, []) if c.id != "nori" else settings.wake.strong
        self.wake_words = QLineEdit(", ".join(own))
        self.wake_words.setToolTip(T("Как распознаватель пишет имя на вашем голосе, если она не откликается. ", "How the recogniser writes her name in your voice, if she doesn't respond. ") +
                                   T("Слова через запятую; действуют только для этого персонажа.", "Words separated by commas; only for this character."))
        form.addRow(T("Свои варианты:", "Your own forms:"), self.wake_words)
        learned = settings.wake.learned.get(c.id, []) if isinstance(settings.wake.learned, dict) else []
        found = QLabel(", ".join(learned) if learned else T("ничего", "nothing"))
        found.setWordWrap(True)
        found.setToolTip(T("Как имя записалось на вашем голосе. Подобрать: трей → Дополнительно → «Подобрать имя по голосу…». ", "How her name was written in your voice. To tune it: tray → More → “Tune her name to my voice…”. ") +
                         T("Такие написания зовут её только перед командой.", "Such spellings call her only in front of a command."))
        form.addRow(T("Подобрано по голосу:", "Tuned to your voice:"), found)
        self.hotkey = QLineEdit(settings.wake.hotkey)
        form.addRow(T("Горячая клавиша:", "Hotkey:"), self.hotkey)
        layout.addWidget(mic)

        # --- battery
        power = QGroupBox(T("Батарея", "Battery"))
        form = QFormLayout(power)
        self.power_saver = QCheckBox(T("Экономить заряд: на батарее слушать только по клику", "Save battery: on battery, listen only on a click"))
        self.power_saver.setChecked(settings.power.saver)
        self.power_saver.setToolTip(T("Слушать имя значит распознавать каждую фразу в комнате, и это больше всего нагружает ", "Listening for her name means recognising every phrase in the room, which loads the ") +
                                    T("процессор. Ниже порога (и когда включена экономия Windows) она слушает только после клика ", "processor most. Below the threshold (and in Windows battery saver) she listens only after a click ") +
                                    T("или горячей клавиши, а с зарядкой возвращается к имени.", "or the hotkey, and goes back to her name when charging."))
        form.addRow(self.power_saver)
        self.power_below = QSpinBox()
        self.power_below.setRange(5, 60)
        self.power_below.setSuffix(" %")
        self.power_below.setValue(settings.power.below_percent)
        form.addRow(T("Считать заряд низким при:", "Battery counts as low at:"), self.power_below)
        layout.addWidget(power)

        # --- voice
        voice = QGroupBox(T("Голос", "Voice"))
        form = QFormLayout(voice)
        engine = {"xtts": T("XTTS-v2 (голос дрона)", "XTTS-v2 (Russian only; RVC speaks in English)"), "rvc": T("RVC (голос дрона)", "RVC (drone voice)")}.get(settings.voice.backend, Path(settings.voice.model_path).name)
        form.addRow(T("Движок:", "Engine:"), QLabel(engine))
        form.addRow(T("Состояние:", "Status:"), QLabel(voice_status))
        self.speed = _slider(70, 150, int(settings.voice.speed * 100))
        form.addRow(T("Скорость речи:", "Speech speed:"), self.speed)
        self.volume = _slider(10, 100, int(settings.voice.volume * 100))
        form.addRow(T("Громкость голоса:", "Voice volume:"), self.volume)
        layout.addWidget(voice)

        # --- local AI
        ai = QGroupBox(T("Локальный ИИ (для разговоров)", "Local AI (for conversation)"))
        form = QFormLayout(ai)
        self.ai_enabled = QCheckBox(T("Использовать локальную модель", "Use the local model"))
        self.ai_enabled.setChecked(settings.ai.enabled)
        form.addRow(self.ai_enabled)
        self.ai_model = QLineEdit(settings.ai.model)
        form.addRow(T("Модель Ollama:", "Ollama model:"), self.ai_model)
        row = QHBoxLayout()
        self.ai_status = QLabel("—")
        check = QPushButton(T("Проверить", "Check"))
        check.clicked.connect(self._check_ai)
        row.addWidget(self.ai_status, 1)
        row.addWidget(check)
        form.addRow(T("Состояние:", "Status:"), row)
        self.ai_remember = QCheckBox(T("Помнить последние реплики разговора между запусками", "Remember the last lines of the conversation between runs"))
        self.ai_remember.setChecked(settings.ai.remember_chat)
        form.addRow(self.ai_remember)
        layout.addWidget(ai)

        # --- calendar
        calendar = QGroupBox(T("Расписание", "Schedule"))
        form = QFormLayout(calendar)
        self.remind_minutes = QSpinBox()
        self.remind_minutes.setRange(1, 120)
        self.remind_minutes.setSuffix(T(" мин", " min"))
        self.remind_minutes.setValue(settings.calendar.remind_minutes)
        form.addRow(T("Напоминать о встрече за:", "Remind about a meeting:"), self.remind_minutes)
        self.ics = QLineEdit(", ".join(settings.calendar.ics))
        self.ics.setPlaceholderText(T("Адрес календаря в формате iCal или путь к файлу .ics", "A calendar address in iCal format or a path to an .ics file"))
        self.ics.setToolTip(T("Необязательно. В Google Календаре: настройки календаря → «Закрытый адрес в формате iCal». Этот адрес — ", "Optional. In Google Calendar: calendar settings → “Secret address in iCal format”. This address is ") +
                            T("ваш секрет: он хранится только в settings.json. Календарь читается раз в час, ничего не отправляется.", "your secret: it is kept only in settings.json. The calendar is read once an hour; nothing is sent."))
        form.addRow(T("Календари:", "Calendars:"), self.ics)
        layout.addWidget(calendar)

        # --- look
        look = QGroupBox(T("Внешний вид", "Look"))
        form = QFormLayout(look)
        self.animation = QComboBox()
        for label, value in ((T("Яркая", "Vivid"), "enhanced"), (T("Обычная", "Normal"), "full"), (T("Сдержанная", "Subtle"), "reduced"), (T("Выключена", "Off"), "off")):
            self.animation.addItem(label, value)
        self.animation.setCurrentIndex(max(0, self.animation.findData(settings.ui.animation)))
        form.addRow(T("Анимация:", "Animation:"), self.animation)
        self.on_top = QCheckBox(T("Поверх всех окон", "Always on top"))
        self.on_top.setChecked(settings.ui.always_on_top)
        form.addRow(self.on_top)
        self.intro_on_start = QCheckBox(T("Короткая заставка при запуске", "Short intro at startup"))
        self.intro_on_start.setChecked(settings.ui.intro_on_start)
        form.addRow(self.intro_on_start)
        self.easter_eggs = QCheckBox(T("Пасхалки (секретные фразы, реакция на частые клики)", "Easter eggs (secret phrases, reactions to many clicks)"))
        self.easter_eggs.setChecked(settings.ui.easter_eggs)
        form.addRow(self.easter_eggs)
        self.idle_remarks = QCheckBox(T("Реплики от себя, когда долго тихо (раз в 15–30 минут, в облачке)", "Her own remarks when it's quiet for long (every 15–30 minutes, in the bubble)"))
        self.idle_remarks.setChecked(settings.ui.idle_remarks)
        form.addRow(self.idle_remarks)
        self.idle_voice = QCheckBox(T("…и произносить их вслух", "…and say them out loud"))
        self.idle_voice.setChecked(settings.ui.idle_voice)
        self.idle_voice.setEnabled(settings.ui.idle_remarks)
        self.idle_remarks.toggled.connect(self.idle_voice.setEnabled)
        form.addRow(self.idle_voice)
        self.egg_minimal = QCheckBox(T("Минимум вмешательств: пасхалки только в ответ на прямую фразу", "Minimal: easter eggs only in answer to a direct phrase"))
        self.egg_minimal.setChecked(getattr(settings.ui, "egg_mode", "full") == "minimal")
        self.egg_minimal.setEnabled(settings.ui.easter_eggs)
        self.easter_eggs.toggled.connect(self.egg_minimal.setEnabled)
        form.addRow(self.egg_minimal)
        self.night_quiet = QCheckBox(T("Ночью (23:00–5:00) говорить меньше и короче", "At night (11 PM–5 AM) say less and keep it short"))
        self.night_quiet.setChecked(getattr(settings.ui, "night_quiet", True))
        form.addRow(self.night_quiet)
        self.usage_stats = QCheckBox(T("Считать, что я открываю (только названия, на этом компьютере), и раз в неделю рассказывать", "Count what I open (names only, on this computer) and tell me once a week"))
        self.usage_stats.setChecked(getattr(settings.ui, "usage_stats", False))
        form.addRow(self.usage_stats)
        self.autostart = QCheckBox(T("Запускать вместе с Windows", "Start with Windows"))
        self.autostart.setChecked(settings.start_with_windows)
        form.addRow(self.autostart)
        layout.addWidget(look)

        # --- media player (nori/ui/player.py)
        m = settings.media
        media = QGroupBox(T("Медиаплеер", "Media player"))
        form = QFormLayout(media)
        self.media_enabled = QCheckBox(T("Плеер рядом с аватаркой", "Player next to the avatar"))
        self.media_enabled.setChecked(m.enabled)
        form.addRow(self.media_enabled)
        self.media_folders = QLineEdit("; ".join(m.folders))
        self.media_folders.setPlaceholderText(T("Пусто = Музыка, Видео и папка Media DroneDesk", "Empty = Music, Videos and DroneDesk's Media folder"))
        form.addRow(T("Папки:", "Folders:"), self.media_folders)
        self.media_source = QComboBox()
        for label, value in ((T("Авто (что играет)", "Auto (what plays)"), "auto"), (T("Мои файлы", "My files"), "local"),
                             (T("Яндекс Музыка", "Yandex Music"), "yandex"), ("Spotify", "spotify"), (T("Браузер", "Browser"), "browser")):
            self.media_source.addItem(label, value)
        self.media_source.setCurrentIndex(max(0, self.media_source.findData(m.source)))
        form.addRow(T("Источник:", "Source:"), self.media_source)
        self.media_external = QCheckBox(T("Показывать Яндекс Музыку, Spotify и браузеры (медиасеансы Windows)", "Show Yandex Music, Spotify and browsers (Windows media sessions)"))
        self.media_external.setChecked(m.show_external)
        form.addRow(self.media_external)
        self.media_on_top = QCheckBox(T("Плеер поверх всех окон", "Player always on top"))
        self.media_on_top.setChecked(m.always_on_top)
        form.addRow(self.media_on_top)
        self.media_follow = QCheckBox(T("Следовать за аватаркой", "Follow the avatar"))
        self.media_follow.setChecked(m.placement == "follow")
        form.addRow(self.media_follow)
        self.media_auto_hide = QCheckBox(T("Сворачивать в кнопку, когда мышь далеко", "Collapse to a button when the mouse is away"))
        self.media_auto_hide.setChecked(m.auto_hide)
        form.addRow(self.media_auto_hide)
        self.media_resume = QCheckBox(T("Помнить трек и позицию", "Remember the track and position"))
        self.media_resume.setChecked(m.resume)
        form.addRow(self.media_resume)
        self.media_duck = QCheckBox(T("Приглушать плеер, пока дрон говорит", "Lower the player while the drone speaks"))
        self.media_duck.setChecked(m.duck)
        form.addRow(self.media_duck)
        self.media_duck_level = _slider(5, 100, m.duck_level)
        form.addRow(T("Громкость при речи, %:", "Volume while she speaks, %:"), self.media_duck_level)
        self.media_duck_external = QCheckBox(T("…и громкость самого приложения (Яндекс, Spotify) в микшере. Общая громкость Windows не меняется", "…and the app's own mixer volume (Yandex, Spotify). The Windows volume never changes"))
        self.media_duck_external.setChecked(m.duck_external)
        form.addRow(self.media_duck_external)
        self.media_dance = QCheckBox(T("Аватарка двигается под музыку", "The avatar moves to the music"))
        self.media_dance.setChecked(m.dance)
        form.addRow(self.media_dance)
        self.media_dance_level = _slider(0, 100, m.dance_intensity)
        form.addRow(T("Сила движений:", "Movement strength:"), self.media_dance_level)
        self.media_nori_accent = QLineEdit(m.nori_accent)
        form.addRow(T("Цвет плеера у Нори (#RRGGBB):", "Nori's player colour (#RRGGBB):"), self.media_nori_accent)
        layout.addWidget(media)

        note = QLabel(T("Микрофон и горячая клавиша применяются после перезапуска DroneDesk.", "The microphone and the hotkey apply after DroneDesk restarts."))
        note.setProperty("role", "note")
        outer.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(T("Сохранить", "Save"))
        buttons.button(QDialogButtonBox.Cancel).setText(T("Отмена", "Cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self._check_ai()
        area = self.screen().availableGeometry() if self.screen() is not None else None
        page.adjustSize()
        wanted = page.sizeHint().height() + 110
        self.resize(max(self.minimumWidth(), page.sizeHint().width() + 40), min(wanted, int(area.height() * 0.9)) if area else wanted)

    def _check_ai(self) -> None:
        self.ai_status.setText((AI_STATUS_EN if i18n.en() else AI_STATUS).get(self._ai_check(self.ai_model.text().strip()), "—"))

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
