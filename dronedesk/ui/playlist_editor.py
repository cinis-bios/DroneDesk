"""A small editor for named local playlists, using the existing player's palette."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

from .dialogs import EmptyHint, style
from .utility_motion import UtilityDialog, reveal
from ..i18n import T
from ..media.library import Album


class PlaylistEditor(UtilityDialog):
    def __init__(self, parent, name: str, paths: tuple[str, ...], albums: list[Album]) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Плейлист", "Playlist"))
        self.resize(440, 420)
        self.setMinimumSize(360, 320)
        self.setStyleSheet(style())
        self.albums = albums
        self.titles = {t.path: f"{t.title} — {a.label}" for a in albums for t in a.tracks}
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)
        heading = QLabel(T("Новый плейлист", "New playlist") if not name else T("Редактировать плейлист", "Edit playlist"))
        heading.setObjectName("pageTitle")
        root.addWidget(heading)
        self.name = QLineEdit(name)
        self.name.setMaxLength(80)
        self.name.setPlaceholderText(T("Название плейлиста", "Playlist name"))
        self.name.setAccessibleName(T("Название плейлиста", "Playlist name"))
        root.addWidget(self.name)
        self.summary = QLabel()
        self.summary.setProperty("role", "note")
        root.addWidget(self.summary)
        self.tracks = QListWidget()
        self.tracks.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tracks.setDragDropMode(QAbstractItemView.InternalMove)
        root.addWidget(self.tracks, 1)
        self.tracks.setAccessibleName(T("Порядок песен", "Track order"))
        self.empty = EmptyHint(self.tracks, T("Добавьте песни из медиатеки.", "Add songs from your library."))
        self._append(paths)
        self.tracks.model().rowsMoved.connect(self._changed)
        for sequence, step in (("Alt+Up", -1), ("Alt+Down", 1)):
            shortcut = QShortcut(QKeySequence(sequence), self.tracks)
            shortcut.setContext(Qt.WidgetWithChildrenShortcut)
            shortcut.activated.connect(lambda step=step: self._move(step))
        row = QHBoxLayout()
        add = QPushButton(T("Добавить…", "Add…"))
        add.clicked.connect(self._pick_tracks)
        remove = QPushButton(T("Убрать выбранные", "Remove selected"))
        remove.clicked.connect(self._remove)
        remove.setEnabled(False)
        self.tracks.itemSelectionChanged.connect(lambda: remove.setEnabled(bool(self.tracks.selectedItems())))
        row.addWidget(add)
        row.addWidget(remove)
        root.addLayout(row)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Save).setText(T("Сохранить", "Save"))
        self.buttons.button(QDialogButtonBox.Cancel).setText(T("Отмена", "Cancel"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self.name.textChanged.connect(self._valid)
        self._valid()

    def _valid(self) -> None:
        self.buttons.button(QDialogButtonBox.Save).setEnabled(bool(self.name.text().strip()))

    def paths(self) -> tuple[str, ...]:
        return tuple(self.tracks.item(i).data(Qt.UserRole) for i in range(self.tracks.count()))

    def _append(self, paths) -> None:
        existing = set(self.paths())
        for path in paths:
            if path in existing:
                continue
            title = self.titles.get(path, T("Недоступен", "Unavailable") + " — " + path)
            item = QListWidgetItem(title)
            item.setToolTip(path)
            item.setData(Qt.UserRole, path)
            self.tracks.addItem(item)
            existing.add(path)

        self._changed()

    def _changed(self, *_):
        count = self.tracks.count()
        self.summary.setText(T(f"Песен: {count}   ·   Порядок: перетаскивание или Alt+↑/↓",
                               f"Tracks: {count}   ·   Reorder by dragging or Alt+↑/↓"))
        self.empty.refresh()
        reveal(self.summary)

    def _move(self, step):
        rows = sorted(self.tracks.row(item) for item in self.tracks.selectedItems())
        if not rows or rows[0] + step < 0 or rows[-1] + step >= self.tracks.count():
            return
        for row in rows if step < 0 else reversed(rows):
            item = self.tracks.takeItem(row)
            self.tracks.insertItem(row + step, item)
            item.setSelected(True)
        self._changed()

    def _remove(self) -> None:
        for item in self.tracks.selectedItems():
            self.tracks.takeItem(self.tracks.row(item))

        self._changed()

    def _pick_tracks(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(T("Песни из медиатеки", "Songs from your library"))
        dialog.resize(480, 420)
        root = QVBoxLayout(dialog)
        search = QLineEdit()
        search.setClearButtonEnabled(True)
        search.setPlaceholderText(T("Найти песню или альбом…", "Find a song or album…"))
        root.addWidget(search)
        choices = QListWidget()
        choices.setSelectionMode(QAbstractItemView.ExtendedSelection)
        for path, title in self.titles.items():
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, path)
            choices.addItem(item)
        root.addWidget(choices)

        def filter_tracks(text):
            words = text.casefold().split()
            for i in range(choices.count()):
                item = choices.item(i)
                item.setHidden(not all(w in item.text().casefold() for w in words))

        search.textChanged.connect(filter_tracks)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText(T("Добавить", "Add"))
        buttons.button(QDialogButtonBox.Cancel).setText(T("Отмена", "Cancel"))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        root.addWidget(buttons)
        if dialog.exec() == QDialog.Accepted:
            self._append(item.data(Qt.UserRole) for item in choices.selectedItems() if not item.isHidden())
