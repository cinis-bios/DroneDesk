"""A small editor for named local playlists, using the existing player's palette."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QPushButton, QVBoxLayout)

from ..i18n import T
from ..media.library import Album


class PlaylistEditor(QDialog):
    def __init__(self, parent, name: str, paths: tuple[str, ...], albums: list[Album]) -> None:
        super().__init__(parent)
        self.setWindowTitle(T("Плейлист", "Playlist"))
        self.resize(440, 420)
        self.setMinimumSize(360, 320)
        accent = getattr(parent, "_accent", None)
        color = accent.name() if accent else "#a35cff"
        self.setStyleSheet(f"""
            QDialog {{ background: #141226; color: #f2f0ff; }}
            QLabel {{ color: #a7a2c4; }}
            QLineEdit, QListWidget {{ background: #1d1930; color: #f2f0ff;
                border: 1px solid #39314f; border-radius: 6px; padding: 7px; }}
            QListWidget::item {{ padding: 7px; }}
            QListWidget::item:selected {{ background: {color}; color: #ffffff; }}
            QPushButton {{ background: #302840; color: #f2f0ff; border: 1px solid #49405d;
                border-radius: 6px; padding: 7px 12px; }}
            QPushButton:hover {{ border-color: {color}; }}
            QPushButton:disabled {{ color: #756c87; }}
        """)
        self.albums = albums
        self.titles = {t.path: f"{t.title} — {a.label}" for a in albums for t in a.tracks}
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)
        self.name = QLineEdit(name)
        self.name.setMaxLength(80)
        self.name.setPlaceholderText(T("Название плейлиста", "Playlist name"))
        self.name.setAccessibleName(T("Название плейлиста", "Playlist name"))
        root.addWidget(self.name)
        hint = QLabel(T("Перетаскивай песни, чтобы изменить порядок.", "Drag songs to change their order."))
        hint.setWordWrap(True)
        root.addWidget(hint)
        self.tracks = QListWidget()
        self.tracks.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tracks.setDragDropMode(QAbstractItemView.InternalMove)
        root.addWidget(self.tracks, 1)
        self._append(paths)
        row = QHBoxLayout()
        add = QPushButton(T("Добавить…", "Add…"))
        add.clicked.connect(self._pick_tracks)
        remove = QPushButton(T("Убрать выбранные", "Remove selected"))
        remove.clicked.connect(self._remove)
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

    def _remove(self) -> None:
        for item in self.tracks.selectedItems():
            self.tracks.takeItem(self.tracks.row(item))

    def _pick_tracks(self) -> None:
        dialog = QDialog(self)
        dialog.setWindowTitle(T("Песни из медиатеки", "Songs from your library"))
        dialog.resize(480, 420)
        root = QVBoxLayout(dialog)
        search = QLineEdit()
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
