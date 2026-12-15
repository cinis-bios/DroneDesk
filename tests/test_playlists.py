"""Named playlists: persistence, safe failures, deterministic commands and actual Qt integration."""

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMenu, QWidget

from dronedesk import i18n
from dronedesk.commands.engine import Call, Engine
from dronedesk.media.library import Album, Track
from dronedesk.media.playlists import PlaylistError, PlaylistStore, error_message
from dronedesk.media.queue import PlayQueue
from dronedesk.tools import media
from dronedesk.tools.base import Registry
from test_commands import FakeResolver


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.005)
    assert predicate()


@pytest.fixture
def songs(tmp_path):
    tracks = []
    for name in ("Knife Dance", "Eternal Dream", "Bite Me"):
        path = tmp_path / f"{name}.wav"
        path.write_bytes(b"not decoded by the mocked playback")
        tracks.append(Track(str(path), name))
    return [Album("Volume 1", str(tmp_path / "one"), "AJ", tracks[:2]),
            Album("Volume 2", str(tmp_path / "two"), "AJ", tracks[2:])]


def test_persistence_edit_order_rename_and_delete_leave_media_intact(tmp_path, songs):
    store = PlaylistStore(tmp_path / "playlists.json")
    paths = [t.path for a in songs for t in a.tracks]
    item = store.create("Вечер", paths)
    assert PlaylistStore(store.path).find("ВЕЧЕР") == item
    saved = store.update(item.id, name="Для работы", paths=list(reversed(paths)))
    assert saved.id == item.id and saved.paths == tuple(reversed(paths))
    restarted = PlaylistStore(store.path)
    assert restarted.find("для работы") == saved
    assert restarted.find("Вечер") is None
    restarted.delete(saved.id)
    assert PlaylistStore(store.path).items == ()
    assert all(Path(p).read_bytes() == b"not decoded by the mocked playback" for p in paths)


def test_name_collisions_and_duplicates_do_not_overwrite(tmp_path, songs):
    store = PlaylistStore(tmp_path / "lists.json")
    path = songs[0].tracks[0].path
    first = store.create("  Для-работы  ", [path, path])
    assert first.paths == (path,)
    before = store.path.read_bytes()
    with pytest.raises(PlaylistError, match="duplicate"):
        store.create("для работы", [])
    assert store.path.read_bytes() == before
    second = store.create("Other")
    with pytest.raises(PlaylistError, match="duplicate"):
        store.update(second.id, name="для работы")
    assert store.get(first.id) == first


@pytest.mark.parametrize("content", [b"broken", b"[]", b'{"version":2,"playlists":[]}',
    b'{"version":1,"playlists":[null]}', b'{"version":true,"playlists":[]}'])
def test_invalid_file_is_preserved_and_cannot_be_overwritten(tmp_path, content):
    path = tmp_path / "lists.json"
    path.write_bytes(content)
    store = PlaylistStore(path)
    assert store.load_error and store.items == ()
    with pytest.raises(PlaylistError, match="unreadable"):
        store.create("New")
    assert path.read_bytes() == content


def test_failed_atomic_replace_keeps_disk_and_memory(tmp_path, monkeypatch):
    store = PlaylistStore(tmp_path / "lists.json")
    item = store.create("One")
    before = store.path.read_bytes()

    def denied(*args):
        raise PermissionError("disk unavailable")

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(PlaylistError, match="save"):
        store.update(item.id, name="Two")
    assert store.items == (item,) and store.path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("name", ["", "   ", "!!!", "x" * 81])
def test_bad_names_are_rejected(tmp_path, name):
    with pytest.raises(PlaylistError, match="name"):
        PlaylistStore(tmp_path / "lists.json").create(name)


def test_playback_resolves_saved_order_and_skips_missing_or_outside_library(tmp_path, songs):
    store = PlaylistStore(tmp_path / "lists.json")
    paths = [t.path for a in songs for t in a.tracks]
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"media outside the scanned library")
    item = store.create("Mix", [paths[2], paths[0], paths[1], str(outside)])
    Path(paths[1]).unlink()
    album, missing = item.resolve(songs)
    assert [t.path for t in album.tracks] == [paths[2], paths[0]]
    assert album.folder == f"playlist:{item.id}" and missing == 2
    assert outside.exists()  # no launch/import of an unapproved file


@pytest.mark.parametrize("language,phrase,tool,params", [
    ("ru", "включи плейлист вечер", "player.playlist", {"name": "вечер"}),
    ("ru", "поставь мой плейлист volume 2", "player.playlist", {"name": "volume 2"}),
    ("ru", "покажи мои плейлисты", "player.playlists", {}),
    ("ru", "какие у меня плейлисты", "player.playlists", {}),
    ("ru", "сохрани текущую очередь как плейлист вечер", "player.playlist_save", {"name": "вечер"}),
    ("ru", "покажи плейлист", "player.view", {"mode": "expanded"}),
    ("en", "play my playlist Evening", "player.playlist", {"name": "evening"}),
    ("en", "show my playlists", "player.playlists", {}),
    ("en", "save the current queue as a playlist Evening", "player.playlist_save", {"name": "evening"}),
    ("en", "show my playlist", "player.view", {"mode": "expanded"}),
])
def test_named_playlists_do_not_capture_albums_or_queue_view(language, phrase, tool, params):
    i18n.set_language(language)
    result = Engine(FakeResolver()).match(phrase)
    assert isinstance(result, Call) and (result.tool, result.params) == (tool, params)


@pytest.fixture
def player(tmp_path, songs, monkeypatch):
    played = []
    ready = threading.Event()
    ready.set()
    window = SimpleNamespace(playlists=PlaylistStore(tmp_path / "lists.json"), albums=songs, album=songs[0],
                             library_ready=ready, queue=PlayQueue(2), _showing_local=lambda: True,
                             play_album=lambda a: played.append(a), show_player=lambda: None)
    monkeypatch.setattr(media, "PLAYER", SimpleNamespace(window=window, hub=SimpleNamespace(call=lambda fn: fn())))
    registry = Registry()
    media.register(registry)
    return window, played, registry


def test_save_list_and_play_through_real_registry(player):
    window, played, registry = player
    assert registry.execute("player.playlist_save", {"name": "Вечер"}).ok
    listing = registry.execute("player.playlists", {})
    assert listing.ok and listing.data == {"playlists": ["Вечер"]}
    result = registry.execute("player.playlist", {"name": "вечер"})
    assert result.ok and result.data["tracks"] == 2
    assert played[0].tracks == window.album.tracks
    before = window.playlists.path.read_bytes()
    assert not registry.execute("player.playlist_save", {"name": "ВЕЧЕР"}).ok
    assert window.playlists.path.read_bytes() == before


def test_empty_unknown_and_unavailable_lists_never_change_playback(player):
    window, played, registry = player
    assert not registry.execute("player.playlists", {}).ok
    assert not registry.execute("player.playlist", {"name": "unknown"}).ok
    window.playlists.create("Empty")
    assert not registry.execute("player.playlist", {"name": "Empty"}).ok
    assert played == []


def test_external_source_cannot_be_saved_as_fake_local_queue(player):
    window, played, registry = player
    window._showing_local = lambda: False
    assert not registry.execute("player.playlist_save", {"name": "External"}).ok
    assert not window.playlists.items and not played


def test_all_new_tool_errors_and_russian_names_have_english_answers():
    i18n.set_language("en")
    for code in ("name", "duplicate", "limit", "path", "missing", "unreadable", "save", "unknown"):
        assert "can't say" not in i18n.localize(error_message(PlaylistError(code)))
    assert i18n.localize("Плейлисты (1): Для работы.") == "Playlists (1): Для работы."
    assert i18n.localize("Включаю плейлист «Вечер». Пропущено недоступных файлов: 2.") == \
        "Playing playlist “Вечер”. Skipped unavailable files: 2."


def test_editor_reorders_removes_and_retains_unavailable_references(songs, tmp_path):
    from dronedesk.ui.playlist_editor import PlaylistEditor

    paths = [t.path for a in songs for t in a.tracks]
    missing = str(tmp_path / "missing.wav")
    dialog = PlaylistEditor(None, "Mix", (*paths, missing), songs)
    try:
        item = dialog.tracks.takeItem(2)
        dialog.tracks.insertItem(0, item)
        assert dialog.paths() == (paths[2], paths[0], paths[1], missing)
        dialog.tracks.clearSelection()
        dialog.tracks.item(1).setSelected(True)
        dialog._remove()
        assert dialog.paths() == (paths[2], paths[1], missing)
        dialog.name.setText(" ")
        assert not dialog.buttons.button(QDialogButtonBox.Save).isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_actual_player_plays_and_restores_playlist_without_starting_audio(tmp_path, songs, monkeypatch):
    from dronedesk.config import MediaConfig
    from dronedesk.ui import player as ui

    monkeypatch.setattr(ui, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: self.library_ready.set())
    monkeypatch.setattr(ui.MediaPlayer, "_pause_external", lambda self: None)
    avatar = QWidget()
    window = ui.MediaPlayer(MediaConfig(show_external=False, mode="hidden"), avatar)
    window.tick.stop()
    window.save_timer.stop()
    window.albums = songs
    item = window.playlists.create("Mix", [songs[1].tracks[0].path, songs[0].tracks[1].path])
    loads, shown = [], []
    monkeypatch.setattr(window.player, "play", lambda: loads.append("play"))
    monkeypatch.setattr(window.player, "setSource", lambda source: loads.append(source.toLocalFile()))
    monkeypatch.setattr(window, "show_player", lambda: shown.append(True))
    try:
        window._play_saved(item.id)
        wait_for(lambda: not window._playlist_busy)
        assert window.album.folder == f"playlist:{item.id}"
        assert window.track.path == songs[1].tracks[0].path and shown == [True]
        window.play_index(1)
        assert window.track.path == songs[0].tracks[1].path
        window.save_state()
        calls = []
        monkeypatch.setattr(window, "_load_album", lambda album, index, **kw: calls.append((album, index, kw)))
        window._restore_state()
        assert calls[0][0].name == "Mix" and calls[0][1] == 1 and calls[0][2]["play"] is False
        menu = QMenu()
        window._fill_playlist_menu(menu)
        assert any(action.menu() and "Mix" in action.text() for action in menu.actions())
    finally:
        window.close_player()
        window.deleteLater()
        avatar.deleteLater()


def test_concurrent_saves_keep_both_ui_and_voice_changes(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    store = PlaylistStore(tmp_path / "lists.json")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: store.create(f"Playlist {n}"), range(12)))
    assert len(store.items) == len(PlaylistStore(store.path).items) == 12


def test_playlist_disk_work_is_bounded_and_returns_to_qt_thread(tmp_path, monkeypatch):
    from dronedesk.config import MediaConfig
    from dronedesk.ui import player as ui

    monkeypatch.setattr(ui, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: self.library_ready.set())
    avatar = QWidget()
    window = ui.MediaPlayer(MediaConfig(show_external=False, mode="hidden"), avatar)
    window.tick.stop()
    window.save_timer.stop()
    entered, release = threading.Event(), threading.Event()
    finished, rejected = [], []

    def disk_job():
        assert threading.current_thread() is not threading.main_thread()
        entered.set()
        release.wait(3)
        return "saved"

    try:
        window._playlist_job(disk_job, lambda result: finished.append((result, threading.current_thread())))
        assert entered.wait(1) and window._playlist_busy and not finished
        window._playlist_job(lambda: rejected.append(True), lambda result: None)
        assert not rejected  # repeated clicks do not create a backlog
        release.set()
        wait_for(lambda: not window._playlist_busy)
        assert finished == [("saved", threading.main_thread())]
        # Closing while a read is pending cannot restart playback from a late callback.
        release.clear()
        entered.clear()
        window._playlist_job(disk_job, lambda result: rejected.append(True))
        assert entered.wait(1)
        window.close_player()
        release.set()
        wait_for(lambda: not window._playlist_busy)
        assert not rejected
    finally:
        release.set()
        window.close_player()
        window.deleteLater()
        avatar.deleteLater()
