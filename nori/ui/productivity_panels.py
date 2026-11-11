"""The few new pieces of interface: the reminder card next to the character, and three small panels opened from the tray
menu (reminders and tasks, memory, connections). Same colours as the settings dialogs; nothing full-screen, no Windows
notifications.

The card shows the reminder that was just said, with Готово / Отложить / Закрыть (and Открыть when the reminder has a
file). Several in a row stack as a queue: the card shows the newest and how many wait.
"""

from __future__ import annotations

import datetime as dt
import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget)

from ..productivity.reminders import REPEAT_WORDS
from .. import i18n
from ..i18n import T
REPEAT_WORDS_EN = {"daily": "every day", "weekdays": "on weekdays", "weekly": "every week", "monthly": "every month"}
from .dialogs import EmptyHint, accent, style

CARD_STYLE = """
QFrame#card { background: rgba(18, 14, 31, 238); border: 1px solid #4a3d70; border-radius: 12px; }
QLabel { color: #ece6ff; font: 10pt "Segoe UI"; }
QLabel#title { color: #bd8dfb; font: 600 8pt "Segoe UI"; }
QLabel#more { color: #9a90b8; font: 8pt "Segoe UI"; }
QPushButton { background: #2a2045; color: #ece6ff; border: 1px solid #4a3d70; border-radius: 6px; padding: 3px 9px;
              font: 9pt "Segoe UI"; }
QPushButton:hover { background: #352a58; }
"""
def _when(moment: float) -> str:
    wall = dt.datetime.fromtimestamp(moment)
    today = dt.date.today()
    if i18n.en():
        day = "today" if wall.date() == today else "tomorrow" if wall.date() == today + dt.timedelta(days=1) else wall.strftime("%b %d")
    else:
        day = "сегодня" if wall.date() == today else "завтра" if wall.date() == today + dt.timedelta(days=1) else wall.strftime("%d.%m")
    return f"{day} {i18n.clock(wall.hour, wall.minute)}"


class ReminderCard(QWidget):
    """A small card beside the avatar. Emits (action, reminder id): done | snooze | dismiss | open."""
    acted = Signal(str, int)

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(CARD_STYLE)
        self._accent = "#bd8dfb"
        self.queue: list[tuple[int, str, str]] = []  # (id, text, related path)
        frame = QFrame(self)
        frame.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(12, 9, 12, 10)
        box.setSpacing(6)
        self.title = QLabel(T("Напоминание", "Reminder"))
        self.title.setObjectName("title")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(280)
        self.more = QLabel()
        self.more.setObjectName("more")
        row = QHBoxLayout()
        row.setSpacing(6)
        self.done_button = QPushButton(T("Готово", "Done"))
        self.snooze_button = QPushButton(T("+10 мин", "+10 min"))
        self.open_button = QPushButton(T("Открыть", "Open"))
        self.close_button = QPushButton(T("Закрыть", "Close"))
        for button, action in ((self.done_button, "done"), (self.snooze_button, "snooze"), (self.open_button, "open"),
                               (self.close_button, "dismiss")):
            button.clicked.connect(lambda _=False, a=action: self._act(a))
            row.addWidget(button)
        box.addWidget(self.title)
        box.addWidget(self.text)
        box.addWidget(self.more)
        box.addLayout(row)
        self.anchor = QRect()
        self._auto_hide = QTimer(self, singleShot=True, timeout=self.hide)  # unanswered: it stays in the panel, the card goes

    def restyle(self) -> None:
        """The card lives as long as the app: its title takes the active drone's colour at each showing."""
        if accent() != self._accent:
            self.setStyleSheet(CARD_STYLE.replace(self._base_accent, accent()))
            self._accent = accent()

    _base_accent = "#bd8dfb"

    def push(self, reminder_id: int, text: str, related: str = "", anchor: QRect | None = None) -> None:
        self.queue = [q for q in self.queue if q[0] != reminder_id] + [(reminder_id, text, related)]
        if anchor is not None:
            self.anchor = anchor
        self._show_current()

    def _show_current(self) -> None:
        if not self.queue:
            self.hide()
            return
        rid, text, related = self.queue[-1]
        self.restyle()
        # the card lives as long as the app: its words follow the language at each showing
        self.title.setText(T("Напоминание", "Reminder"))
        for button, ru, en in ((self.done_button, "Готово", "Done"), (self.snooze_button, "+10 мин", "+10 min"),
                               (self.open_button, "Открыть", "Open"), (self.close_button, "Закрыть", "Close")):
            button.setText(T(ru, en))
        self.text.setText(i18n.localize(text))
        waiting = len(self.queue) - 1
        self.more.setText(T(f"Ещё ждут: {waiting}", f"Still waiting: {waiting}") if waiting else "")
        self.more.setVisible(bool(waiting))
        self.open_button.setVisible(bool(related))
        self.adjustSize()
        self._place()
        self.show()
        self._auto_hide.start(10 * 60 * 1000)

    def _place(self) -> None:
        screen = self.screen().availableGeometry() if self.screen() else QRect(0, 0, 1920, 1080)
        x = self.anchor.left() - self.width() - 8 if self.anchor.left() - self.width() - 8 > screen.left() else self.anchor.right() + 8
        y = max(screen.top(), min(self.anchor.top(), screen.bottom() - self.height()))
        self.move(x, y)

    def _act(self, action: str) -> None:
        if not self.queue:
            return
        rid = self.queue[-1][0]
        if action != "open":
            self.queue.pop()
        self.acted.emit(action, rid)
        self._show_current()


# ====================================================================== panels

class _Panel(QDialog):
    def __init__(self, title: str) -> None:
        super().__init__(None)
        self.setWindowTitle(title)
        self.setStyleSheet(style())
        self.setMinimumWidth(460)
        self.layout_ = QVBoxLayout(self)

    @staticmethod
    def note(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setProperty("role", "note")  # the shared look (dialogs.STYLE)
        return label

    @staticmethod
    def buttons(*items: tuple[str, Callable[[], None]]) -> QHBoxLayout:
        row = QHBoxLayout()
        for label, action in items:
            button = QPushButton(label)
            button.clicked.connect(action)
            row.addWidget(button)
        row.addStretch(1)
        return row


class RemindersPanel(_Panel):
    def __init__(self, book, knowledge=None) -> None:
        super().__init__(T("Напоминания и задачи", "Reminders and tasks"))
        self.book, self.knowledge = book, knowledge
        tabs = QTabWidget()
        self.pending = QListWidget()
        self.history = QListWidget()
        self.tasks = QListWidget()
        for widget in (self.pending, self.history, self.tasks):
            widget.setSelectionMode(QAbstractItemView.SingleSelection)
        tabs.addTab(self._tab(self.pending, self.buttons((T("Готово", "Done"), self._done), (T("Отложить на 10 мин", "Snooze 10 min"), self._snooze),
                                                         (T("Отменить", "Cancel"), self._cancel))), T("Напоминания", "Reminders"))
        tabs.addTab(self._tab(self.tasks, self.buttons((T("Выполнено", "Done"), self._finish_task))), T("Задачи", "Tasks"))
        tabs.addTab(self._tab(self.history, None), T("История", "History"))
        self._empty = [EmptyHint(self.pending, T("Напоминаний нет.", "No reminders.")), EmptyHint(self.tasks, T("Задач нет.", "No tasks.")),
                       EmptyHint(self.history, T("Здесь будут выполненные и отменённые.", "Done and cancelled ones will be here."))]
        self.layout_.addWidget(tabs)
        self.layout_.addWidget(self.note(T("Напоминания показывает и говорит сама DroneDesk, пока она запущена. ", "DroneDesk shows and says the reminders herself while she runs. ") +
                                         T("Добавить: «напомни завтра в девять …», «каждый понедельник напоминай …».", "To add: “remind me tomorrow at 9 am to …”, “every monday at 9 am remind me to …”.")))
        self.refresh()

    @staticmethod
    def _tab(widget: QWidget, row) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)
        box.addWidget(widget)
        if row is not None:
            box.addLayout(row)
        return page

    def refresh(self) -> None:
        self.pending.clear()
        for r in self.book.fired() + self.book.pending():
            mark = "● " if r.status == "fired" else ""
            repeat = f" · {(REPEAT_WORDS_EN if i18n.en() else REPEAT_WORDS)[r.repeat]}" if r.repeat else ""
            item = QListWidgetItem(f"{mark}{_when(r.due)} — {r.text}{repeat}")
            item.setData(Qt.UserRole, r.id)
            self.pending.addItem(item)
        self.history.clear()
        names = {"created": "поставлено", "fired": "сработало", "missed": "пропущено", "done": "выполнено",
                 "snoozed": "отложено", "cancelled": "отменено", "dismissed": "закрыто", "edited": "изменено"}
        if i18n.en():
            names = {"created": "set", "fired": "went off", "missed": "missed", "done": "done", "snoozed": "snoozed",
                     "cancelled": "cancelled", "dismissed": "closed", "edited": "changed"}
        for h in reversed(self.book.history(dt.datetime.now().timestamp() - 14 * 86400)[-200:]):
            self.history.addItem(f"{_when(h['at'])} {names.get(h['event'], h['event'])}: {h['text']}")
        self.tasks.clear()
        for i, t in enumerate(getattr(self.knowledge, "tasks", []) or []):
            if not t.get("done"):
                item = QListWidgetItem(t["text"])
                item.setData(Qt.UserRole, i)
                self.tasks.addItem(item)

    def _selected(self):
        item = self.pending.currentItem()
        return self.book.get(item.data(Qt.UserRole)) if item else None

    def _done(self) -> None:
        if (r := self._selected()) is not None:
            self.book.complete(r)
            self.refresh()

    def _snooze(self) -> None:
        if (r := self._selected()) is not None:
            self.book.snooze(r, 10)
            self.refresh()

    def _cancel(self) -> None:
        if (r := self._selected()) is not None:
            if QMessageBox.question(self, T("Отменить", "Cancel"), T(f"Отменить «{r.text}»?", f"Cancel “{r.text}”?")) == QMessageBox.Yes:
                self.book.cancel(r)
                self.refresh()

    def _finish_task(self) -> None:
        item = self.tasks.currentItem()
        if item is not None and self.knowledge is not None:
            self.knowledge.finish_task(item.text())
            self.refresh()


class MemoryPanel(_Panel):
    def __init__(self, memory, knowledge, settings, save: Callable[[], None], export_dir: Callable[[], Path]) -> None:
        super().__init__(T("Память", "Memory"))
        self.memory, self.knowledge, self.settings, self.save, self.export_dir = memory, knowledge, settings, save, export_dir
        self.enabled = QCheckBox(T("Запоминать то, что я прошу запомнить", "Remember what I ask to remember"))
        self.enabled.setChecked(settings.memory_enabled)
        self.enabled.toggled.connect(self._toggle)
        self.layout_.addWidget(self.enabled)
        self.items = QListWidget()
        self.layout_.addWidget(self.items)
        self._empty = [EmptyHint(self.items, T("Пока ничего не запомнено. Скажите: «запомни, что …».", "Nothing remembered yet. Say: “remember that …”."))]
        self.layout_.addLayout(self.buttons((T("Папка проекта…", "Project folder…"), self._set_folder), (T("Удалить", "Delete"), self._delete),
                                            (T("Экспорт…", "Export…"), self._export), (T("Очистить всё", "Clear all"), self._clear)))
        self.layout_.addWidget(self.note(T("Здесь только то, что вы сами попросили запомнить. Пароли, коды и номера карт ", "Only what you asked her to remember is here. Passwords, codes and card numbers ") +
                                         T("не сохраняются. Разговоры сюда не попадают.", "are never kept. Conversations don't end up here.")))
        self.refresh()

    def refresh(self) -> None:
        self.items.clear()
        for p in self.memory.projects():
            item = QListWidgetItem(T(f"Проект {p.name}", f"Project {p.name}") + (f" — {p.description}" if p.description else "")
                                   + (f"\n    {p.path}" if p.path else T("\n    папка не указана", "\n    no folder given")))
            item.setData(Qt.UserRole, ("project", p.name))
            self.items.addItem(item)
        for m in self.memory.all():
            item = QListWidgetItem(f"{m.title}: {m.value}")
            item.setData(Qt.UserRole, ("memory", m.id))
            self.items.addItem(item)
        for fact in getattr(self.knowledge, "facts", []) or []:
            item = QListWidgetItem(T(f"Факт: {fact}", f"Fact: {fact}"))
            item.setData(Qt.UserRole, ("fact", fact))
            self.items.addItem(item)

    def _toggle(self, on: bool) -> None:
        self.settings.memory_enabled = on
        self.save()

    def _current(self):
        item = self.items.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _set_folder(self) -> None:
        current = self._current()
        if not current or current[0] != "project":
            QMessageBox.information(self, T("Папка проекта", "Project folder"), T("Выберите проект в списке.", "Choose a project in the list."))
            return
        folder = QFileDialog.getExistingDirectory(self, T(f"Папка проекта {current[1]}", f"Project folder {current[1]}"), str(Path.home()))
        if folder:
            self.memory.set_project_path(current[1], folder)
            self.refresh()

    def _delete(self) -> None:
        current = self._current()
        if not current:
            return
        if QMessageBox.question(self, T("Удалить", "Delete"), T("Удалить выбранное из памяти?", "Delete the selection from memory?")) != QMessageBox.Yes:
            return
        kind, key = current
        if kind == "project":
            self.memory.delete_project(key)
        elif kind == "memory":
            self.memory.delete(key)
        elif kind == "fact" and self.knowledge is not None:
            self.knowledge.forget(key)
        self.refresh()

    def _export(self) -> None:
        folder = self.export_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = self.memory.export(folder / f"память-{dt.date.today().isoformat()}.json", getattr(self.knowledge, "facts", []))
        QMessageBox.information(self, T("Экспорт", "Export"), T(f"Сохранено: {path}", f"Saved: {path}"))

    def _clear(self) -> None:
        if QMessageBox.question(self, T("Очистить", "Clear"), T("Удалить все проекты, воспоминания и факты? Это нельзя отменить.", "Delete all projects, memories and facts? This can't be undone.")) != QMessageBox.Yes:
            return
        self.memory.clear()
        if self.knowledge is not None:
            self.knowledge.forget_everything()
        self.refresh()


class ConnectionsPanel(_Panel):
    """Connectors with their state, an on/off box each, and the Google account."""
    google_connect = Signal()
    google_disconnect = Signal()

    def __init__(self, connectors, auth, settings, save: Callable[[], None], zone_name: str) -> None:
        super().__init__(T("Подключения", "Connections"))
        self.connectors, self.auth, self.settings, self.save = connectors, auth, settings, save
        self.list = QListWidget()
        self.list.setMinimumHeight(400)  # all eleven services without scrolling
        self.list.itemChanged.connect(self._toggled)
        self.layout_.addWidget(self.list)
        self.account = QLabel()
        self.layout_.addWidget(self.account)
        self.layout_.addLayout(self.buttons((T("Файл клиента Google…", "Google client file…"), self._pick_client), (T("Подключить Google", "Connect Google"), self.google_connect.emit),
                                            (T("Отключить Google", "Disconnect Google"), self._disconnect), (T("Обновить", "Refresh"), self.refresh)))
        self.layout_.addWidget(self.note(
            T(f"Часовой пояс: {zone_name}. Google подключается через страницу Google в браузере: пароль DroneDesk не видит, ",
              f"Time zone: {zone_name}. Google connects through Google's page in the browser: DroneDesk never sees the password; ") +
            T("доступ хранится в Диспетчере учётных данных Windows. Как создать файл клиента: docs/GOOGLE_SETUP.md.", "access is kept in the Windows Credential Manager. How to make the client file: docs/GOOGLE_SETUP.md.")))
        self.refresh()

    def refresh(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for c in self.connectors.items.values():
            item = QListWidgetItem(c.line())
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if c.enabled else Qt.Unchecked)
            item.setData(Qt.UserRole, c.name)
            self.list.addItem(item)
        self.list.blockSignals(False)
        account = self.auth.account() if self.auth is not None else None
        client = self.settings.productivity.google_client_file
        if account:
            self.account.setText(T(f"Аккаунт Google: {account['email'] or 'подключён'}", f"Google account: {account['email'] or 'connected'}"))
        else:
            self.account.setText(T("Аккаунт Google не подключён.", "The Google account isn't connected.")
                                 + ("" if client else T(" Сначала выберите файл клиента.", " Choose the client file first.")))

    def _toggled(self, item: QListWidgetItem) -> None:
        self.connectors.enable(item.data(Qt.UserRole), item.checkState() == Qt.Checked)
        self.refresh()

    def _pick_client(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, T("Файл OAuth-клиента Google (Desktop app)", "Google OAuth client file (Desktop app)"), str(Path.home() / "Downloads"),
                                              "JSON (*.json)")
        if path:
            self.settings.productivity.google_client_file = path
            self.save()
            self.refresh()

    def _disconnect(self) -> None:
        if QMessageBox.question(self, T("Отключить Google", "Disconnect Google"), T("Отозвать доступ DroneDesk к аккаунту Google?", "Revoke DroneDesk's access to the Google account?")) == QMessageBox.Yes:
            self.google_disconnect.emit()


def open_path(path: str) -> None:
    os.startfile(path)  # noqa: S606 - the Windows association, as a double click would
