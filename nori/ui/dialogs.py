"""Settings and alias manager - plain, Russian, only what a user actually changes."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QScrollArea, QWidget, 
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSlider, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from ..config import Settings
from ..memory import AliasStore

STYLE = """
QDialog { background: #120e1f; color: #ece6ff; }
QLabel, QCheckBox, QGroupBox { color: #ece6ff; font-size: 10pt; }
QGroupBox { border: 1px solid #2e2648; border-radius: 10px; margin-top: 14px; padding: 10px 8px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 4px; color: #bd8dfb; }
QLineEdit, QComboBox { background: #1c1630; color: #ece6ff; border: 1px solid #3a3058; border-radius: 6px; padding: 4px 6px; }
QPushButton { background: #2a2045; color: #ece6ff; border: 1px solid #4a3d70; border-radius: 6px; padding: 5px 12px; }
QPushButton:hover { background: #352a58; }
QTableWidget { background: #1c1630; color: #ece6ff; gridline-color: #2e2648; border: 1px solid #3a3058; }
QHeaderView::section { background: #241c3c; color: #bd8dfb; border: none; padding: 4px; }
QSlider::groove:horizontal { height: 4px; background: #3a3058; border-radius: 2px; }
QSlider::handle:horizontal { background: #bd8dfb; width: 14px; margin: -6px 0; border-radius: 7px; }
"""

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
        self.setWindowTitle("Настройки DroneDesk")
        self.setStyleSheet(STYLE)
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

        # --- microphone
        mic = QGroupBox("Микрофон и пробуждение")
        form = QFormLayout(mic)
        self.mic = QComboBox()
        self.mic.addItem("По умолчанию Windows", None)
        for name in microphones:
            self.mic.addItem(name, name)
        index = self.mic.findData(settings.stt.input_device)
        self.mic.setCurrentIndex(max(0, index))
        form.addRow("Микрофон:", self.mic)
        self.sensitivity = _slider(0, 100, settings.stt.sensitivity)
        form.addRow("Чувствительность:", self.sensitivity)
        from ..characters import current

        self.character = current(settings.ui.character, settings.ui.avatar)
        c = self.character
        self.voice_wake = QCheckBox(f"Просыпаться по имени «{c.call_name}»")
        self.voice_wake.setChecked(settings.wake.enabled)
        form.addRow(self.voice_wake)
        known = QLabel(", ".join(dict.fromkeys((*c.wake_words, *c.aliases))))
        known.setWordWrap(True)
        known.setToolTip("Имена других дронов её не будят. Сменить дрона: «переключись на Джей» или меню трея.")
        form.addRow(f"Имя ({c.name}):", known)
        own = settings.wake.extra.get(c.id, []) if c.id != "nori" else settings.wake.strong
        self.wake_words = QLineEdit(", ".join(own))
        self.wake_words.setToolTip("Как распознаватель пишет имя на вашем голосе, если она не откликается. "
                                   "Слова через запятую; действуют только для этого персонажа.")
        form.addRow("Свои варианты:", self.wake_words)
        learned = settings.wake.learned.get(c.id, []) if isinstance(settings.wake.learned, dict) else []
        found = QLabel(", ".join(learned) if learned else "ничего")
        found.setWordWrap(True)
        found.setToolTip("Как имя записалось на вашем голосе. Подобрать: трей → Дополнительно → «Подобрать имя по голосу…». "
                         "Такие написания зовут её только перед командой.")
        form.addRow("Подобрано по голосу:", found)
        self.hotkey = QLineEdit(settings.wake.hotkey)
        form.addRow("Горячая клавиша:", self.hotkey)
        layout.addWidget(mic)

        # --- battery
        power = QGroupBox("Батарея")
        form = QFormLayout(power)
        self.power_saver = QCheckBox("Экономить заряд: на батарее слушать только по клику")
        self.power_saver.setChecked(settings.power.saver)
        self.power_saver.setToolTip("Слушать имя значит распознавать каждую фразу в комнате, и это больше всего нагружает "
                                    "процессор. Ниже порога (и когда включена экономия Windows) она слушает только после клика "
                                    "или горячей клавиши, а с зарядкой возвращается к имени.")
        form.addRow(self.power_saver)
        self.power_below = QSpinBox()
        self.power_below.setRange(5, 60)
        self.power_below.setSuffix(" %")
        self.power_below.setValue(settings.power.below_percent)
        form.addRow("Считать заряд низким при:", self.power_below)
        layout.addWidget(power)

        # --- voice
        voice = QGroupBox("Голос")
        form = QFormLayout(voice)
        engine = {"xtts": "XTTS-v2 (голос дрона)", "rvc": "RVC (голос дрона)"}.get(settings.voice.backend, Path(settings.voice.model_path).name)
        form.addRow("Движок:", QLabel(engine))
        form.addRow("Состояние:", QLabel(voice_status))
        self.speed = _slider(70, 150, int(settings.voice.speed * 100))
        form.addRow("Скорость речи:", self.speed)
        self.volume = _slider(10, 100, int(settings.voice.volume * 100))
        form.addRow("Громкость голоса:", self.volume)
        layout.addWidget(voice)

        # --- local AI
        ai = QGroupBox("Локальный ИИ (для разговоров)")
        form = QFormLayout(ai)
        self.ai_enabled = QCheckBox("Использовать локальную модель")
        self.ai_enabled.setChecked(settings.ai.enabled)
        form.addRow(self.ai_enabled)
        self.ai_model = QLineEdit(settings.ai.model)
        form.addRow("Модель Ollama:", self.ai_model)
        row = QHBoxLayout()
        self.ai_status = QLabel("—")
        check = QPushButton("Проверить")
        check.clicked.connect(self._check_ai)
        row.addWidget(self.ai_status, 1)
        row.addWidget(check)
        form.addRow("Состояние:", row)
        self.ai_remember = QCheckBox("Помнить последние реплики разговора между запусками")
        self.ai_remember.setChecked(settings.ai.remember_chat)
        form.addRow(self.ai_remember)
        layout.addWidget(ai)

        # --- calendar
        calendar = QGroupBox("Расписание")
        form = QFormLayout(calendar)
        self.remind_minutes = QSpinBox()
        self.remind_minutes.setRange(1, 120)
        self.remind_minutes.setSuffix(" мин")
        self.remind_minutes.setValue(settings.calendar.remind_minutes)
        form.addRow("Напоминать о встрече за:", self.remind_minutes)
        self.ics = QLineEdit(", ".join(settings.calendar.ics))
        self.ics.setPlaceholderText("Адрес календаря в формате iCal или путь к файлу .ics")
        self.ics.setToolTip("Необязательно. В Google Календаре: настройки календаря → «Закрытый адрес в формате iCal». Этот адрес — "
                            "ваш секрет: он хранится только в settings.json. Календарь читается раз в час, ничего не отправляется.")
        form.addRow("Календари:", self.ics)
        layout.addWidget(calendar)

        # --- look
        look = QGroupBox("Внешний вид")
        form = QFormLayout(look)
        self.animation = QComboBox()
        for label, value in (("Яркая", "enhanced"), ("Обычная", "full"), ("Сдержанная", "reduced"), ("Выключена", "off")):
            self.animation.addItem(label, value)
        self.animation.setCurrentIndex(max(0, self.animation.findData(settings.ui.animation)))
        form.addRow("Анимация:", self.animation)
        self.on_top = QCheckBox("Поверх всех окон")
        self.on_top.setChecked(settings.ui.always_on_top)
        form.addRow(self.on_top)
        self.easter_eggs = QCheckBox("Пасхалки (секретные фразы, реакция на частые клики)")
        self.easter_eggs.setChecked(settings.ui.easter_eggs)
        form.addRow(self.easter_eggs)
        self.idle_remarks = QCheckBox("Реплики от себя, когда долго тихо (раз в 15–30 минут, в облачке)")
        self.idle_remarks.setChecked(settings.ui.idle_remarks)
        form.addRow(self.idle_remarks)
        self.idle_voice = QCheckBox("…и произносить их вслух")
        self.idle_voice.setChecked(settings.ui.idle_voice)
        self.idle_voice.setEnabled(settings.ui.idle_remarks)
        self.idle_remarks.toggled.connect(self.idle_voice.setEnabled)
        form.addRow(self.idle_voice)
        self.autostart = QCheckBox("Запускать вместе с Windows")
        self.autostart.setChecked(settings.start_with_windows)
        form.addRow(self.autostart)
        layout.addWidget(look)

        note = QLabel("Микрофон и горячая клавиша применяются после перезапуска DroneDesk.")
        note.setStyleSheet("color: #9a90b8; font-size: 9pt;")
        outer.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Сохранить")
        buttons.button(QDialogButtonBox.Cancel).setText("Отмена")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self._check_ai()
        area = self.screen().availableGeometry() if self.screen() is not None else None
        page.adjustSize()
        wanted = page.sizeHint().height() + 110
        self.resize(max(self.minimumWidth(), page.sizeHint().width() + 40), min(wanted, int(area.height() * 0.9)) if area else wanted)

    def _check_ai(self) -> None:
        self.ai_status.setText(AI_STATUS.get(self._ai_check(self.ai_model.text().strip()), "—"))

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
        s.ui.easter_eggs = self.easter_eggs.isChecked()
        s.ui.idle_remarks = self.idle_remarks.isChecked()
        s.ui.idle_voice = self.idle_voice.isChecked()
        s.start_with_windows = self.autostart.isChecked()
        s.save()


class AliasDialog(QDialog):
    def __init__(self, store: AliasStore, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Мои названия")
        self.setStyleSheet(STYLE)
        self.resize(520, 360)
        self.store = store
        layout = QVBoxLayout(self)
        hint = QLabel("Сказать: «Нори, запомни YouTube Music под названием музыка» — и потом «открой музыку».")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["Название", "Что открывает"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table)
        row = QHBoxLayout()
        delete = QPushButton("Удалить")
        delete.clicked.connect(self._delete)
        export = QPushButton("Сохранить копию…")
        export.clicked.connect(self._export)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        row.addWidget(delete)
        row.addWidget(export)
        row.addStretch(1)
        row.addWidget(close)
        layout.addLayout(row)
        self._fill()

    def _fill(self) -> None:
        aliases = self.store.all()
        self.table.setRowCount(len(aliases))
        for i, alias in enumerate(aliases):
            self.table.setItem(i, 0, QTableWidgetItem(alias.name))
            self.table.setItem(i, 1, QTableWidgetItem(f"{alias.label}  ({alias.value})"))

    def _delete(self) -> None:
        row = self.table.currentRow()
        if row < 0:
            return
        name = self.table.item(row, 0).text()
        if QMessageBox.question(self, "Удалить", f"Забыть название «{name}»?") == QMessageBox.Yes:
            self.store.remove(name)
            self._fill()

    def _export(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Сохранить копию", "nori-названия.json", "JSON (*.json)")
        if path and self.store.path.exists():
            shutil.copy2(self.store.path, path)
        elif path:
            Path(path).write_text(json.dumps({"aliases": []}, ensure_ascii=False), encoding="utf-8")
