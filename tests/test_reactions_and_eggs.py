"""Reactions to events, eyes that follow the mouse, night, the click count, and the easter eggs.

Offscreen, on the synthetic desk figure of test_avatar_desk; time, hour and mouse are patched.
"""

import os

import numpy as np
import pytest
from PySide6.QtCore import QPoint

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dronedesk.ui.avatar as module  # noqa: E402
from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.characters import BY_ID, ROSTER  # noqa: E402
from dronedesk.commands.engine import Call, Engine  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.eggs import EGGS, KEYS, egg_line  # noqa: E402
from dronedesk.timers import TimerBook  # noqa: E402
from dronedesk.tools import build_registry  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402
from test_avatar_desk import alpha_of, desk_avatar, grab, qt  # noqa: E402,F401  (fixtures)


@pytest.fixture
def clock(monkeypatch):
    t = [100.0]
    monkeypatch.setattr(module, "_now", lambda: t[0])
    return t


def pixels(a):
    image = grab(a)  # kept alive: the buffer belongs to it
    return bytes(image.constBits())


def test_a_timer_makes_her_hop_and_it_ends(desk_avatar, clock):
    desk_avatar.set_state(State.WAITING)  # asleep she only breathes
    desk_avatar.set_animation("full")
    desk_avatar.react("timer")
    clock[0] += 0.17  # near the top of a hop
    hopping = pixels(desk_avatar)
    desk_avatar._react = ("", 0.0, 0.0)
    assert hopping != pixels(desk_avatar)  # the same moment without the reaction looks different
    clock[0] += 5
    desk_avatar.react("timer")
    clock[0] += 5  # over
    after = pixels(desk_avatar)
    desk_avatar._react = ("", 0.0, 0.0)
    assert after == pixels(desk_avatar)


@pytest.mark.parametrize("kind", ["timer", "alarm", "charge", "click", "land", "annoyed", "nonsense"])
def test_every_reaction_draws_and_ends(desk_avatar, clock, kind):
    desk_avatar.set_animation("full")
    desk_avatar.react(kind)
    for step in range(12):
        clock[0] += 0.2
        grab(desk_avatar)  # no crash at any moment of it
    assert desk_avatar._react[0] == kind


def test_no_reaction_when_animation_is_off(desk_avatar, clock):
    desk_avatar.set_animation("off")
    desk_avatar.react("timer")
    clock[0] += 0.17
    moving = pixels(desk_avatar)
    desk_avatar._react = ("", 0.0, 0.0)
    assert moving == pixels(desk_avatar)


def test_the_eyes_follow_the_mouse(desk_avatar, clock, monkeypatch):
    desk_avatar.set_state(State.WAITING)
    desk_avatar.set_animation("full")
    desk_avatar.show()
    desk_avatar.setFixedSize(240, 64)
    monkeypatch.setattr(module, "_cursor", lambda: desk_avatar.mapToGlobal(QPoint(-400, 30)))
    left = pixels(desk_avatar)
    monkeypatch.setattr(module, "_cursor", lambda: desk_avatar.mapToGlobal(QPoint(700, 30)))
    right = pixels(desk_avatar)
    assert left != right
    desk_avatar.set_animation("reduced")  # the calm modes keep her eyes still
    monkeypatch.setattr(module, "_cursor", lambda: desk_avatar.mapToGlobal(QPoint(-400, 30)))
    a = pixels(desk_avatar)
    monkeypatch.setattr(module, "_cursor", lambda: desk_avatar.mapToGlobal(QPoint(700, 30)))
    assert a == pixels(desk_avatar)


def test_night_hours(monkeypatch):
    for hour, night in ((23, True), (0, True), (4, True), (5, False), (12, False), (22, False)):
        monkeypatch.setattr(module, "_hour", lambda h=hour: h)
        assert module.Avatar.night() is night


def test_a_few_fast_clicks_annoy_her_and_ten_are_an_egg(desk_avatar, clock):
    heard = []
    desk_avatar.annoyed.connect(lambda: heard.append(1))
    for i in range(3):
        desk_avatar._count_click()
        clock[0] += 0.3
    assert desk_avatar._react[0] == "click" and heard == []
    desk_avatar._count_click()
    assert desk_avatar._react[0] == "annoyed" and heard == []
    for i in range(6):
        clock[0] += 0.3
        desk_avatar._count_click()
    assert heard == [1]
    clock[0] += 0.3
    desk_avatar._count_click()  # the count starts over
    assert heard == [1]


def test_slow_clicks_never_count_up(desk_avatar, clock):
    heard = []
    desk_avatar.annoyed.connect(lambda: heard.append(1))
    for i in range(30):
        desk_avatar._count_click()
        clock[0] += 5
    assert heard == [] and desk_avatar._react[0] == "click"


# ---------------------------------------------------------------- the eggs

@pytest.mark.parametrize("phrase,key", [
    ("ты настоящая", "real"), ("ты настоящий?", "real"), ("ты живая", "real"), ("кто лучше", "best"),
    ("кто из вас лучший", "best"), ("расскажи секрет", "secret"), ("у тебя есть секрет", "secret"),
    ("споёшь", "sing"), ("спой мне песню", "sing"), ("спой", "sing"),
])
def test_the_secret_phrases(phrase, key):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "assistant.easter" and outcome.params == {"key": key}


@pytest.mark.parametrize("phrase", ["открой ютуб", "включи музыку", "какая настоящая погода", "кто такой лучший друг",
                                    "расскажи про черную дыру", "найди настоящая любовь"])
def test_ordinary_phrases_are_not_eggs(phrase):
    outcome = Engine(Resolver()).match(phrase)
    assert not (isinstance(outcome, Call) and outcome.tool == "assistant.easter")


@pytest.mark.parametrize("character", ROSTER, ids=lambda c: c.id)
def test_every_drone_has_every_egg_and_they_differ(character):
    for key in KEYS:
        assert egg_line(character.id, key), (character.id, key)
    assert all(len({EGGS[c.id][k][0] for c in ROSTER}) == len(ROSTER) for k in KEYS)


@pytest.fixture
def world(tmp_path):
    clock_ = Clock()
    speaker, ui = FakeSpeaker(), FakeUi()
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=TimerBook(None, clock_))
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock_), registry, speaker, FakeListener(), ui, ai=FakeAI(),
                          clock=clock_, threaded=False)
    assistant.start()
    events = []
    assistant.on_event = events.append
    return assistant, speaker, ui, clock_, events


def test_she_answers_a_secret_phrase_in_her_own_words(world):
    assistant, speaker, _ui, _c, _e = world
    drone = next(c for c in ROSTER if c.id == "j")
    assistant.set_character(drone)
    assistant.on_final("джей ты настоящая")
    assert speaker.said[-1] in EGGS["j"]["real"]


def test_with_the_eggs_switched_off_the_phrase_is_not_special(world):
    assistant, speaker, _ui, _c, _e = world
    assistant.settings.ui.easter_eggs = False
    assistant.on_final("нори ты настоящая")
    assert speaker.said[-1] == "Не поняла команду."


def test_ten_clicks_make_her_answer_and_the_switch_turns_it_off(world):
    assistant, speaker, ui, _c, _e = world
    assistant.annoyed()
    assert ("status", speaker.said[-1]) in ui.bubbles and speaker.said[-1] in EGGS["nori"]["annoyed"]
    speaker.said.clear()
    assistant.settings.ui.easter_eggs = False
    assistant.annoyed()
    assert speaker.said == []


def test_events_reach_the_body(world):
    assistant, _speaker, _ui, clock_, events = world
    assistant.timers = TimerBook(None, clock_)
    assistant.timers.add(5)
    assistant.timers.add(6, "", "alarm")
    clock_.now += 10
    assistant.tick()
    assert events == ["timer", "alarm"]
    assistant.set_power_saver(True, "x")
    assistant.set_power_saver(False, "")
    assert events[-1] == "charge"


# ------------------------------------------------- the second round: acts, dates, glitch

def test_each_drone_has_her_own_idle_number():
    acts = {c.id: c.motion.act for c in ROSTER if c.id != "nori"}
    assert len(set(acts.values())) == 5 and all(acts.values())


@pytest.mark.parametrize("kind", ["roll", "smirk", "bounce", "tie", "stare", "yawn", "wake", "settle", "swap", "glitch"])
def test_the_new_reactions_draw_and_end(desk_avatar, clock, kind):
    desk_avatar.set_state(State.WAITING)
    desk_avatar.set_animation("full")
    desk_avatar.react(kind)
    for _ in range(12):
        clock[0] += 0.2
        grab(desk_avatar)


def test_the_idle_number_is_played_now_and_then_but_not_in_calm_modes(desk_avatar, clock, monkeypatch):
    monkeypatch.setattr(module, "_hour", lambda: 14)  # by day: no yawns
    desk_avatar.set_state(State.WAITING)
    desk_avatar.set_motion(next(c for c in ROSTER if c.id == "v").motion)
    desk_avatar.set_animation("reduced")
    desk_avatar._next_act = 0.0
    clock[0] += 500
    desk_avatar._idle_act()
    assert desk_avatar._react[0] == ""
    desk_avatar.set_animation("full")
    monkeypatch.setattr(module.random, "random", lambda: 0.9)  # her own number this time, not one any drone does
    desk_avatar._idle_act()
    assert desk_avatar._react[0] == "smirk"


def test_at_night_some_of_them_are_yawns(desk_avatar, clock, monkeypatch):
    monkeypatch.setattr(module, "_hour", lambda: 2)
    desk_avatar.set_state(State.WAITING)
    desk_avatar.set_animation("full")
    seen = set()
    desk_avatar._next_act = 0.0
    for _ in range(60):
        clock[0] += 500
        desk_avatar._react = ("", 0.0, 0.0)
        desk_avatar._idle_act()
        seen.add(desk_avatar._react[0])
    assert "yawn" in seen


def test_falling_asleep_and_waking_are_moves(desk_avatar, clock):
    desk_avatar.set_animation("full")
    desk_avatar.set_state(State.WAITING)
    assert desk_avatar._react[0] == "wake"
    desk_avatar.set_state(State.SLEEPING)
    assert desk_avatar._react[0] == "settle"
    desk_avatar.set_animation("off")
    desk_avatar._react = ("", 0.0, 0.0)
    desk_avatar.set_state(State.WAITING)
    assert desk_avatar._react[0] == ""


def test_a_glitch_flickers_and_a_swap_fades_in(desk_avatar, clock):
    desk_avatar.react("glitch")
    clock[0] += 0.01
    assert desk_avatar._opacity() < 1.0
    clock[0] += 0.06
    assert desk_avatar._opacity() == 1.0
    desk_avatar.react("swap")
    assert desk_avatar._opacity() < 0.5
    clock[0] += 1
    assert desk_avatar._opacity() == 1.0


def test_special_days_have_their_own_greetings():
    import datetime

    from dronedesk.eggs import date_line

    for c in ROSTER:
        assert date_line(c.id, datetime.date(2027, 1, 1)) and date_line(c.id, datetime.date(2026, 12, 31))
        assert date_line(c.id, datetime.date(2027, 4, 1))
        assert date_line(c.id, datetime.date(2027, 5, 17)) == ""


def test_the_new_drone_says_who_she_is_when_she_takes_over(world):
    assistant, speaker, _ui, clock_, _e = world
    assistant.on_character = lambda _id: None
    assistant.on_final("нори переключись на ви")
    v_lines = {*BY_ID["v"].lines["avatar_switch"]}  # her library (dronedesk/voicelines/v.py); Nori has no special line for her
    assert speaker.said[-1] in v_lines
    assistant.settings.ui.easter_eggs = False  # the switch line is her personality, not an easter egg: it stays
    clock_.now += 20
    assistant.on_final("ви переключись на джей")
    assert speaker.said[-1] in {*BY_ID["j"].lines["avatar_switch"], *BY_ID["j"].lines["avatar_switch@v"]}
    assert not speaker.said[-1].endswith(EGGS["j"]["arrive"][0])
