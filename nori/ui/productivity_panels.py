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
from .dialogs import STYLE

CARD_STYLE = """
QFrame#card { background: rgba(18, 14, 31, 238); border: 1px solid #4a3d70; border-radius: 12px; }
QLabel { color: #ece6ff; font: 10pt "Segoe UI"; }
QLabel#title { color: #8ff5c2; font: 600 8pt "Segoe UI"; }
QLabel#more { color: #9a90b8; font: 8pt "Segoe UI"; }
QPushButton { background: #2a2045; color: #ece6ff; border: 1px solid #4a3d70; border-radius: 6px; padding: 3px 9px;
              font: 9pt "Segoe UI"; }
QPushButton:hover { background: #352a58; }
"""
EXTRA_STYLE = """
QListWidget { background: #1c1630; color: #ece6ff; border: 1px solid #3a3058; border-radius: 6px; }
QListWidget::item:selected { background: #352a58; }
QTabWidget::pane { border: 1px solid #2e2648; border-radius: 8px; }
QTabBar::tab { background: #1c1630; color: #bd8dfb; padding: 5px 12px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
QTabBar::tab:selected { background: #2a2045; color: #ece6ff; }
"""


def _when(moment: float) -> str:
    wall = dt.datetime.fromtimestamp(moment)
    today = dt.date.today()
    day = "сегодня" if wall.date() == today else "завтра" if wall.date() == today + dt.timedelta(days=1) else wall.strftime("%d.%m")
    return f"{day} {wall.hour}:{wall.minute:02d}"


class ReminderCard(QWidget):
    """A small card beside the avatar. Emits (action, reminder id): done | snooze | dismiss | open."""
    acted = Signal(str, int)

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(CARD_STYLE)
        self.queue: list[tuple[int, str, str]] = []  # (id, text, related path)
        frame = QFrame(self)
        frame.setObjectName("card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        box = QVBoxLayout(frame)
        box.setContentsMargins(12, 9, 12, 10)
        box.setSpacing(6)
        self.title = QLabel("Напоминание")
        self.title.setObjectName("title")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(280)
        self.more = QLabel()
        self.more.setObjectName("more")
        row = QHBoxLayout()
        row.setSpacing(6)
        self.done_button = QPushButton("Готово")
        self.snooze_button = QPushButton("+10 мин")
        self.open_button = QPushButton("Открыть")
        self.close_button = QPushButton("Закрыть")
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
        self.text.setText(text)
        waiting = len(self.queue) - 1
        self.more.setText(f"Ещё ждут: {waiting}" if waiting else "")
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
        self.setStyleSheet(STYLE + EXTRA_STYLE)
        self.setMinimumWidth(460)
        self.layout_ = QVBoxLayout(self)

    @staticmethod
    def note(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        label.setStyleSheet("color: #9a90b8; font-size: 9pt;")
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
        super().__init__("Напоминания и задачи")
        self.book, self.knowledge = book, knowledge
        tabs = QTabWidget()
        self.pending = QListWidget()
        self.history = QListWidget()
        self.tasks = QListWidget()
        for widget in (self.pending, self.history, self.tasks):
            widget.setSelectionMode(QAbstractItemView.SingleSelection)
        tabs.addTab(self._tab(self.pending, self.buttons(("Готово", self._done), ("Отложить на 10 мин", self._snooze),
                                                         ("Отменить", self._cancel))), "Напоминания")
        tabs.addTab(self._tab(self.tasks, self.buttons(("Выполнено", self._finish_task))), "Задачи")
        tabs.addTab(self._tab(self.history, None), "История")
        self.layout_.addWidget(tabs)
        self.layout_.addWidget(self.note("Напоминания показывает и говорит сама DroneDesk, пока она запущена. "
                                         "Добавить: «напомни завтра в девять …», «каждый понедельник напоминай …»."))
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
            repeat = f" · {REPEAT_WORDS[r.repeat]}" if r.repeat else ""
            item = QListWidgetItem(f"{mark}{_when(r.due)} — {r.text}{repeat}")
            item.setData(Qt.UserRole, r.id)
            self.pending.addItem(item)
        self.history.clear()
        names = {"created": "поставлено", "fired": "сработало", "missed": "пропущено", "done": "выполнено",
                 "snoozed": "отложено", "cancelled": "отменено", "dismissed": "закрыто", "edited": "изменено"}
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
            if QMessageBox.question(self, "Отменить", f"Отменить «{r.text}»?") == QMessageBox.Yes:
                self.book.cancel(r)
                self.refresh()

    def _finish_task(self) -> None:
        item = self.tasks.currentItem()
        if item is not None and self.knowledge is not None:
            self.knowledge.finish_task(item.text())
            self.refresh()


class MemoryPanel(_Panel):
    def __init__(self, memory, knowledge, settings, save: Callable[[], None], export_dir: Callable[[], Path]) -> None:
        super().__init__("Память")
        self.memory, self.knowledge, self.settings, self.save, self.export_dir = memory, knowledge, settings, save, export_dir
        self.enabled = QCheckBox("Запоминать то, что я прошу запомнить")
        self.enabled.setChecked(settings.memory_enabled)
        self.enabled.toggled.connect(self._toggle)
        self.layout_.addWidget(self.enabled)
        self.items = QListWidget()
        self.layout_.addWidget(self.items)
        self.layout_.addLayout(self.buttons(("Папка проекта…", self._set_folder), ("Удалить", self._delete),
                                            ("Экспорт…", self._export), ("Очистить всё", self._clear)))
        self.layout_.addWidget(self.note("Здесь только то, что вы сами попросили запомнить. Пароли, коды и номера карт "
                                         "не сохраняются. Разговоры сюда не попадают."))
        self.refresh()

    def refresh(self) -> None:
        self.items.clear()
        for p in self.memory.projects():
            item = QListWidgetItem(f"Проект {p.name}" + (f" — {p.description}" if p.description else "")
                                   + (f"\n    {p.path}" if p.path else "\n    папка не указана"))
            item.setData(Qt.UserRole, ("project", p.name))
            self.items.addItem(item)
        for m in self.memory.all():
            item = QListWidgetItem(f"{m.title}: {m.value}")
            item.setData(Qt.UserRole, ("memory", m.id))
            self.items.addItem(item)
        for fact in getattr(self.knowledge, "facts", []) or []:
            item = QListWidgetItem(f"Факт: {fact}")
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
            QMessageBox.information(self, "Папка проекта", "Выберите проект в списке.")
            return
        folder = QFileDialog.getExistingDirectory(self, f"Папка проекта {current[1]}", str(Path.home()))
        if folder:
            self.memory.set_project_path(current[1], folder)
            self.refresh()

    def _delete(self) -> None:
        current = self._current()
        if not current:
            return
        if QMessageBox.question(self, "Удалить", "Удалить выбранное из памяти?") != QMessageBox.Yes:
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
        QMessageBox.information(self, "Экспорт", f"Сохранено: {path}")

    def _clear(self) -> None:
        if QMessageBox.question(self, "Очистить", "Удалить все проекты, воспоминания и факты? Это нельзя отменить.") != QMessageBox.Yes:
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
        super().__init__("Подключения")
        self.connectors, self.auth, self.settings, self.save = connectors, auth, settings, save
        self.list = QListWidget()
        self.list.setMinimumHeight(400)  # all eleven services without scrolling
        self.list.itemChanged.connect(self._toggled)
        self.layout_.addWidget(self.list)
        self.account = QLabel()
        self.layout_.addWidget(self.account)
        self.layout_.addLayout(self.buttons(("Файл клиента Google…", self._pick_client), ("Подключить Google", self.google_connect.emit),
                                            ("Отключить Google", self._disconnect), ("Обновить", self.refresh)))
        self.layout_.addWidget(self.note(
            f"Часовой пояс: {zone_name}. Google подключается через страницу Google в браузере: пароль DroneDesk не видит, "
            "доступ хранится в Диспетчере учётных данных Windows. Как создать файл клиента: docs/GOOGLE_SETUP.md."))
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
            self.account.setText(f"Аккаунт Google: {account['email'] or 'подключён'}")
        else:
            self.account.setText("Аккаунт Google не подключён." + ("" if client else " Сначала выберите файл клиента."))

    def _toggled(self, item: QListWidgetItem) -> None:
        self.connectors.enable(item.data(Qt.UserRole), item.checkState() == Qt.Checked)
        self.refresh()

    def _pick_client(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Файл OAuth-клиента Google (Desktop app)", str(Path.home() / "Downloads"),
                                              "JSON (*.json)")
        if path:
            self.settings.productivity.google_client_file = path
            self.save()
            self.refresh()

    def _disconnect(self) -> None:
        if QMessageBox.question(self, "Отключить Google", "Отозвать доступ DroneDesk к аккаунту Google?") == QMessageBox.Yes:
            self.google_disconnect.emit()


def open_path(path: str) -> None:
    os.startfile(path)  # noqa: S606 - the Windows association, as a double click would
