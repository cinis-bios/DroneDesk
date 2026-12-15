"""Quiet mode: answers only in the bubble; a timer or an alarm is still said aloud.

MOCKED: speaker, microphone. The phrases are the ones the engine must tell apart from everything else.
"""

import dataclasses
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.commands.engine import Call, Engine  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.timers import TimerBook  # noqa: E402
from dronedesk.tools import build_registry  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402


@pytest.mark.parametrize("phrase", ["тихий режим", "включи тихий режим", "перейди в тихий режим", "режим тишины",
                                    "отвечай только текстом", "отвечай текстом", "не отвечай голосом", "без голоса",
                                    "не говори вслух"])
def test_phrases_that_switch_it_on(phrase):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "assistant.quiet" and outcome.params == {"on": True}


@pytest.mark.parametrize("phrase", ["выключи тихий режим", "отключи режим тишины", "говори вслух", "отвечай голосом",
                                    "включи голос", "можешь говорить"])
def test_phrases_that_switch_it_off(phrase):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "assistant.quiet" and outcome.params == {"on": False}


@pytest.mark.parametrize("phrase", ["сделай потише", "выключи звук", "включи музыку", "тише", "стоп", "какой режим"])
def test_the_neighbouring_phrases_are_left_alone(phrase):
    outcome = Engine(Resolver()).match(phrase)
    assert not (isinstance(outcome, Call) and outcome.tool == "assistant.quiet")


@pytest.fixture
def world(tmp_path):
    clock = Clock()
    book = TimerBook(None, clock)
    saved = []
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=book)
    settings = Settings()
    speaker, listener, ui = FakeSpeaker(), FakeListener(), FakeUi()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, listener, ui, ai=FakeAI(),
                          clock=clock, threaded=False, timers=book)
    assistant.on_quiet = saved.append
    assistant.set_character(dataclasses.replace(assistant.character, lines={}))  # plain wording: the facts are tested here
    assistant.start()
    return assistant, book, speaker, listener, ui, clock, saved


def say(assistant, text):
    assistant.on_final(f"нори {text}")


def test_after_quiet_mode_she_answers_in_the_bubble_and_says_nothing(world):
    assistant, _book, speaker, _l, ui, clock, saved = world
    say(assistant, "тихий режим")
    assert assistant.settings.voice.quiet and saved == [True]
    assert speaker.said == []  # not even the confirmation: it is in the bubble
    assert ("success", "Отвечаю только текстом. Таймеры и будильник всё равно скажу вслух.") in ui.bubbles
    assert assistant.state is State.WAITING  # nothing to wait for while she "speaks"
    clock.now += 10
    say(assistant, "который час")
    assert speaker.said == [] and any(kind == "success" and "Сейчас" in text for kind, text in ui.bubbles)
    assert assistant.state is not State.SPEAKING


def test_quiet_mode_stops_what_she_is_saying(world):
    assistant, _book, speaker, *_rest = world
    stops = speaker.stops
    say(assistant, "тихий режим")
    assert speaker.stops > stops


def test_and_back_aloud(world):
    assistant, _book, speaker, _l, ui, clock, saved = world
    say(assistant, "тихий режим")
    clock.now += 10
    say(assistant, "говори вслух")
    assert not assistant.settings.voice.quiet and saved == [True, False]
    assert speaker.said == ["Снова говорю вслух."]


def test_saying_it_twice_changes_nothing(world):
    assistant, _book, speaker, _l, ui, clock, saved = world
    say(assistant, "говори вслух")
    assert saved == [] and speaker.said == ["Я и так говорю вслух."]
    clock.now += 10
    say(assistant, "тихий режим")
    clock.now += 10
    say(assistant, "тихий режим")
    assert saved == [True] and ("success", "Я и так отвечаю только текстом.") in ui.bubbles


def test_a_timer_is_said_aloud_even_in_quiet_mode(world):
    assistant, book, speaker, _l, ui, clock, _saved = world
    say(assistant, "тихий режим")
    book.add(30)
    clock.now += 31
    assistant.tick()
    assert speaker.said == ["Таймер на 30 секунд сработал."]
    assert assistant.state is State.SPEAKING
    assistant.speech_finished()
    assert assistant.state is State.WAITING


def test_an_alarm_from_sleep_in_quiet_mode_is_said_aloud_and_she_goes_back_to_sleep(world):
    assistant, book, speaker, listener, ui, clock, _saved = world
    say(assistant, "тихий режим")
    assistant.sleep()
    book.add(30, "", "alarm")
    clock.now += 31
    assistant.tick()
    assert speaker.said == ["Будильник."] and not listener.open
    assistant.speech_finished()
    assert assistant.state is State.SLEEPING


def test_repeat_in_quiet_mode_shows_the_last_thing_instead_of_saying_it(world):
    assistant, _book, speaker, _l, ui, clock, _saved = world
    say(assistant, "который час")
    spoken = speaker.said[-1]
    assistant.speech_finished()
    clock.now += 10
    say(assistant, "тихий режим")
    clock.now += 10
    say(assistant, "повтори")
    assert speaker.said == [spoken]  # only the one from before the quiet mode
    assert ("success", spoken) in ui.bubbles


def test_it_is_a_saved_setting():
    import json
    from dataclasses import asdict

    settings = Settings()
    settings.voice.quiet = True
    assert Settings._from_dict(json.loads(json.dumps(asdict(settings)))).voice.quiet is True
    assert Settings().voice.quiet is False  # the default: she talks
