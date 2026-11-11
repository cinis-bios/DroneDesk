"""The name calibration window: say "<имя>, <фраза>" three times, see how it was written, keep what is new.

The assistant does the listening (assistant.start_name_calibration); this window only shows it and decides whether
to keep the result. While it is open nothing the user says is run or answered, and nothing is recorded or stored
but the few words that stood in front of the phrase.
"""

from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..config import Settings
from ..i18n import T
from .dialogs import style

TIMEOUT_S = 180  # an open window that nobody speaks to must not keep the microphone for ever
# one colour per kind of attempt (no marks: not every font has the glyphs)
COLOR = {"known": "#8ff5c2", "new": "#bd8dfb", "rejected": "#ff9aae", "silent": "#9a8fbd", "no_name": "#ff9aae", "unclear": "#9a8fbd"}


class NameCalibrationDialog(QDialog):
    changed = Signal()  # the assistant may call from another thread; the window redraws on its own

    def __init__(self, assistant, settings: Settings, parent=None) -> None:
        super().__init__(parent)
        self.assistant, self.settings = assistant, settings
        self.setWindowTitle(T("Подобрать имя по голосу", "Tune her name to my voice"))
        self.setStyleSheet(style())
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.prompt = QLabel()
        self.prompt.setStyleSheet("font-size: 17pt; color: #f2eaff; padding: 8px 0;")
        self.progress = QLabel()
        self.live = QLabel()
        self.live.setStyleSheet("color: #9fe8ff;")
        self.rows = QLabel()
        self.rows.setTextFormat(Qt.RichText)
        self.rows.setWordWrap(True)
        self.result = QLabel()
        self.result.setWordWrap(True)
        self.hint = QLabel(T("Говорите как обычно и после каждой попытки ждите отметки. Записи звука не сохраняются: ", "Speak as usual and wait for the mark after each try. No sound is saved: ") +
                           T("остаются только слова перед фразой.", "only the words in front of the phrase are kept."))
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet("color: #9a8fbd; font-size: 9pt;")
        for widget in (self.head, self.prompt, self.progress, self.live, self.rows, self.result, self.hint):
            layout.addWidget(widget)
        buttons = QHBoxLayout()
        self.forget = QPushButton(T("Сбросить подобранное", "Reset what was tuned"))
        self.again = QPushButton(T("Ещё раз", "Again"))
        self.save = QPushButton(T("Сохранить", "Save"))
        self.cancel = QPushButton(T("Отмена", "Cancel"))
        for b in (self.forget, self.again, self.save, self.cancel):
            buttons.addWidget(b)
        layout.addLayout(buttons)
        self.cancel.clicked.connect(self.reject)
        self.save.clicked.connect(self._save)
        self.again.clicked.connect(self._start)
        self.forget.clicked.connect(self._forget)
        self.changed.connect(self._render)
        self.cal = None
        self._timeout = QTimer(self, singleShot=True, interval=TIMEOUT_S * 1000, timeout=self.reject)
        self._start()

    # ------------------------------------------------------------- flow

    def _start(self) -> None:
        self.cal = self.assistant.start_name_calibration()
        self.cal.on_change = self.changed.emit
        self._timeout.start()
        self._render()

    def _render(self) -> None:
        cal = self.cal
        self.head.setText(T(f"Калибровка имени: {cal.character_name}. Скажите вслух, каждый раз новая фраза:",
                           f"Name tuning: {cal.character_name}. Say out loud, a new phrase each time:"))
        self.prompt.setText(T(f"«{cal.prompt}»", f"“{cal.prompt}”") if cal.prompt else "")
        self.prompt.setVisible(bool(cal.prompt))
        done = cal.done
        self.progress.setText(cal.progress)
        self.live.setText(T(f"Слышу: {cal.live}", f"Hearing: {cal.live}") if cal.live and not done else "")
        self.live.setVisible(bool(cal.live) and not done)
        self.rows.setText("<br>".join(f'<span style="color:{COLOR.get(a.status, "#ece6ff")}">{escape(cal.describe(a))}</span>'
                                      for a in cal.attempts))
        self.result.setText(cal.summary() if done else "")
        learn = cal.learnable()
        self.save.setEnabled(done and bool(learn))
        self.again.setEnabled(bool(cal.attempts))
        known = self.settings.wake.learned.get(self.assistant.character.id, []) if isinstance(self.settings.wake.learned, dict) else []
        self.forget.setEnabled(bool(known))
        self.forget.setToolTip(T("Уже подобрано: ", "Already tuned: ") + ", ".join(f"«{k}»" for k in known) if known else T("Пока ничего не подобрано", "Nothing tuned yet"))
        self.layout().activate()
        self.adjustSize()  # the window follows its text: the rows and the summary grow as the attempts come

    def _save(self) -> None:
        added = self.assistant.apply_name_calibration(self.cal)
        self.settings.save()
        self.assistant.ui.bubble(T("Запомнила: ", "Remembered: ") + ", ".join(f"«{a}»" for a in added) + "." if added else T("Это написание я уже знала.", "I already knew that spelling."), "success")
        self.accept()

    def _forget(self) -> None:
        self.assistant.forget_name_calibration()
        self.settings.save()
        self._render()

    # ------------------------------------------------------------ closing

    def done(self, result: int) -> None:  # accept, reject, or the window's close button: the microphone goes back
        self._timeout.stop()
        if self.cal is not None:
            self.cal.on_change = None
        self.assistant.end_name_calibration()
        super().done(result)
