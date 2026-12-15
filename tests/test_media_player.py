"""The media player's logic without Qt or Windows: library, play order, source choice, beat, themes, phrases, routing."""

import random
import threading
from types import SimpleNamespace

import pytest

from dronedesk.commands.engine import Call, Engine
from dronedesk.media import library, sessions
from dronedesk.media.beat import BeatDetector
from dronedesk.media.queue import PlayQueue
from dronedesk.media.theme import accent_for
from dronedesk.tools import media as media_tools

from test_commands import FakeResolver


# ------------------------------------------------------------------ library

@pytest.fixture
def music(tmp_path):
    root = tmp_path / "Media"
    for vol, names in (("Volume 1", ["01 - Disassembly Required.mp3", "02 - Murder Drones.flac", "cover.jpg"]),
                       ("Volume 2", ["2 Solver Uprising.ogg", "1 Bite Me.wav", "notes.txt"]),
                       ("Volume 10", ["track.mp3"])):
        folder = root / "AJ DiSpirito" / vol
        folder.mkdir(parents=True)
        for n in names:
            (folder / n).write_bytes(b"x")
    (root / "Clips").mkdir()
    (root / "Clips" / "trailer.mkv").write_bytes(b"x")
    return root


def test_scan_reads_folders_as_albums(music):
    albums = library.scan([str(music)])
    names = [a.name for a in albums]
    assert names.index("Volume 2") < names.index("Volume 10")  # natural order
    v1 = next(a for a in albums if a.name == "Volume 1")
    assert v1.artist == "AJ DiSpirito" and v1.label == "AJ DiSpirito — Volume 1"
    assert [t.title for t in v1.tracks] == ["Disassembly Required", "Murder Drones"]
    assert v1.cover.endswith("cover.jpg")
    v2 = next(a for a in albums if a.name == "Volume 2")
    assert [t.title for t in v2.tracks] == ["Bite Me", "Solver Uprising"]  # by track number
    clips = next(a for a in albums if a.name == "Clips")
    assert clips.tracks[0].video


def test_scan_without_video_and_missing_folder(music, tmp_path):
    albums = library.scan([str(music), str(tmp_path / "nope")], include_video=False)
    assert all(not t.video for a in albums for t in a.tracks)
    assert "Clips" not in [a.name for a in albums]


@pytest.mark.parametrize("spoken,n", [("первый волюм", 1), ("волюм 2", 2), ("volume three", 3), ("второй том", 2),
                                      ("волюм номер один", 1), ("десятый", None), ("первую часть", 1)])
def test_volume_number(spoken, n):
    assert library.volume_number(spoken) == n


def test_find_album(music):
    albums = library.scan([str(music)])
    assert library.find_album(albums, "первый волюм").name == "Volume 1"
    assert library.find_album(albums, "волюм 10").name == "Volume 10"
    assert library.find_album(albums, "clips").name == "Clips"
    assert library.find_album(albums, "пятый волюм") is None
    assert library.find_album(albums, "что-то другое") is None


# -------------------------------------------------------------------- queue

def test_queue_order_and_repeat():
    q = PlayQueue(3)
    assert [q.current, q.next(), q.next()] == [0, 1, 2]
    assert q.next(auto=True) is None  # the album ended
    q.repeat = "all"
    assert q.next(auto=True) == 0
    q.repeat = "one"
    assert q.next(auto=True) == 0 and q.next() == 1  # a button press still moves on
    assert q.previous() == 0


def test_queue_shuffle_keeps_current_and_covers_all():
    q = PlayQueue(10, rng=random.Random(4))
    q.jump(6)
    q.set_shuffle(True)
    assert q.current == 6 and sorted(q.order) == list(range(10))
    q.set_shuffle(False)
    assert q.current == 6 and q.order == list(range(10))
    assert q.cycle_repeat() == "all" and q.cycle_repeat() == "one" and q.cycle_repeat() == "off"


# ----------------------------------------------------------- source choice

def S(app, status="paused", title="t"):
    return sessions.SessionInfo(app, title=title, status=status)


YM = "ru.yandex.desktop.music"
SP = "Spotify.exe"
CH = "Chrome"


def test_choose_priority():
    found = [S(CH, "paused"), S(YM, "playing"), S(SP, "paused")]
    assert sessions.choose(found).app_id == YM  # the one that plays
    assert sessions.choose(found, explicit="spotify").app_id == SP  # the user's choice wins
    assert sessions.choose([S(CH), S(SP)], last=SP, current=CH).app_id == SP  # then the last used
    assert sessions.choose([S(CH), S(SP)], current=CH).app_id == CH  # then Windows' current
    assert sessions.choose([]) is None


def test_pause_bug_case_paused_tab_is_current():
    """The old bug: a paused browser tab is Windows' current session while Yandex Music plays."""
    assert sessions.choose([S(CH, "paused"), S(YM, "playing")], current=CH).app_id == YM


def test_source_names():
    assert S(YM).source == "yandex" and S(YM).name == "Яндекс Музыка"
    assert sessions.matches(S("MSEdge"), "browser") and not sessions.matches(S(SP), "browser")


# ------------------------------------------------------------- beat, theme

def test_beat_detector():
    b = BeatDetector()
    t = 0.0
    beats = 0
    for i in range(200):
        t += 0.05
        loud = 0.2 if i % 10 == 0 else 0.01
        beats += b.feed(loud, t)
    assert 15 <= beats <= 20
    assert b.pulse(b.last_beat) == 1.0 and b.pulse(b.last_beat + 1) == 0.0


def test_accents():
    assert accent_for("uzi") != accent_for("n")
    assert accent_for("nori", "#123456") == "#123456"
    assert accent_for("nori", "bad") == accent_for("nori")
    assert accent_for("unknown")


# ------------------------------------------------------------------ phrases

@pytest.fixture
def engine():
    return Engine(FakeResolver())


@pytest.mark.parametrize("phrase,tool,args", [
    ("включи первый волюм", "player.album", {"query": "первый волюм"}),
    ("включи второй волюм", "player.album", {"query": "второй волюм"}),
    ("поставь волюм 3", "player.album", {"query": "волюм 3"}),
    ("включи альбом murder drones", "player.album", {"query": "murder drones"}),
    ("включи мою музыку", "player.album", {"query": ""}),
    ("включи музыку с компьютера", "player.album", {"query": ""}),
    ("покажи плеер", "player.view", {"mode": "show"}),
    ("скрой плеер", "player.view", {"mode": "hidden"}),
    ("сверни плеер", "player.view", {"mode": "collapsed"}),
    ("покажи плейлист", "player.view", {"mode": "expanded"}),
    ("включи музыку из яндекса", "player.source", {"source": "yandex"}),
    ("включи музыку из яндекс музыки", "player.source", {"source": "yandex"}),
    ("включи музыку из спотифая", "player.source", {"source": "spotify"}),
    ("перемешай", "player.shuffle", {"on": True}),
    ("повтори эту песню", "player.repeat", {"mode": "one"}),
    ("выключи повтор", "player.repeat", {"mode": "off"}),
])
def test_player_phrases(engine, phrase, tool, args):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    assert (outcome.tool, outcome.params) == (tool, args)


@pytest.mark.parametrize("phrase,tool", [
    ("следующая песня", "media.next"), ("пауза", "media.pause"), ("что сейчас играет", "media.now_playing"),
    ("продолжи", "media.play"), ("включи музыку", "media.play"), ("сделай громче", None),
])
def test_media_phrases_still_route(engine, phrase, tool):
    outcome = engine.match(phrase)
    if tool is None:
        assert not (isinstance(outcome, Call) and outcome.tool.startswith("player."))
    else:
        assert isinstance(outcome, Call) and outcome.tool == tool


# ------------------------------------------------------------------ routing

class FakeWindow:
    def __init__(self, owns=True):
        self.owns = owns
        self.calls = []
        self.cfg = SimpleNamespace(source="auto")
        self.library_ready = threading.Event()
        self.library_ready.set()
        self.albums = [library.Album("Volume 1", "f", "AJ", [library.Track("a.mp3", "A")])]

    def owns_control(self):
        return self.owns

    def __getattr__(self, name):
        def record(*a, **k):
            self.calls.append(name)
            return {"play": True, "play_library": True, "now_playing": ("Bite Me", "AJ DiSpirito", "мои файлы"),
                    "seek": 30.0, "find_album": self.albums[0] if a and "1" in str(a[0]) or "первый" in str(a) else None}.get(name)
        return record


class FakeHub:
    def call(self, fn, timeout=6.0):
        return fn()


@pytest.fixture
def player(monkeypatch):
    window = FakeWindow()
    monkeypatch.setattr(media_tools, "PLAYER", SimpleNamespace(hub=FakeHub(), window=window))
    monkeypatch.setattr(media_tools, "_run", lambda coro: pytest.fail("touched Windows media sessions"))
    return window


def test_local_player_takes_media_commands(player):
    assert media_tools.pause().ok and media_tools.next_track().ok and media_tools.play().ok
    assert player.calls == ["pause", "next", "play"]
    r = media_tools.now_playing()
    assert r.ok and "Bite Me" in r.say


def test_album_by_voice(player):
    r = media_tools.play_album("первый волюм")
    assert r.ok and "Volume 1" in r.say and "play_album" in player.calls and "show_player" in player.calls
    assert not media_tools.play_album("пятый волюм").ok


def test_external_when_local_does_not_own(player, monkeypatch):
    player.owns = False
    seen = []
    monkeypatch.setattr(media_tools, "_run", lambda coro: (coro.close(), seen.append(1), True)[2])
    assert media_tools.pause().ok and seen == [1] and "pause" not in player.calls


def test_no_player(monkeypatch):
    monkeypatch.setattr(media_tools, "PLAYER", None)
    assert not media_tools.player_view("show").ok


# ------------------------------------------------------------------ albums and songs by voice (DroneDesk 2.0, phase 3)

def _two_albums():
    from dronedesk.media.library import Album, Track

    one = Album("Volume 1", "x/1", "AJ DiSpirito", [Track("a.mp3", "Disassembly Required"), Track("b.mp3", "Eternal Dream")])
    two = Album("Volume 2", "x/2", "AJ DiSpirito", [Track("c.mp3", "Knife Dance"), Track("d.mp3", "Eternal Dream Reprise")])
    return [one, two]


def test_a_song_is_found_by_all_the_words_said_and_never_guessed():
    from dronedesk.media.library import find_track

    albums = _two_albums()
    album, index = find_track(albums, "knife dance")
    assert (album.name, album.tracks[index].title) == ("Volume 2", "Knife Dance")
    album, index = find_track(albums, "eternal dream")  # two titles hold both words: the one with nothing else in it
    assert album.tracks[index].title == "Eternal Dream"
    assert find_track(albums, "thunder") is None and find_track(albums, "knife fight") is None
    assert find_track(albums, "песню") is None


def test_the_phrases_for_albums_and_own_songs():
    from dronedesk.commands.engine import Call, Engine

    class Nothing:
        def resolve(self, name):
            return None

        def has_alias(self, name):
            return False

    engine = Engine(Nothing())
    for phrase in ("какие у меня альбомы", "покажи мои альбомы", "список альбомов", "какие альбомы есть"):
        assert engine.match(phrase) == Call("player.albums", {}, "player.albums"), phrase
    assert engine.match("включи мою песню knife dance") == Call("player.track", {"query": "knife dance"}, "player.track")
    assert engine.match("поставь eternal dream из моих") == Call("player.track", {"query": "eternal dream"}, "player.track")
    assert engine.match("включи мою музыку").tool == "player.album"  # as before
