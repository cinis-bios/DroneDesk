"""docs/IDEAS_PLAN.md Phase 4: the sway follows the animation settings (12), "what was that song?" (13)."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from dronedesk.commands.engine import Call, Engine
from dronedesk.config import MediaConfig, Settings
from dronedesk.media.history import MAX_PLAYED, MIN_PLAYED_S, PlayHistory
from dronedesk.tools import media as media_tools
from test_assistant import Resolver


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def played(history, clock, title, artist="", seconds=30.0, **kw):
    history.note(title, artist, **kw)
    clock.now += seconds
    history.tick()


# ---------------------------------------------------------------- 13. the history

def test_a_track_counts_once_it_has_played_a_while(tmp_path):
    clock = Clock()
    h = PlayHistory(tmp_path / "played.json", clock=clock)
    played(h, clock, "Skipped", seconds=MIN_PLAYED_S - 5)
    played(h, clock, "Kept", "Band")
    assert [p.title for p in h.recent()] == ["Kept"]
    played(h, clock, "Kept", "Band")  # paused and resumed: the same play
    assert len(h.recent()) == 1


def test_the_soundtrack_that_comes_with_her_is_never_written(tmp_path):
    clock = Clock()
    h = PlayHistory(tmp_path / "played.json", clock=clock)
    played(h, clock, "A song of hers", builtin=True)
    assert h.recent() == [] and not (tmp_path / "played.json").exists()


def test_twenty_newest_first_and_kept_between_runs(tmp_path):
    clock = Clock()
    h = PlayHistory(tmp_path / "played.json", clock=clock)
    for n in range(MAX_PLAYED + 5):
        played(h, clock, f"Song {n}")
    titles = [p.title for p in h.recent()]
    assert len(titles) == MAX_PLAYED and titles[0] == f"Song {MAX_PLAYED + 4}"
    again = PlayHistory(tmp_path / "played.json", clock=clock)
    assert [p.title for p in again.recent()] == titles


def test_with_memory_off_nothing_stays_on_disk(tmp_path):
    clock = Clock()
    keep = {"on": True}
    h = PlayHistory(tmp_path / "played.json", keep=lambda: keep["on"], clock=clock)
    played(h, clock, "One")
    assert (tmp_path / "played.json").exists()
    keep["on"] = False
    played(h, clock, "Two")
    assert not (tmp_path / "played.json").exists()
    assert PlayHistory(tmp_path / "played.json", keep=lambda: False).recent() == []


@pytest.fixture
def history(monkeypatch):
    clock = Clock()
    h = PlayHistory(None, clock=clock)
    monkeypatch.setattr(media_tools, "HISTORY", h)
    monkeypatch.setattr(media_tools, "PLAYER", None)
    return h, clock


def test_what_was_that_song(history):
    h, clock = history
    assert not media_tools.recent().ok
    played(h, clock, "Numb", "Linkin Park")
    played(h, clock, "Believer", "Imagine Dragons")
    result = media_tools.recent()
    clock_text = time.strftime("%H:%M", time.localtime(h.recent()[0].at))
    assert result.ok and result.say == f"До этого играла «Believer», Imagine Dragons (в {clock_text})."
    many = media_tools.recent(5)
    assert many.say == "Недавно играли: «Believer», Imagine Dragons; «Numb», Linkin Park."


def test_the_one_before_what_plays_now(history, monkeypatch):
    h, clock = history
    played(h, clock, "Numb")
    played(h, clock, "Believer")
    monkeypatch.setattr(media_tools, "PLAYER", SimpleNamespace(hub=SimpleNamespace(call=lambda f: f()),
                                                               window=SimpleNamespace(now_playing=lambda: ("Believer", "", ""))))
    assert "«Numb»" in media_tools.recent().say


def test_english():
    from dronedesk.i18n_en import translate_sentence as t

    assert t("До этого играла «Numb», Linkin Park (в 14:05).") == "Before that it was “Numb” by Linkin Park (at 14:05)."
    assert t("Я пока не помню, что играло.") == "I don't remember anything playing yet."


@pytest.mark.parametrize("phrase, params", [
    ("что это была за песня", {}),
    ("какая песня играла до этого", {}),
    ("что играло до этого", {}),
    ("как называлась прошлая песня", {}),
    ("последние песни", {"count": 5}),
    ("что играло сегодня", {"count": 5}),
])
def test_commands(phrase, params):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "media.recent" and outcome.params == params


def test_now_playing_is_still_now_playing():
    assert Engine(Resolver()).match("что сейчас играет").tool == "media.now_playing"
    assert Engine(Resolver()).match("что за песня").tool == "media.now_playing"


def test_english_commands():
    from dronedesk.commands import english

    assert english.to_russian("what was that song") == "что это была за песня"
    assert english.to_russian("recently played") == "последние песни"


@pytest.fixture
def window(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    from dronedesk.ui import player as player_ui

    monkeypatch.setattr(player_ui.MediaPlayer, "rescan", lambda self, initial=False: None)
    w = player_ui.MediaPlayer(MediaConfig(show_external=False), QWidget())
    yield w
    w.close()
    w.deleteLater()


def test_the_library_shows_recently_played_and_leads_back(window, tmp_path):
    clock = Clock()
    window.history = PlayHistory(None, clock=clock)
    song = tmp_path / "song.mp3"
    song.write_bytes(b"ID3")
    played(window.history, clock, "My song", "Me", where="local", path=str(song))
    played(window.history, clock, "From Spotify", "Them", where="Spotify")
    window._fill_library()
    first = window.library_list.item(0)
    assert first.text() == "Недавно играло"
    window._show_recent()
    rows = [window.library_list.item(i).text() for i in range(window.library_list.count())]
    assert rows == ["← Медиатека", "From Spotify", "My song"]
    window.library_list.item(1).data(0x0100)()  # another program's song: nothing happens
    window.library_list.item(0).data(0x0100)()
    QApplication.processEvents()
    assert window.library_list.item(0).text() == "Недавно играло"


# ---------------------------------------------------------------- 12. the sway

@pytest.mark.parametrize("animation, windows_on, expected", [
    ("full", True, 0.5), ("full", False, 0.2), ("reduced", True, 0.2), ("off", True, 0.0), ("enhanced", True, 0.5),
])
def test_the_sway_follows_the_animation_settings(monkeypatch, animation, windows_on, expected):
    from dronedesk.app import DroneDeskApp
    from dronedesk.tools import winapi

    monkeypatch.setattr(winapi, "animations_on", lambda: windows_on)
    settings = Settings()
    settings.ui.animation = animation
    settings.media.dance_intensity = 50
    assert DroneDeskApp._dance_strength(SimpleNamespace(settings=settings)) == pytest.approx(expected)


def test_windows_animation_switch_reads():
    from dronedesk.tools import winapi

    assert winapi.animations_on() in (True, False)


# ---------------------------------------------------------------- 11. mood lists

def _clicks(path, bpm, seconds=30, rate=22050, loud=0.6):
    import wave

    import numpy as np

    audio = np.zeros(int(seconds * rate))
    period = 60.0 / bpm
    n = int(0.03 * rate)
    for k in range(int(seconds / period)):
        start = int(k * period * rate)
        burst = np.random.default_rng(k).normal(0, 1, n) * np.exp(-np.arange(n) / (0.006 * rate))
        audio[start:start + n] += burst[: len(audio[start:start + n])]
    audio = audio / max(1e-9, np.abs(audio).max()) * loud
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((audio * 32767).astype(np.int16).tobytes())


@pytest.mark.parametrize("bpm", [75, 120, 165])
def test_tempo_is_measured(tmp_path, bpm):
    from dronedesk.media.moods import measure

    path = tmp_path / f"{bpm}.wav"
    _clicks(path, bpm)
    found = measure(str(path))
    assert found is not None and abs(found.tempo - bpm) < 3


def test_a_broken_file_is_skipped(tmp_path):
    from dronedesk.media.moods import measure

    path = tmp_path / "broken.mp3"
    path.write_bytes(b"not audio at all")
    assert measure(str(path)) is None


def _library(tmp_path):
    from dronedesk.media.library import Track

    tracks = []
    for i, (bpm, loud) in enumerate([(70, 0.2), (75, 0.25), (80, 0.2), (120, 0.5), (125, 0.5), (130, 0.5),
                                     (165, 0.9), (170, 0.9), (175, 0.95)]):
        path = tmp_path / f"song{i}.wav"
        _clicks(path, bpm, loud=loud)
        tracks.append(Track(str(path), f"Song {i} {bpm}"))
    return tracks


def test_calm_and_energetic_are_the_ends_of_the_library(tmp_path):
    import random

    from dronedesk.media.moods import MoodIndex

    tracks = _library(tmp_path)
    index = MoodIndex(tmp_path / "music_moods.json")
    index.run([t.path for t in tracks], pause=0)
    calm = {t.title for t in index.pick("calm", tracks, rng=random.Random(1))}
    energetic = {t.title for t in index.pick("energetic", tracks, rng=random.Random(1))}
    assert calm == {"Song 0 70", "Song 1 75", "Song 2 80"}
    assert energetic == {"Song 6 165", "Song 7 170", "Song 8 175"}


def test_each_file_is_measured_once_and_the_soundtrack_never_picked(tmp_path):
    from dronedesk.media.library import Track
    from dronedesk.media.moods import MoodIndex

    tracks = _library(tmp_path)
    calls = []

    def counting(path):
        from dronedesk.media.moods import measure

        calls.append(path)
        return measure(path)

    MoodIndex(tmp_path / "music_moods.json", counting).run([t.path for t in tracks], pause=0)
    again = MoodIndex(tmp_path / "music_moods.json", counting)
    again.run([t.path for t in tracks], pause=0)
    assert len(calls) == len(tracks)  # the second run measured nothing: the cache knew them all
    builtin = [Track(t.path, t.title, builtin=True) for t in tracks]
    assert again.pick("calm", builtin) == []


def test_too_few_songs_pick_nothing(tmp_path):
    from dronedesk.media.moods import MoodIndex

    tracks = _library(tmp_path)[:3]
    index = MoodIndex(None)
    index.run([t.path for t in tracks], pause=0)
    assert index.pick("calm", tracks) == []


@pytest.mark.parametrize("phrase, mood", [
    ("включи что-нибудь спокойное", "calm"),
    ("поставь спокойную музыку", "calm"),
    ("включи что-нибудь бодрое", "energetic"),
    ("поставь энергичную музыку", "energetic"),
    ("включи музыку для тренировки", "energetic"),
    ("включи что-нибудь для сна", "calm"),
    ("поставь медленную песню", "calm"),
    ("включи что-нибудь быстрое", "energetic"),
    ("давай быстрее", None),
    ("включи тихий режим", None),
    ("поставь тихую громкость", None),
    ("включи быстро блокнот", None),
])
def test_mood_commands(phrase, mood):
    outcome = Engine(Resolver()).match(phrase)
    if mood is None:
        assert not (isinstance(outcome, Call) and outcome.tool == "player.mood")
        return
    assert isinstance(outcome, Call) and outcome.tool == "player.mood" and outcome.params == {"mood": mood}


def test_mood_english():
    from dronedesk.commands import english

    assert english.to_russian("play something calm") == "включи что-нибудь спокойное"
    assert english.to_russian("play some upbeat music") == "включи что-нибудь энергичное"


def test_the_player_plays_a_mood_list(window, tmp_path):
    from dronedesk.media import library
    from dronedesk.media.moods import MoodIndex

    tracks = _library(tmp_path)
    window.albums = [library.Album("Mine", str(tmp_path), "", tracks)]
    window.moods = MoodIndex(None)
    window.moods.run([t.path for t in tracks], pause=0)
    count = window.play_mood("energetic")
    assert count == 3 and window.album is not None and window.album.name == "Энергичное"
    assert {t.title for t in window.album.tracks} == {"Song 6 165", "Song 7 170", "Song 8 175"}
