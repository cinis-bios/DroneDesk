"""The readiness report (dronedesk/selfcheck.py) in a window: what is installed, what is missing, what to do.

The report text is the same as `python -m dronedesk --check` prints; T("Копировать отчёт", "Copy the report") puts it on the clipboard with the
user's folder name replaced by "~", so it can be sent to whoever helps.
"""

from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QScrollArea, QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from ..selfcheck import FAIL, LABEL, labels, OK, WARN, Check, report, verdict
from ..i18n import T
from .dialogs import style
from .utility_motion import UtilityDialog, reveal
from .design import DIM

COLOR = {OK: "#8ff5c2", WARN: "#ffcf6e", FAIL: "#ff9aae"}  # words, not marks: not every font has the glyphs


class SelfCheckDialog(UtilityDialog):
    def __init__(self, run: Callable[[], list[Check]], parent=None) -> None:
        super().__init__(parent)
        self.run = run
        self.checks: list[Check] = []
        self.setWindowTitle(T("Проверка готовности", "Readiness check"))
        self.setStyleSheet(style())
        self.setMinimumWidth(560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(12)
        self.rows = QLabel()
        self.rows.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.rows.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.rows.setMargin(10)
        self.rows.setWordWrap(True)
        self.rows.setTextFormat(Qt.RichText)
        self.verdict = QLabel()
        self.verdict.setWordWrap(True)
        self.verdict.setTextFormat(Qt.RichText)
        self.verdict.setStyleSheet("font-size: 13pt; font-weight: bold; padding: 6px 0;")
        layout.addWidget(self.verdict)
        details = QScrollArea()
        details.setWidgetResizable(True)
        details.setWidget(self.rows)
        layout.addWidget(details, 1)
        self.resize(650, 500)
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

    def _display(self):
        parts = []
        for c in sorted(self.checks, key=lambda c: (FAIL, WARN, OK).index(c.status)):
            if self.issues.isChecked() and c.status == OK:
                continue
            fix = f'<br><span style="color:{DIM}">&nbsp;&nbsp;&nbsp;→ {escape(c.fix)}</span>' if c.fix else ""
            parts.append(f'<span style="color:{COLOR[c.status]}"><b>{labels()[c.status]}</b></span> '
                         f'<b>{escape(c.name)}</b>: {escape(c.detail)}{fix}')
        self.rows.setText("".join(f"<p>{part}</p>" for part in parts) or T("Замечаний нет.", "Nothing needs attention."))
        worst = FAIL if any(c.status == FAIL for c in self.checks) else WARN if any(c.status == WARN for c in self.checks) else OK
        self.verdict.setText(f'<span style="color:{COLOR[worst]}">{escape(verdict(self.checks))}</span>')
