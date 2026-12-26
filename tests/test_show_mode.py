"""The show's soundtrack in the player: its colours, the drones' words about their songs, the sung line, the whole screen."""

from __future__ import annotations

import json
import random
import time
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QWidget

from dronedesk import i18n
from dronedesk.config import MediaConfig, Settings
from dronedesk.hidden import SAME_SONG_S, SONG_GAP_S, Hidden
from dronedesk.media import library, lyrics
from dronedesk.media.theme import SHOW, accent_for
from dronedesk.voicelines import songs

TITLES = {songs.plain(t) for a in json.loads((library.OST_DIR / "ost.json").read_text(encoding="utf-8"))["albums"] for t in a["tracks"]}
WORDS = "[00:01.00]la\n[00:05.00]\n[00:07.00]lo"


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    QApplication.instance() or QApplication([])
    from dronedesk.ui import player as ui

    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: None)
    av = QWidget()
    w = ui.MediaPlayer(MediaConfig(show_external=False), av)
    yield w
    w.close_player()
    w.close()


def _ink(colour):
    from dronedesk.ui.dialogs import ink_of
    return ink_of(QColor(colour).name())  # the player darkens her colour for the grey panel


def _until(done, seconds=4.0):
    end = time.time() + seconds
    while not done() and time.time() < end:
        QApplication.processEvents()
    assert done()


def _player(position):
    """A player that stands at this millisecond."""
    from PySide6.QtMultimedia import QMediaPlayer

    return SimpleNamespace(position=position, duration=lambda: 100_000, stop=lambda: None, setSource=lambda _s: None,
                           playbackState=lambda: QMediaPlayer.PlayingState)


def _track(album="volume3", title="BITE ME", builtin=True):
    return library.Track(f"C:/ost/{album}/20.m4a", title, "Volume 3", builtin=builtin)


# ------------------------------------------------------------------ the look


def test_the_soundtrack_dresses_the_player_and_other_music_does_not(window):
    window.set_character("uzi", animate=False)
    own = QColor(accent_for("uzi"))
    for album, (first, _second) in SHOW.items():
        window.track = _track(album)
        window._dress(animate=False)
        assert window._accent == QColor(first) and window._wash.value == 1.0  # the show keeps its bright colours on the night panel
    window.set_character("n", animate=False)  # another drone does not change the album's colours
    assert window._accent == QColor(SHOW["volume3"][0])
    window.track = _track(builtin=False)
    window._refresh()
    _until(lambda: window._accent == QColor(_ink(accent_for("n"))) and window._wash.value == 0.0)
    window.track, window.cfg.show_look = _track(), False
    window._dress(animate=False)
    assert window._accent == QColor(_ink(accent_for("n"))) and own != window._accent


def test_a_new_song_of_the_show_comes_with_a_glitch_which_ends(window):
    window.set_mode("mini")
    window.track = _track(title="Nori")
    window._refresh()
    assert window.title.glitch.on and window.cover.glitch.on
    window.grab()  # it can be painted in the middle of it
    _until(lambda: not window.title.glitch.on and not window.cover.glitch.on)
    window.track = _track(title="Ordinary", builtin=False)
    window._refresh()
    assert not window.title.glitch.on


def test_no_glitch_without_movement(window):
    from dronedesk.ui import utility_motion

    window.set_mode("mini")
    for mode in ("off", "reduced"):
        utility_motion.configure(mode)
        try:
            window.track = _track(title=f"Song {mode}")
            window._refresh()
            assert not window.title.glitch.on
        finally:
            utility_motion.configure("full")


def _cover(*colours):
    from PySide6.QtGui import QImage

    image = QImage(40, 40, QImage.Format_RGB32)
    for x in range(40):
        for y in range(40):
            image.setPixelColor(x, y, QColor(colours[x * len(colours) // 40]))
    return image


def test_the_colours_of_any_cover():
    from dronedesk.media.theme import cover_colours

    QApplication.instance() or QApplication([])
    first, second = (QColor(c) for c in cover_colours(_cover("#0a3a20", "#0a3a20", "#601010")))
    assert 90 < first.hue() < 170 and (second.hue() < 20 or second.hue() > 340)
    assert first.lightness() > 90  # a dark cover still gives a colour that can be read on the dark player
    assert cover_colours(_cover("#000000", "#808080", "#ffffff")) is None


def test_another_programs_song_dresses_the_player_too(window, monkeypatch):
    from PySide6.QtCore import QBuffer, QByteArray

    from dronedesk.media import sessions

    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.WriteOnly)
    _cover("#103a80").save(buffer, "PNG")
    window.cfg.show_external = True
    window.set_mode("mini")
    window._on_sessions([sessions.SessionInfo("Spotify.exe", "Song", "Somebody", "", sessions.PLAYING, 5.0, 100.0, bytes(data))], "Spotify.exe")
    _until(lambda: window._look == "cover" and 190 < window._accent.hue() < 250)
    assert not window._spots and not window.title.glitch.on  # the snow and the glitch belong to the show
    assert window.motion.isActive()
    window._on_sessions([], "")
    _until(lambda: window._look == "" and window._accent == QColor(_ink(accent_for(window._character))))


def test_the_volume_slider_moves_the_program_that_is_shown(window, monkeypatch):
    from dronedesk.media import sessions

    moved = []
    monkeypatch.setattr(sessions, "app_volume", lambda app, value=None: moved.append((app, value)) or (40 if value is None else value))
    window.cfg.show_external, own = True, window.cfg.volume
    window._on_sessions([sessions.SessionInfo("Spotify.exe", "Song", "Somebody", "", sessions.PLAYING, 5.0, 100.0)], "Spotify.exe")
    window._app_volume["Spotify.exe"] = 40
    window._show_volume()
    assert window.vol.value() == 40
    window.vol.setValue(55)
    _until(lambda: ("Spotify.exe", 55) in moved)
    assert window.cfg.volume == own  # the player's own volume is another thing
    window._on_sessions([], "")
    assert window.vol.value() == own


def test_the_place_in_another_programs_song_is_counted_from_when_it_was_told():
    import datetime as dt

    from dronedesk.media.sessions import _since

    now = dt.datetime(2026, 12, 12, 12, 0, 30, tzinfo=dt.timezone.utc)
    assert _since(now - dt.timedelta(seconds=30), now) == 30.0
    assert _since(dt.datetime(1601, 1, 1, tzinfo=dt.timezone.utc), now) == 0.0  # never told
    assert _since(None, now) == 0.0


# ------------------------------------------------------------------ what the drones say


def _hidden(drone, clock, **ui):
    settings = SimpleNamespace(ui=SimpleNamespace(easter_eggs=True, egg_mode="minimal", **ui), media=MediaConfig())
    return Hidden(settings, SimpleNamespace(character_id=drone, lines={}), clock=lambda: clock[0], rng=random.Random(1)), settings


def test_every_song_they_speak_of_exists():
    for drone, about in songs.SONGS.items():
        assert set(about) <= TITLES, (drone, set(about) - TITLES)
        for title in about:
            move, ru = songs.said_about(drone, title)
            _move, en = songs.said_about(drone, title, "en")
            assert move and ru and len(ru) == len(en)
            assert not any("\u0400" <= c <= "\u04ff" for c in "".join(en)), title


def test_a_remark_now_and_then_also_in_the_minimal_mode():
    clock = [1000.0]
    h, settings = _hidden("uzi", clock)
    title = "Uzi Doesn\u2019t Read The Assignment"
    first = h.song(title)
    assert first is not None and first.voice is False and first.react
    assert h.song("Nori") is None  # not two in a row
    clock[0] += SONG_GAP_S + 1
    assert h.song(title) is None and h.song("Nori") is not None  # the same one only much later
    clock[0] += SAME_SONG_S + 1
    assert h.song(title).text != first.text
    clock[0] += SAME_SONG_S + 1
    assert h.song("Gin Rummy") is None  # nothing to her
    settings.media.song_remarks = False
    assert h.song(title) is None
    settings.media.song_remarks, settings.ui.easter_eggs = True, False
    assert h.song(title) is None


def test_the_drones_own_songs():
    for drone, title in (("uzi", "Uzi Doesn\u2019t Read The Assignment"), ("j", "Eldritch J XD"), ("cyn", "Absolute Solver"),
                         ("n", "N: Disassembly Drones' Leader"), ("v", "V and J Seem Nice")):
        assert _hidden(drone, [0.0])[0].song(title) is not None


def test_a_song_is_told_once_and_only_after_it_has_played_a_little(window, monkeypatch):
    told = []
    window.song_started.connect(told.append)
    window.track = _track()
    at = [500]
    monkeypatch.setattr(window, "local_playing", lambda: True)
    window.player = _player(lambda: at[0])
    window._on_tick()
    assert told == []
    at[0] = 3000
    window._on_tick()
    window._on_tick()
    assert told == [window.track]
    window.track = _track(title="Mine", builtin=False)
    window._on_tick()
    assert len(told) == 1


def test_the_remark_waits_until_she_is_free_and_is_only_text(monkeypatch):
    from dronedesk import app as app_module
    from dronedesk.hidden import Beat

    later, shown, moves, free = [], [], [], [False]
    monkeypatch.setattr(app_module, "QTimer", SimpleNamespace(singleShot=lambda _ms, _at, again: later.append(again)))
    track = _track()
    me = SimpleNamespace(
        player=SimpleNamespace(track=track, local_playing=lambda: True),
        assistant=SimpleNamespace(at_rest=lambda: free[0], calibration=None, hidden=SimpleNamespace(song=lambda title: Beat(title, "wiggle", voice=False))),
        avatar=SimpleNamespace(react=moves.append), _on_bubble=lambda text, kind: shown.append(text))
    me._about_song = lambda *a: APP._about_song(me, *a)
    APP = next(c for c in vars(app_module).values() if isinstance(c, type) and "_about_song" in vars(c))
    me._about_song(track)
    assert len(later) == 1 and not shown
    free[0] = True
    later.pop()()
    assert shown == ["BITE ME"] and moves == ["wiggle"]
    me.player.track = _track(title="Another")
    me._about_song(track)  # another song plays by now
    assert len(shown) == 1 and not later


# ------------------------------------------------------------------ the words


def test_the_small_player_shows_the_line_and_only_while_there_are_words(window, monkeypatch):
    monkeypatch.setattr(lyrics, "_ask", lambda **words: [{"trackName": words.get("track_name"), "duration": 100,
                                                         "syncedLyrics": WORDS if words.get("track_name") == "Sung" else ""}])
    song = ["Sung"]
    monkeypatch.setattr(window, "_song", lambda: (song[0], "Somebody", 100.0, ""))
    monkeypatch.setattr(window, "_asks_alone", lambda: True)
    window.set_mode("mini")
    low = window.height()
    _until(lambda: window.sung.isVisible())
    assert window.height() >= low + 25
    window.player = _player(lambda: 7200)
    window._tell_lyrics()
    assert window.sung.text == "lo"
    song[0] = "Silent"
    window._want_lyrics()
    assert window.sung.text == ""  # never the words of the song before
    _until(lambda: not window.sung.isVisible())
    assert window.height() < low + 20


def test_the_lyrics_button_goes_there_and_back(window):
    window.set_mode("mini")
    window.b_lyrics.click()
    assert window.mode == "expanded" and window.lists.currentWidget() is window.lyrics and window.b_lyrics.active
    window.b_lyrics.click()
    assert window.mode == "mini"
    window.b_list.click()
    assert window.mode == "expanded" and window.lists.currentIndex() == 0 and not window.b_lyrics.active
    window.b_lyrics.click()
    window.b_lyrics.click()
    assert window.mode == "expanded" and window.lists.currentIndex() == 0


def test_the_whole_screen_shows_the_same_and_closes(window, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from dronedesk.ui.player_parts import Karaoke

    # not over the developer's real screen: it would also take the focus from the tests that come after
    monkeypatch.setattr(Karaoke, "showFullScreen", lambda self: (self.setAttribute(Qt.WA_DontShowOnScreen), QWidget.show(self)))
    monkeypatch.setattr(Karaoke, "activateWindow", lambda self: None)

    window.set_mode("mini")
    key = ("A", "B", 100.0, "", True)
    window._song = lambda: key[:4]
    window._asks_alone = lambda: True
    window._lyrics_wanted = key
    window._lyrics_came(key, lyrics.parse(WORDS), "")
    window.open_karaoke()
    k = window.karaoke
    assert not window.isVisible()  # one player at a time
    assert k.lyrics.words is window.lyrics.words and k.lyrics.size_ > window.lyrics.size_
    window.player = _player(lambda: 1200)
    window._tell_lyrics()
    assert k.lyrics.line == 0
    QTest.keyClick(k, Qt.Key_Escape)
    assert window.karaoke is None and window.isVisible() and window.mode == "mini"


def test_a_wish_about_the_small_player_closes_the_big_one(window, monkeypatch):
    from PySide6.QtCore import Qt

    from dronedesk.ui.player_parts import Karaoke

    monkeypatch.setattr(Karaoke, "showFullScreen", lambda self: (self.setAttribute(Qt.WA_DontShowOnScreen), QWidget.show(self)))
    monkeypatch.setattr(Karaoke, "activateWindow", lambda self: None)
    window.set_mode("mini")
    window.open_karaoke()
    window.show_player()  # "play the album" by voice: it stays
    assert window.karaoke is not None and not window.isVisible()
    window.set_mode("collapsed")
    assert window.karaoke is None and window.isVisible() and window.mode == "collapsed"


def test_the_lines_climb_one_after_another(window):
    window.set_mode("mini")
    window.open_tab(3)
    window.set_mode("expanded")
    view = window.lyrics
    view.show_words(lyrics.parse("\n".join(f"[00:{i:02d}.00]line {i}" for i in range(30))))
    view.set_second(12.5)
    view.climb.animation.pause()
    view.climb.value = 0.3
    assert view._at(view.line) > view._at(view.line + 1) > view._at(view.line + 3)
    view.climb.snap(1.0)
    assert view._at(view.line) == view._at(view.line + 3) == view.way.value


def test_a_browser_video_is_not_looked_up_alone(window, monkeypatch):
    from dronedesk.media import sessions

    ext = [sessions.SessionInfo("chrome.exe", "Some video", "Somebody", duration=100.0)]
    monkeypatch.setattr(window, "_showing_local", lambda: False)
    monkeypatch.setattr(window, "_chosen_external", lambda: ext[0])
    assert not window._asks_alone()
    ext[0] = sessions.SessionInfo("Spotify.exe", "Song", "Somebody", duration=100.0)
    assert window._asks_alone()
    window.cfg.lyrics_online = False
    assert not window._asks_alone()


def test_the_soundtracks_words_are_fetched_once_and_the_unknown_are_remembered(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(lyrics, "seconds", lambda path: 100.0)
    monkeypatch.setattr(lyrics, "_ask", lambda **words: asked.append(words) or (
        [{"trackName": "One", "duration": 100, "syncedLyrics": WORDS}] if words.get("track_name") == "One" else []))
    both = [("One", "X", "1.m4a"), ("Two", "X", "2.m4a")]
    assert lyrics.fetch(tmp_path, both, pause=0) == 1
    times = len(asked)
    assert lyrics.fetch(tmp_path, both, pause=0) == 0 and len(asked) == times
    assert lyrics.near(tmp_path, "One", "X", 100.0).timed and lyrics.near(tmp_path, "Two", "X", 100.0) is None
    assert lyrics.online(tmp_path, "Two", "X", 100.0) is None and len(asked) == times
    lyrics.online(tmp_path, "Two", "X", 100.0, again=True)  # the button does ask again
    assert len(asked) > times

    def broken(**_words):
        raise OSError

    monkeypatch.setattr(lyrics, "_ask", broken)
    assert lyrics.fetch(tmp_path, [("Three", "X", "3.m4a"), ("Four", "X", "4.m4a")], pause=0) == 0


def test_six_songs_have_words_and_their_length_is_read():
    sung = [t for a in library.builtin_albums() for t in a.tracks if t.words]
    if not sung:
        pytest.skip("the soundtrack's files are not installed")
    assert len(sung) == 6 and all(30 < lyrics.seconds(t.path) < 900 for t in sung)


def test_the_search_is_switched_on_once_for_an_old_settings_file():
    assert Settings._from_dict({"media": {"lyrics_online": False}}).media.lyrics_online
    assert Settings._from_dict({"version": 1, "media": {"lyrics_online": False}}).version == 2
    assert not Settings._from_dict({"version": 2, "media": {"lyrics_online": False}}).media.lyrics_online


def teardown_module():
    i18n.set_language("ru")


def test_the_show_turns_the_player_dark_and_other_music_keeps_the_grey(window):
    from dronedesk.ui.player_parts import grey

    window.set_character("uzi", animate=False)
    window.track = _track("pilot")
    window._dress(animate=False)
    assert grey("BG").lightness() < 60  # night
    window.track = _track(builtin=False)
    window._dress(animate=False)
    assert grey("BG").lightness() > 150  # the grey windows of the rest of the program
