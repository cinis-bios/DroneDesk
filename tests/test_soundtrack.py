"""The soundtrack inside the program: its list, its albums, the phrases that play it, and a player that only shows
what plays (no video, no folder pickers). MOCKED: audio output (setSource/play are recorded, nothing sounds)."""

import json
import threading
from types import SimpleNamespace

import pytest

from PySide6.QtCore import Qt

from dronedesk.commands.engine import Call, Engine
from dronedesk.media import library
from dronedesk.tools import media as media_tools
from dronedesk.ui.player import NOW

from test_commands import FakeResolver


def test_the_list_that_ships_names_four_albums_in_the_order_they_play():
    doc = json.loads((library.OST_DIR / "ost.json").read_text(encoding="utf-8"))
    assert [(a["name"], len(a["tracks"])) for a in doc["albums"]] == [
        ("Pilot", 16), ("Volume 1", 16), ("Volume 2", 25), ("Volume 3", 24)]
    assert doc["albums"][0]["tracks"][0] == "Murder Drones" and doc["albums"][3]["tracks"][-1].startswith("BITE ME")
    assert len({a["folder"] for a in doc["albums"]}) == 4
    for album in doc["albums"]:
        assert all(isinstance(t, str) and t.strip() for t in album["tracks"])


@pytest.fixture
def ost(tmp_path):
    root = tmp_path / "ost"
    doc = {"albums": [{"name": "Pilot", "folder": "pilot", "tracks": ["Zeta", "Alpha", "Lost"]},
                      {"name": "Volume 1", "folder": "volume1", "tracks": ["One: Two?", "кукла"]},
                      {"name": "Volume 2", "folder": "nothing here", "tracks": ["Gone"]}]}
    root.mkdir()
    (root / "ost.json").write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    for folder, files in (("pilot", ["01.m4a", "02.m4a", "cover.webp", "notes.txt"]), ("volume1", ["01.mp3", "02.m4a"])):
        (root / folder).mkdir()
        for name in files:
            (root / folder / name).write_bytes(b"x")
    return root


def test_builtin_albums_keep_the_lists_order_and_titles(ost, tmp_path):
    albums = library.builtin_albums(ost)
    assert [a.name for a in albums] == ["Pilot", "Volume 1"]  # an album with no files is not an album
    pilot, one = albums
    assert [t.title for t in pilot.tracks] == ["Zeta", "Alpha"]  # the list's order, not the alphabet; no file - no song
    assert [t.title for t in one.tracks] == ["One: Two?", "кукла"]  # titles a file name could not hold
    assert all(t.builtin and t.album == a.name for a in albums for t in a.tracks)
    assert pilot.cover.endswith("cover.webp") and pilot.tracks[0].cover == pilot.cover and one.cover == ""
    assert library.builtin_albums(tmp_path / "absent") == []
    (ost / "ost.json").write_text("{broken", encoding="utf-8")
    assert library.builtin_albums(ost) == []


def test_the_whole_soundtrack_is_album_after_album(ost):
    albums = library.builtin_albums(ost)
    own = library.Album("Mine", "m", tracks=[library.Track("z.mp3", "Z")])
    whole = library.soundtrack([*albums, own])
    assert [t.title for t in whole.tracks] == ["Zeta", "Alpha", "One: Two?", "кукла"]  # the user's own songs are not in it
    assert whole.folder == library.SOUNDTRACK and whole.cover == albums[0].cover
    assert library.soundtrack([own]) is None


def test_albums_by_the_words_people_say(ost):
    albums = library.builtin_albums(ost)
    assert library.find_album(albums, "первый альбом").name == "Volume 1"
    assert library.find_album(albums, "первый волюм").name == "Volume 1"
    for spoken in ("пилот", "альбом пилот", "пилотный альбом", "pilot"):
        assert library.find_album(albums, spoken).name == "Pilot", spoken


@pytest.fixture
def engine():
    return Engine(FakeResolver())


@pytest.mark.parametrize("phrase,tool,args", [
    ("поставь плейлист", "player.soundtrack", {}),
    ("включи плейлист", "player.soundtrack", {}),
    ("включи весь плейлист", "player.soundtrack", {}),
    ("поставь плейлист дронов убийц", "player.soundtrack", {}),
    ("включи саундтрек", "player.soundtrack", {}),
    ("включи ост дронов убийц", "player.soundtrack", {}),
    ("включи плейлист рок", "player.playlist", {"name": "рок"}),  # a saved one, by its name, as before
    ("включи пилот", "player.album", {"query": "pilot"}),
    ("включи альбом пилот", "player.album", {"query": "pilot"}),
    ("включи первый альбом", "player.album", {"query": "первый альбом"}),
    ("покажи плейлист", "player.view", {"mode": "expanded"}),
])
def test_the_phrases(engine, phrase, tool, args):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    assert (outcome.tool, outcome.params) == (tool, args)


def test_video_is_no_longer_a_view_of_the_player(engine):
    outcome = engine.match("покажи видео")
    assert not (isinstance(outcome, Call) and outcome.tool == "player.view")


@pytest.mark.parametrize("said,ru", [("play the playlist", "включи плейлист"), ("play the soundtrack", "включи плейлист"),
                                     ("play the pilot", "включи пилот"), ("play the first album", "включи первый альбом"),
                                     ("play playlist road trip", "включи плейлист road trip")])
def test_the_english_phrases(said, ru):
    from dronedesk.commands import english

    assert english.to_russian(said) == ru


class Hub:
    def call(self, fn, timeout=6.0):
        return fn()


class Window:
    def __init__(self, albums):
        self.albums = albums
        self.ost = library.soundtrack(albums)
        self.cfg = SimpleNamespace(source="auto")
        self.library_ready = threading.Event()
        self.library_ready.set()
        self.played = []

    def find_album(self, spoken):
        return library.find_album(self.albums, spoken)

    def play_album(self, album, start=0):
        self.played.append(album)

    def show_player(self):
        pass

    def play_library(self):
        return bool(self.albums)


def test_her_answers(ost, monkeypatch):
    own = library.Album("Demo", "d", "Me", [library.Track("z.mp3", "Z")])
    window = Window([*library.builtin_albums(ost), own])
    monkeypatch.setattr(media_tools, "PLAYER", SimpleNamespace(hub=Hub(), window=window))
    answer = media_tools.play_album("пилот")
    assert answer.ok and answer.say == "Включаю лучшие песни." and window.played[-1].name == "Pilot"
    assert media_tools.play_album("первый альбом").say == "Включаю лучшие песни." and window.played[-1].name == "Volume 1"
    assert media_tools.play_album("demo").say == "Включаю Me — Demo."  # the user's own album is named, as before
    answer = media_tools.play_soundtrack()
    assert answer.ok and answer.say == "Как скажешь."
    assert [t.title for t in window.played[-1].tracks] == ["Zeta", "Alpha", "One: Two?", "кукла"]
    window.ost = None  # the files were never installed: she says so and plays nothing
    before = len(window.played)
    assert not media_tools.play_soundtrack().ok and len(window.played) == before


def test_the_tools_are_registered_and_video_is_not_a_mode():
    from dronedesk.tools.base import Registry

    registry = Registry()
    media_tools.register(registry)
    assert registry.get("player.soundtrack") is not None
    assert not registry.execute("player.view", {"mode": "video"}).ok


def test_english_answers():
    from dronedesk import i18n

    i18n.set_language("en", "auto")
    assert i18n.localize("Включаю лучшие песни.") == "Playing the best songs."
    assert i18n.localize("Как скажешь.") == "As you say."


# ------------------------------------------------------------------ the window itself

@pytest.fixture
def window(tmp_path, monkeypatch, ost):
    from PySide6.QtWidgets import QApplication, QWidget

    from dronedesk.config import MediaConfig
    from dronedesk.ui import player as ui

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: self.library_ready.set())
    monkeypatch.setattr(ui.MediaPlayer, "_pause_external", lambda self: None)
    avatar = QWidget()
    window = ui.MediaPlayer(MediaConfig(show_external=False, mode="video", resume=False), avatar)  # a mode of an old version
    window.tick.stop()
    window.save_timer.stop()
    window.loads = []
    monkeypatch.setattr(window.player, "play", lambda: window.loads.append("play"))
    monkeypatch.setattr(window.player, "setSource", lambda source: window.loads.append(source.toLocalFile()))
    monkeypatch.setattr(window, "show", lambda: None)
    try:
        yield window
    finally:
        window.close_player()
        window.deleteLater()
        avatar.deleteLater()


def test_the_player_has_no_video_and_no_folder_pickers(window):
    from PySide6.QtWidgets import QMenu

    from dronedesk.ui import player as ui

    assert "video" not in ui.MODES and window.mode == "mini" and window.prev_mode == "mini"
    for gone in ("b_video", "video_box", "video", "_pick_folder"):
        assert not hasattr(window, gone), gone
    window.set_mode("video")
    assert window.mode == "mini"  # not a mode: nothing changes
    seen = []
    real = QMenu.popup
    try:
        QMenu.popup = lambda menu, *a: seen.append(menu)
        window._menu()
    finally:
        QMenu.popup = real

    def texts(menu):
        for action in menu.actions():
            yield action.text()
            if action.menu() is not None:
                yield from texts(action.menu())

    said = [t.lower() for menu in seen for t in texts(menu)]
    assert said and not [t for t in said if "папк" in t or "folder" in t or "видео" in t]


def test_the_player_plays_the_soundtrack_and_says_where_it_plays_from(window, ost, tmp_path):
    albums = library.builtin_albums(ost)
    own = library.Album("Demo", str(tmp_path), tracks=[library.Track(str(tmp_path / "z.mp3"), "Z")])
    window._library_ready([*albums, own], initial=False)
    assert window.ost is not None and len(window.ost.tracks) == 4
    window.play_album(window.ost, 2)
    assert window.track.title == "One: Two?" and window.loads[-1] == "play"
    assert window.loads[-2].replace("/", "\\") == window.track.path
    assert window.badge.text() == "Саундтрек" and window.playlist.count() == 4
    assert "видео" not in window.playlist.item(0).text()
    window.open_tab(1)  # the library: the user's own album only, the soundtrack is a surprise
    assert [window.library_list.item(i).text() for i in range(window.library_list.count())] == ["Demo"]
    window.open_tab(2)
    assert [window.source_list.item(i).data(Qt.UserRole) for i in range(5)] == ["auto", "local", "yandex", "spotify", "browser"]
    window.source_list.itemClicked.emit(window.source_list.item(1))
    assert window.cfg.source == "local" and window.source_list.item(1).data(NOW) and not window.source_list.item(0).data(NOW)
    window.play_index(0)  # a song of the first album: its own cover, though the list is the whole soundtrack
    assert window.track.cover.endswith("cover.webp")
    window.save_state()
    window.album = window.track = None
    window._restore_state()
    assert window.album is own  # after a restart the soundtrack does not come back by itself
    window.play_album(own)
    assert window.badge.text() == "Мои файлы"
