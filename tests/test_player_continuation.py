"""Voice-library handoff: real handlers and the English deterministic path, without audio devices."""

from types import SimpleNamespace
import threading

import pytest

from dronedesk import i18n
from dronedesk.commands.engine import Call, Engine
from dronedesk.media.library import Album, Track
from dronedesk.tools import media
from dronedesk.tools.base import Registry
from test_commands import FakeResolver


@pytest.mark.parametrize("phrase,tool,params", [
    ("show my albums", "player.albums", {}),
    ("what albums do I have", "player.albums", {}),
    ("play album Murder Drones", "player.album", {"query": "murder drones"}),
    ("play Volume two", "player.album", {"query": "volume 2"}),
    ("play my music", "player.album", {"query": ""}),
    ("play my song Knife Dance", "player.track", {"query": "knife dance"}),
    ("play Eternal Dream from my files", "player.track", {"query": "eternal dream"}),
    ("show the player", "player.view", {"mode": "show"}),
    ("hide the player", "player.view", {"mode": "hidden"}),
    ("minimize the player", "player.view", {"mode": "collapsed"}),
    ("show my playlist", "player.view", {"mode": "expanded"}),
    ("shuffle", "player.shuffle", {"on": True}),
    ("disable shuffle", "player.shuffle", {"on": False}),
    ("repeat one", "player.repeat", {"mode": "one"}),
    ("repeat all", "player.repeat", {"mode": "all"}),
    ("repeat off", "player.repeat", {"mode": "off"}),
    ("search youtube for Imagine Dragons", "web.youtube", {"query": "imagine dragons"}),
    ("pause", "media.pause", {}),
])
def test_english_player_routes(phrase, tool, params):
    i18n.set_language("en")
    outcome = Engine(FakeResolver()).match(phrase)
    assert isinstance(outcome, Call)
    assert (outcome.tool, outcome.params) == (tool, params)


@pytest.fixture
def library_player(monkeypatch):
    ready = threading.Event()
    ready.set()
    albums = [Album("Volume 2", "music/2", "AJ", [Track("a.mp3", "Knife Dance"), Track("b.mp3", "Eternal Dream")])]
    calls = []
    window = SimpleNamespace(albums=albums, library_ready=ready,
                             play_album=lambda album, index=0: calls.append((album, index)),
                             show_player=lambda: calls.append("show"))
    monkeypatch.setattr(media, "PLAYER", SimpleNamespace(window=window, hub=SimpleNamespace(call=lambda fn: fn())))
    return window, calls


def test_registered_song_tool_loads_its_album_at_the_right_index(library_player):
    window, calls = library_player
    registry = Registry()
    media.register(registry)
    result = registry.execute("player.track", {"query": "Eternal Dream"})
    assert result.ok
    assert calls == [(window.albums[0], 1), "show"]
    assert "Eternal Dream" in result.say


def test_unknown_song_does_not_change_playback(library_player):
    _, calls = library_player
    assert not media.play_track("absent song").ok
    assert calls == []


def test_album_listing_and_empty_library(library_player):
    window, calls = library_player
    result = media.list_albums()
    assert result.ok and result.data == {"albums": ["AJ — Volume 2"]}
    assert calls == []
    window.albums.clear()
    assert not media.list_albums().ok


def test_reading_library_does_not_play_or_report_empty(library_player):
    window, calls = library_player
    window.library_ready = SimpleNamespace(wait=lambda timeout: False)
    for result in (media.play_track("Knife Dance"), media.list_albums()):
        assert not result.ok and "читаю папки" in result.say
    assert calls == []


def test_song_query_passes_registry_validation(library_player):
    _, calls = library_player
    registry = Registry()
    media.register(registry)
    assert not registry.execute("player.track", {"query": "x" * 121}).ok
    assert not registry.execute("player.track", {"query": "Knife Dance", "shell": "anything"}).ok
    assert calls == []
