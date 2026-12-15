"""One music at a time, the soundtrack that shows itself only when asked for, and nothing standing on the player."""

import threading
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

from dronedesk.config import MediaConfig  # noqa: E402
from dronedesk.media import library, sessions  # noqa: E402
from dronedesk.ui import placement  # noqa: E402


@pytest.fixture
def window(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    from dronedesk.ui import player as player_ui

    monkeypatch.setattr(player_ui.MediaPlayer, "rescan", lambda self, initial=False: None)
    pressed = []
    monkeypatch.setattr(sessions, "control", lambda app, action, seek_to=None: pressed.append((app, action)))
    avatar = QWidget()
    w = player_ui.MediaPlayer(MediaConfig(show_external=False), avatar)
    w.poll_timer.stop()
    w.cfg.show_external = True
    w._poll = lambda: None
    w.pressed, w.keep = pressed, avatar
    state = {"plays": False}
    monkeypatch.setattr(w.player, "play", lambda: state.update(plays=True))
    monkeypatch.setattr(w.player, "pause", lambda: state.update(plays=False))
    monkeypatch.setattr(w.player, "stop", lambda: state.update(plays=False))
    monkeypatch.setattr(w.player, "setSource", lambda url: None)
    monkeypatch.setattr(w, "local_playing", lambda: state["plays"])
    secret = library.Album("Volume 3", str(tmp_path / "volume3"),
                           tracks=[library.Track(str(tmp_path / f"{i}.m4a"), f"Secret {i}", "Volume 3", builtin=True) for i in range(3)])
    own = library.Album("Demo", str(tmp_path / "demo"), tracks=[library.Track(str(tmp_path / "z.mp3"), "Mine")])
    w.secret, w.own = secret, own
    w._library_ready([secret], initial=False)
    yield w
    w.close_player()
    QApplication.processEvents()


def yandex(status=sessions.PLAYING, title="Song"):
    return [sessions.SessionInfo("ru.yandex.desktop.music", title, "Somebody", "", status, 5.0, 100.0)]


def test_the_soundtrack_is_nowhere_until_asked_for(window):
    assert window.album is None and window.track is None  # it is not what an empty player shows
    assert not window.play_library()  # "play my music": the user has none
    window._fill_library()
    assert window.library_list.count() == 0
    window._show_sources()
    from dronedesk.ui.player import SUB

    shown = " ".join(str(window.source_list.item(i).data(SUB)) for i in range(window.source_list.count())).lower()
    assert "саундтрек" not in shown and "soundtrack" not in shown
    assert window.find_album("volume 3") is window.secret  # who knows its name gets it


def test_the_list_of_albums_does_not_tell(window, monkeypatch):
    from dronedesk.tools import media

    monkeypatch.setattr(media, "PLAYER", SimpleNamespace(hub=SimpleNamespace(call=lambda fn, timeout=6.0: fn()), window=window))
    assert "Volume" not in media.list_albums().say and "Volume" not in media.play_album("unknown thing").say


def test_another_program_begins_and_the_soundtrack_vanishes(window):
    window._on_sessions([], "")
    window.play_album(window.secret, 1)
    window.save_state()
    assert not window._state_path().exists()  # nor does it come back after a restart
    window._began -= 10
    window._on_sessions(yandex(), "")
    assert not window.local_playing() and window.album is None and window.track is None
    assert window.title.full == "Song" and window.playlist.count() == 0 and window._look == ""


def test_paused_it_waits_but_leaves_when_something_else_plays(window):
    window._on_sessions([], "")
    window.play_album(window.secret)
    window.player.pause()
    window._refresh()
    assert window.album is window.secret
    window._began -= 10
    window._on_sessions(yandex(), "")
    assert window.album is None


def test_the_own_music_only_pauses_and_the_other_program_is_paused_by_it(window):
    window._library_ready([window.secret, window.own], initial=False)
    assert window.album is window.own
    window._on_sessions(yandex(), "")
    window.play_album(window.own)
    end = time.time() + 2
    while not window.pressed and time.time() < end:
        time.sleep(0.01)
    assert window.pressed == [("ru.yandex.desktop.music", "pause")]
    window._on_sessions(yandex(), "")  # it has not stopped yet: that is not a new beginning
    assert window.local_playing()
    window._on_sessions(yandex(sessions.PAUSED), "")
    window._began -= 10
    window._on_sessions(yandex(), "")
    assert not window.local_playing() and window.album is window.own


def test_a_program_that_only_sounds_is_noticed_too(window):
    window.play_album(window.secret)
    window._on_heard({"yandex"})  # it played before and is falling silent
    assert window.local_playing()
    window._began -= 10
    window._on_heard({"yandex"})
    assert window.local_playing()
    for _ in range(5):
        window._on_heard(set())
    window._on_heard({"spotify"})
    assert not window.local_playing() and window.album is None


def test_volume_works_on_a_thread_that_windows_prepared_otherwise():
    comtypes = pytest.importorskip("comtypes")
    seen = []

    def work():
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
        try:
            sessions.com_ready()
            seen.append("ready")
        finally:
            comtypes.CoUninitialize()

    thread = threading.Thread(target=work)
    thread.start()
    thread.join()
    assert seen == ["ready"]


@pytest.mark.parametrize("her,side", [((1500, 700, 1700, 1000), "left"), ((0, 700, 200, 1000), "right"), ((300, 700, 500, 1000), "right")])
def test_the_player_never_stands_under_the_drone(her, side):
    x, y = placement.next_to(her, (420, 90), (0, 0, 1919, 1030))
    assert y + 90 == her[3]
    assert x + 420 <= her[0] if side == "left" else x > her[2]


def test_the_bubble_keeps_off_the_player():
    QApplication.instance() or QApplication([])
    from dronedesk.ui.bubble import Bubble

    bubble = Bubble()
    area = QApplication.primaryScreen().availableGeometry()
    her = QRect(area.right() - 180, area.bottom() - 250, 170, 250)
    player = QRect(her.left() - 430, her.bottom() - 110, 420, 90)
    bubble.beside = lambda: player
    bubble.show_text("A long answer about something that did not work. " * 5, "error", her)
    assert not bubble.geometry().intersects(player) and area.contains(bubble.geometry())
    bubble.hide()
