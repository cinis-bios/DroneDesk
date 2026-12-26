"""The phone row of the Permissions page (docs/V3_PLAN.md F7, dronedesk/phone.py): pair a Telegram bot of the user's own,
switch it on or off, unpair. One line while nothing is happening; the token field and the pairing question only while
pairing. Everything slow (Telegram) happens on the phone's own thread: this only reads its status a few times a second,
and only while the page is on screen.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ..i18n import T
from . import design
from .live import label
from .widgets import Switch


class PhoneCard(QFrame):
    def __init__(self, phone, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.phone = phone
        self.setObjectName("phoneCard")
        self.setStyleSheet(design.tint_sheet(f"QFrame#phoneCard {{ background: {design.SURFACE}; "
                                             f"border: 1px solid {design.EDGE_SOFT}; border-radius: 8px; }}"))
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 10, 12, 10)
        column.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(2)
        words.addWidget(label(T("Ответ с телефона", "Answer from your phone"), "subhead"))
        self.status = label("", note=True, wrap=True)
        words.addWidget(self.status)
        top.addLayout(words, 1)
        self.switch = Switch(T("Включено", "On"))
        self.switch.setToolTip(T("Вопрос, на который за компьютером не ответили, уходит в ваш Telegram с кнопками «Да» и «Нет». "
                                 "Необратимое (отправить, удалить, выключить) подтверждается только за компьютером.",
                                 "A question nobody answers at the computer goes to your Telegram with Yes and No buttons. "
                                 "Anything that can't be undone (send, delete, shut down) is confirmed at the computer only."))
        self.switch.toggled.connect(self._switched)
        self.setup = QPushButton(T("Подключить…", "Set up…"))
        self.setup.setAutoDefault(False)
        self.setup.clicked.connect(self._open_setup)
        self.unpair = QPushButton(T("Отключить", "Unpair"))
        self.unpair.setAutoDefault(False)
        self.unpair.clicked.connect(self._unpair)
        for widget in (self.switch, self.setup, self.unpair):
            top.addWidget(widget, 0, Qt.AlignVCenter)
        column.addLayout(top)

        self.form = QWidget()
        form = QVBoxLayout(self.form)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)
        self.steps = label(T("1. В Telegram откройте @BotFather, отправьте /newbot и придумайте имя: он пришлёт токен.\n"
                               "2. Вставьте токен сюда. Он хранится в диспетчере учётных данных Windows, не в файлах.\n"
                               "3. Отправьте своему боту /start: DroneDesk спросит здесь, подключить ли этот аккаунт.",
                               "1. In Telegram, open @BotFather, send /newbot and pick a name: it sends you a token.\n"
                               "2. Paste the token here. It is kept in Windows Credential Manager, not in a file.\n"
                               "3. Send /start to your bot: DroneDesk asks here whether to pair that account."),
                             note=True, wrap=True)
        form.addWidget(self.steps)
        self.entry = QWidget()
        entry = QHBoxLayout(self.entry)
        entry.setContentsMargins(0, 0, 0, 0)
        entry.setSpacing(8)
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.Password)
        self.token.setPlaceholderText(T("Токен бота", "Bot token"))
        self.token.setMinimumHeight(32)
        self.token.returnPressed.connect(self._pair)
        self.check = QPushButton(T("Проверить", "Check"))
        self.check.setAutoDefault(False)
        self.check.clicked.connect(self._pair)
        entry.addWidget(self.token, 1)
        entry.addWidget(self.check)
        form.addWidget(self.entry)
        answer = QHBoxLayout()
        answer.setSpacing(8)
        self.accept = QPushButton(T("Подключить этот аккаунт", "Pair this account"))
        self.accept.setAutoDefault(False)
        self.accept.clicked.connect(self._accept)
        self.decline = QPushButton(T("Отмена", "Cancel"))
        self.decline.setAutoDefault(False)
        self.decline.clicked.connect(self._cancel)
        answer.addWidget(self.accept)
        answer.addWidget(self.decline)
        answer.addStretch(1)
        form.addLayout(answer)
        column.addWidget(self.form)
        self.form.setVisible(False)
        self._setting_up = False

        self._timer = QTimer(self, interval=500, timeout=self.refresh)
        self.refresh()

    # ------------------------------------------------------------------ live only while on screen

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.refresh()
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._timer.stop()

    def refresh(self) -> None:
        """One state at a time: the steps and the token field only while a token is to be pasted; then only what is
        waited for (/start), then only the question "pair this account?"."""
        state, words = self.phone.status()
        paired = state in ("paired", "off") and self.phone.paired()
        if paired:
            self._setting_up = False
        pairing = not paired and (state in ("checking", "waiting_start", "found", "error") or self._setting_up)
        entering = pairing and state in ("off", "error")
        self.status.setText("" if entering and state == "off" else words)  # "Not paired." says nothing the steps don't
        self.status.setVisible(bool(self.status.text()))
        self.steps.setVisible(entering)
        self.entry.setVisible(entering)
        self.switch.blockSignals(True)
        self.switch.setChecked(bool(self.phone.settings.enabled) and paired)
        self.switch.blockSignals(False)
        self.switch.setVisible(paired)
        self.unpair.setVisible(paired)
        self.setup.setVisible(not paired and not pairing)
        self.form.setVisible(pairing)
        self.accept.setVisible(state == "found")
        self.decline.setVisible(pairing)
        self.check.setEnabled(state != "checking")
        self.token.setEnabled(state not in ("checking", "found"))

    # ------------------------------------------------------------------ the user's clicks

    def _open_setup(self) -> None:
        self._setting_up = True
        self.form.setVisible(True)
        self.token.setFocus()
        self.refresh()

    def _pair(self) -> None:
        self.phone.pair(self.token.text())
        self.refresh()

    def _accept(self) -> None:
        if self.phone.confirm_pairing():
            self.token.clear()
            self._setting_up = False
        self.refresh()

    def _cancel(self) -> None:
        self.phone.cancel_pairing()
        self.token.clear()
        self._setting_up = False
        self.refresh()

    def _switched(self, on: bool) -> None:
        self.phone.settings.enabled = bool(on)
        self.phone.save()
        self.refresh()

    def _unpair(self) -> None:
        self.phone.unpair()
        self.refresh()
