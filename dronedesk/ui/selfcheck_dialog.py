"""The readiness report (dronedesk/selfcheck.py) in a window: what is installed, what is missing, what to do.

The report text is the same as `python -m dronedesk --check` prints; T("Копировать отчёт", "Copy the report") puts it on the clipboard with the
user's folder name replaced by "~", so it can be sent to whoever helps. A problem with a one-click fix (IDEAS_PLAN item 19:
no microphone, Ollama not running, a model missing, her voice or hearing stopped) has its button on its own line.
"""

from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QCheckBox, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout,
                               QWidget)

from ..i18n import T
from ..selfcheck import FAIL, OK, WARN, Check, fix_label, labels, report, run_fix, verdict
from .design import DANGER, DIM, OK as GOOD, WARN as CAUTION
from .dialogs import style
from .utility_motion import UtilityDialog, reveal

COLOR = {OK: GOOD, WARN: CAUTION, FAIL: DANGER}  # words, not marks: not every font has the glyphs
AGAIN_MS = 1500  # after a fix: the checks run again by themselves


class _Rows(QWidget):
    """The rows of the report; text() is everything they say (tests, and what a screen reader reads)."""

    def text(self) -> str:
        return "\n".join(label.text() for label in self.findChildren(QLabel) if not label.isHidden())


class SelfCheckDialog(UtilityDialog):
    def __init__(self, run: Callable[[], list[Check]], parent=None, fix: Callable[[str], str] | None = None,
                 settings=None) -> None:
        """`fix(action)`: the running app's fixes (app.py: fix), which also covers the ones selfcheck.run_fix does
        alone; without it only those (with `settings`) have buttons."""
        super().__init__(parent)
        self.run = run
        self.fix = fix
        self.settings = settings
        self.checks: list[Check] = []
        self.buttons: dict[str, QPushButton] = {}
        self.setWindowTitle(T("Проверка готовности", "Readiness check"))
        self.setStyleSheet(style())
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        self.rows = _Rows()
        self._column = QVBoxLayout(self.rows)
        self._column.setContentsMargins(10, 10, 10, 10)
        self._column.setSpacing(10)
        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.RichText)
        self.verdict.setStyleSheet("font-size: 13pt; font-weight: bold; padding: 6px 0;")
        layout.addWidget(self.verdict)
        details = QScrollArea()
        details.setWidgetResizable(True)
        details.setWidget(self.rows)
        layout.addWidget(details, 1)
        self.result = QLabel()  # what the last fix did
        self.result.setProperty("role", "note")
        self.result.setWordWrap(True)
        self.result.hide()
        layout.addWidget(self.result)
        self.resize(650, 520)
        self.issues = QCheckBox(T("Только требующие внимания", "Only items needing attention"))
        self.issues.toggled.connect(self._display)
        layout.insertWidget(1, self.issues)
        buttons = QHBoxLayout()
        self.again = QPushButton(T("Проверить снова", "Check again"))
        self.copy = QPushButton(T("Копировать отчёт", "Copy the report"))
        self.close_button = QPushButton(T("Закрыть", "Close"))
        for b in (self.again, self.copy):
            buttons.addWidget(b)
        buttons.addStretch()
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)
        self.again.clicked.connect(self.refresh)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(report(self.checks)))
        self.close_button.clicked.connect(self.accept)
        self.refresh()

    def refresh(self) -> None:
        self.checks = self.run()
        self._display()
        reveal(self.verdict)

    def text(self) -> str:
        return self.rows.text()

    def _can_fix(self, check: Check) -> bool:
        if not check.action or check.status == OK:
            return False
        if self.fix is not None:
            return True
        return self.settings is not None and check.action in ("mic_privacy", "ollama_start", "ollama_pull", "ollama_download")

    def _display(self, *_args) -> None:
        while self._column.count():
            item = self._column.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()  # at once: deleteLater waits for the event loop, and the old row would show meanwhile
                item.widget().deleteLater()
        self.buttons = {}
        shown = 0
        for c in sorted(self.checks, key=lambda c: (FAIL, WARN, OK).index(c.status)):
            if self.issues.isChecked() and c.status == OK:
                continue
            shown += 1
            fix = f'<br><span style="color:{DIM}">&nbsp;&nbsp;&nbsp;→ {escape(c.fix)}</span>' if c.fix else ""
            words = QLabel(f'<span style="color:{COLOR[c.status]}"><b>{labels()[c.status]}</b></span> '
                           f'<b>{escape(c.name)}</b>: {escape(c.detail)}{fix}')
            words.setTextFormat(Qt.RichText)
            words.setWordWrap(True)
            words.setTextInteractionFlags(Qt.TextSelectableByMouse)
            if self._can_fix(c):
                line = QWidget()
                row = QHBoxLayout(line)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(12)
                row.addWidget(words, 1)
                button = QPushButton(fix_label(c.action))
                button.setAutoDefault(False)
                button.setProperty("primary", c.status == FAIL)
                button.setAccessibleName(f"{button.text()}: {c.name}")
                button.clicked.connect(lambda _=False, action=c.action: self.do(action))
                row.addWidget(button, 0, Qt.AlignTop)
                self.buttons[c.action] = button
                self._column.addWidget(line)
            else:
                self._column.addWidget(words)
        if not shown:
            self._column.addWidget(QLabel(T("Замечаний нет.", "Nothing needs attention.")))
        self._column.addStretch(1)
        worst = FAIL if any(c.status == FAIL for c in self.checks) else WARN if any(c.status == WARN for c in self.checks) else OK
        self.verdict.setText(f'<span style="color:{COLOR[worst]}">{escape(verdict(self.checks))}</span>')

    def do(self, action: str) -> str:
        """One click: the fix runs, says what it did, and the checks run again a moment later."""
        try:
            said = self.fix(action) if self.fix is not None else run_fix(action, self.settings)
        except Exception as error:  # noqa: BLE001 - a fix that fails says so; the window stays
            said = T(f"Не получилось: {error}", f"That did not work: {error}")
        if said:
            self.result.setText(said)
            self.result.show()
            reveal(self.result)
        QTimer.singleShot(AGAIN_MS, self, self.refresh)
        return said
