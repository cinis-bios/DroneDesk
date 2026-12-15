"""The words of a song: reading them, choosing the right recording, and asking nobody until the user wants it."""

import struct

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from dronedesk.media import lyrics
from dronedesk.media.lyrics import Lyrics, best, clean, near, online, parse


def test_lrc_times_repeats_offset_and_pauses():
    words = parse("[ar:Somebody]\n[offset:500]\n[00:02.00]one\n[00:10.50][00:04.00]two <00:05.00>again\n[00:06.00]\n")
    assert words.timed and words.lines == ((1.5, "one"), (3.5, "two again"), (5.5, ""), (10.0, "two again"))
    assert [words.at(t) for t in (0, 1.5, 4, 99)] == [-1, 0, 1, 3]


def test_plain_text_has_no_times():
    words = parse("\n\nfirst\r\n\r\nsecond\n\n")
    assert not words.timed and [t for _s, t in words.lines] == ["first", "", "second"]
    assert parse("") is None and parse("[00:01.00]\n[00:02.00]") is None


def _atom(kind, body):
    return struct.pack(">I", 8 + len(body)) + kind + body


def test_words_inside_the_file(tmp_path):
    data = _atom(b"data", b"\0\0\0\1\0\0\0\0" + "слова внутри".encode())
    song = tmp_path / "a.m4a"
    song.write_bytes(_atom(b"ftyp", b"M4A ") + _atom(b"moov", _atom(b"udta", _atom(b"meta", b"\0\0\0\0" + _atom(b"ilst", _atom(b"\xa9lyr", data))))))
    assert near(tmp_path, "a", "b", 10, str(song)).lines == ((-1.0, "слова внутри"),)
    body = b"\1eng" + "".encode("utf-16") + b"\0\0" + "hello\nthere".encode("utf-16")
    tag = b"USLT" + struct.pack(">I", len(body)) + b"\0\0" + body
    mp3 = tmp_path / "b.mp3"
    mp3.write_bytes(b"ID3\3\0\0" + bytes((0, 0, len(tag) >> 7, len(tag) & 127)) + tag)
    assert [t for _s, t in near(tmp_path, "b", "b", 10, str(mp3)).lines] == ["hello", "there"]
    (tmp_path / "b.lrc").write_text("[00:01.00]from the file beside it", encoding="utf-8")
    assert near(tmp_path, "b", "b", 10, str(mp3)).timed  # the user's own file comes first
    (tmp_path / "c.mp3").write_bytes(b"ID3\3\0\0\x7f\x7f\x7f\x7fgarbage")
    assert near(tmp_path, "c", "b", 10, str(tmp_path / "c.mp3")) is None


def test_titles_as_players_and_browsers_write_them():
    assert clean("Somebody - A Song (Official Video)", "") == ("A Song", "Somebody")
    assert clean("A Song (feat. Other)", "Somebody, Other") == ("A Song", "Somebody")
    assert clean("A Song", "Somebody - Topic") == ("A Song", "Somebody")


def test_the_right_recording_is_chosen():
    entry = lambda name, length, **k: {"trackName": name, "duration": length, **k}  # noqa: E731
    found = [entry("A Song", 200, syncedLyrics="live"), entry("Another Song", 100, syncedLyrics="other"), entry("A Song", 101, plainLyrics="plain"),
             entry("A song (feat. X)", 102, syncedLyrics="this"), entry("A Song", 100)]
    assert best(found, "A Song", 100)["syncedLyrics"] == "this"
    assert best(found, "Nothing like it", 100) is None


def test_it_is_told_the_title_and_the_artist_only_and_asked_once(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(lyrics, "_ask", lambda **words: asked.append(words) or [{"trackName": "A Song", "duration": 100, "syncedLyrics": "[00:01.00]la"}])
    assert online(tmp_path, "A Song", "Somebody", 100).timed
    assert asked == [{"track_name": "A Song", "artist_name": "Somebody"}]
    assert near(tmp_path, "A Song", "Somebody", 100) == Lyrics(((1.0, "la"),)) and len(asked) == 1
    assert online(tmp_path, "A Song", "", 100) is None and len(asked) == 1  # a title alone would find somebody else's


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    QApplication.instance() or QApplication([])
    from PySide6.QtWidgets import QWidget

    from dronedesk.config import MediaConfig
    from dronedesk.ui import player as ui

    monkeypatch.setattr(ui.MediaPlayer, "rescan", lambda self, initial=False: None)
    av = QWidget()
    w = ui.MediaPlayer(MediaConfig(show_external=False), av)
    yield w
    w.close_player()
    w.close()


def _until(done, seconds=3.0):
    import time

    end = time.time() + seconds
    while not done() and time.time() < end:
        QApplication.processEvents()
    assert done()


def test_the_player_asks_the_internet_only_when_told_to(window, monkeypatch):
    asked = []
    monkeypatch.setattr(lyrics, "_ask", lambda **words: asked.append(words) or [{"trackName": "A Song", "duration": 100, "syncedLyrics": "[00:01.00]la\n[00:05.00]lo"}])
    monkeypatch.setattr(window, "_song", lambda: ("A Song", "Somebody", 100.0, ""))
    window.cfg.lyrics_online = False
    window.set_mode("expanded")
    assert not window._lyrics_wanted  # the tab is closed: nothing is even looked for
    window.open_tab(3)
    _until(lambda: window.lyrics.button.isVisibleTo(window.lyrics))
    assert asked == []
    window.lyrics.button.click()
    _until(lambda: window.lyrics.words is not None)
    assert len(asked) == 1
    window.lyrics.set_second(5.2)
    assert window.lyrics.line == 1


def test_an_answer_about_another_song_is_not_shown(window):
    window._lyrics_wanted = ("B", "", 1.0, "", False)
    window._lyrics_came(("A", "", 1.0, "", False), Lyrics(((1.0, "la"),)), "")
    assert window.lyrics.words is None


def test_pressing_the_line_of_the_song_goes_there(window):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest

    window.set_mode("expanded")
    window.progress.setEnabled(True)
    went = []
    window._seek_to = went.append
    window.progress.sliderReleased.disconnect()
    window.progress.sliderReleased.connect(lambda: went.append(window.progress.value()))
    QTest.mouseClick(window.progress, Qt.LeftButton, pos=QPoint(window.progress.width() // 2, 10))
    assert went and abs(went[0] - 500) < 12
