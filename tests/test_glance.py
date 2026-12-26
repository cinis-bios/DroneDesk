"""docs/IDEAS_PLAN.md item 10: reacts to what's on screen, from window titles only, rarely, never at night (but the night's
own line), not in quiet or focus mode, and the title is never kept."""

from __future__ import annotations

import pytest

from dronedesk.glance import kind_of
from dronedesk.voicelines import lines_for
from test_hidden_events import director
from test_productivity_acceptance import world  # noqa: F401 - the fixture

DRONES = ("uzi", "n", "v", "j", "cyn")


@pytest.mark.parametrize("title, kind", [
    ("Minecraft 1.20.1", "game"),
    ("Counter-Strike 2", "game"),
    ("Minecraft wiki - Google Chrome", ""),  # a page about a game
    ("Lo-fi beats - YouTube - Google Chrome", "video"),
    ("Котики — YouTube — Mozilla Firefox", "video"),
    ("YouTube - Google Chrome", ""),  # the home page, nothing playing
    ("Stranger Things | Netflix", "video"),
    ("film.mkv - VLC media player", "video"),
    ("Rust documentation", ""),
    ("Документ1 - Word", ""),
    ("", ""),
])
def test_kind_of(title, kind):
    assert kind_of(title) == kind


@pytest.mark.parametrize("drone", DRONES)
@pytest.mark.parametrize("lang", ["ru", "en"])
def test_every_drone_has_both_glance_lines(drone, lang):
    lines = lines_for(drone, lang)
    assert len(lines["glance@game"]) >= 2 and len(lines["glance@video"]) >= 2


def test_a_game_then_rarely(monkeypatch):
    h, clock, _r, _local = director("uzi")
    line = h.glance("game")
    assert line in lines_for("uzi")["glance@game"]
    assert h.glance("video") == ""  # within 45 minutes: nothing more
    clock.now += 2701
    assert h.glance("video") in lines_for("uzi")["glance@video"]
    clock.now += 2701
    assert h.glance("game") == ""  # the same kind within three hours
    clock.now += 3 * 3600
    assert h.glance("game")


@pytest.mark.parametrize("ui", [{"easter_eggs": False}, {"egg_mode": "minimal"}])
def test_the_gate_keeps_it_away(ui):
    h, *_ = director("uzi", **ui)
    assert h.glance("game") == ""


def test_not_at_night_but_the_late_line_once(monkeypatch):
    h, clock, _r, local = director("n", hour=3)
    assert h.glance("video") == ""
    late = h.glance("late")
    assert late in lines_for("n")["night_first"]
    assert h.glance("late") == ""  # once a night
    local["now"] = local["now"].replace(hour=14)
    assert h.glance("late") == ""  # only between 2 and 5


def test_the_late_line_and_the_night_tail_are_one_and_the_same(monkeypatch):
    h, clock, _r, local = director("v", hour=3)
    assert h.glance("late")
    tail = h.after("system.time", {}, True, "Три часа ночи.", "Три часа ночи.")
    assert tail == "Три часа ночи."  # the night's own line was already said


def _front(monkeypatch, title):
    from dronedesk.tools import winapi

    monkeypatch.setattr(winapi, "front_window", lambda: 7)
    monkeypatch.setattr(winapi, "title", lambda hwnd: title["now"])


def test_she_remarks_once_when_a_game_comes_to_the_front(world, monkeypatch):
    w = world
    a = w.assistant
    w.settings.ui.idle_remarks = True
    title = {"now": "Документ1 - Word"}
    _front(monkeypatch, title)
    monkeypatch.setattr(a.hidden, "night", lambda hour=None: False)
    monkeypatch.setattr(a, "_presence", lambda: (5.0, False))
    a._glance_tick(w.clock.now)
    assert not [b for b in w.ui.bubbles if b[1] in lines_for(a.character.id)["glance@game"]]
    title["now"] = "Minecraft 1.20.1"
    a._glance_tick(w.clock.now + 10)
    said = [b for b in w.ui.bubbles if b[1] in lines_for(a.character.id)["glance@game"]]
    assert len(said) == 1
    a._glance_tick(w.clock.now + 20)
    assert len([b for b in w.ui.bubbles if b[1] in lines_for(a.character.id)["glance@game"]]) == 1
    assert "Minecraft" not in repr(vars(a))  # the title itself is not kept


@pytest.mark.parametrize("how", ["quiet", "focus", "remarks_off"])
def test_nothing_in_quiet_focus_or_with_remarks_off(world, monkeypatch, how):
    w = world
    a = w.assistant
    w.settings.ui.idle_remarks = how != "remarks_off"
    if how == "quiet":
        w.settings.voice.quiet = True
    if how == "focus":
        w.registry.focus.start(50)
    _front(monkeypatch, {"now": "Minecraft 1.20.1"})
    monkeypatch.setattr(a.hidden, "night", lambda hour=None: False)
    before = list(w.ui.bubbles)
    a._glance_tick(w.clock.now)
    assert w.ui.bubbles == before
