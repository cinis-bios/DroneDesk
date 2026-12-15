"""The drones' own words around timers, the battery and quiet mode: each has them, they are said in front of the fact,
and the fact itself (the length, the percentage) is never replaced."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import Assistant  # noqa: E402
from dronedesk.characters import ROSTER  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.timers import TimerBook  # noqa: E402
from dronedesk.tools import build_registry  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402

MOMENTS = ("timer", "alarm", "reminder", "battery_low", "battery_ok", "quiet_on", "quiet_off", "sleep")


@pytest.mark.parametrize("character", ROSTER, ids=lambda c: c.id)
def test_every_drone_has_words_for_every_moment(character):
    for moment in MOMENTS:
        assert character.lines.get(moment), f"{character.id}: no lines for {moment}"


def test_the_drones_do_not_all_sound_alike():
    for moment in ("timer", "battery_low", "quiet_on"):
        firsts = {c.lines[moment][0] for c in ROSTER}
        assert len(firsts) == len(ROSTER), moment


@pytest.fixture
def world(tmp_path):
    clock = Clock()
    book = TimerBook(None, clock)
    speaker, ui = FakeSpeaker(), FakeUi()
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=book)
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), ui, ai=FakeAI(),
                          clock=clock, threaded=False, timers=book)
    assistant.start()
    return assistant, book, speaker, ui, clock


@pytest.mark.parametrize("character", [c for c in ROSTER if c.selectable], ids=lambda c: c.id)
def test_a_timer_is_announced_in_her_voice_with_the_fact_intact(world, character):
    assistant, book, speaker, _ui, clock = world
    assistant.set_character(character)
    book.add(300)
    clock.now += 301
    assistant.tick()
    said = speaker.said[-1]
    assert said.endswith("Таймер на 5 минут сработал.")
    assert said.removesuffix("Таймер на 5 минут сработал.").strip() in character.lines["timer"]


def test_a_reminder_keeps_what_it_is_about(world):
    assistant, book, speaker, _ui, clock = world
    assistant.set_character(next(c for c in ROSTER if c.id == "v"))
    book.add(60, "позвонить маме", "reminder")
    clock.now += 61
    assistant.tick()
    assert "Напоминаю: позвонить маме." in speaker.said[-1]


def test_the_low_battery_message_has_her_words_and_the_reason(world):
    assistant, _book, _speaker, ui, _clock = world
    drone = next(c for c in ROSTER if c.id == "j")
    assistant.set_character(drone)
    assistant.set_power_saver(True, "заряд 15%")
    text = ui.bubbles[-1][1]
    assert any(text.startswith(line) for line in drone.lines["battery_low"]) and "заряд 15%" in text
