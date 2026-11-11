"""The readiness report (nori/selfcheck.py) in a window: what is installed, what is missing, what to do.

The report text is the same as `python -m nori --check` prints; T("Копировать отчёт", "Copy the report") puts it on the clipboard with the
user's folder name replaced by "~", so it can be sent to whoever helps.
"""

from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..selfcheck import FAIL, LABEL, labels, OK, WARN, Check, report, verdict
from ..i18n import T
from .dialogs import style

COLOR = {OK: "#8ff5c2", WARN: "#ffcf6e", FAIL: "#ff9aae"}  # words, not marks: not every font has the glyphs


class SelfCheckDialog(QDialog):
    def __init__(self, run: Callable[[], list[Check]], parent=None) -> None:
        super().__init__(parent)
        self.run = run
        self.checks: list[Check] = []
        self.setWindowTitle(T("Проверка готовности", "Readiness check"))
        self.setStyleSheet(style())
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        self.rows = QLabel()
        self.rows.setWordWrap(True)
        self.rows.setTextFormat(Qt.RichText)
        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setStyleSheet("font-size: 12pt; padding-top: 8px;")
        layout.addWidget(self.rows)
        layout.addWidget(self.verdict)
        buttons = QHBoxLayout()
        self.again = QPushButton(T("Проверить снова", "Check again"))
        self.copy = QPushButton(T("Копировать отчёт", "Copy the report"))
        self.close_button = QPushButton(T("Закрыть", "Close"))
        for b in (self.again, self.copy, self.close_button):
            buttons.addWidget(b)
        layout.addLayout(buttons)
        self.again.clicked.connect(self.refresh)
        self.copy.clicked.connect(lambda: QApplication.clipboard().setText(report(self.checks)))
        self.close_button.clicked.connect(self.accept)
        self.refresh()

    def refresh(self) -> None:
        self.checks = self.run()
        parts = []
        for c in self.checks:
            fix = f'<br><span style="color:#9a8fbd">&nbsp;&nbsp;&nbsp;→ {escape(c.fix)}</span>' if c.fix else ""
            parts.append(f'<span style="color:{COLOR[c.status]}"><b>{labels()[c.status]}</b></span> '
                         f'<b>{escape(c.name)}</b>: {escape(c.detail)}{fix}')
        self.rows.setText("<br>".join(parts))
        worst = FAIL if any(c.status == FAIL for c in self.checks) else WARN if any(c.status == WARN for c in self.checks) else OK
        self.verdict.setText(f'<span style="color:{COLOR[worst]}">{escape(verdict(self.checks))}</span>')
        self.layout().activate()
        self.adjustSize()
