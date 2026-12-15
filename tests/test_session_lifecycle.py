"""Session lifecycle: a pause in the middle of a command, delayed or repeated results, compound commands, clicks.

Simulated timing (a fake clock, typed transcripts): no audio, no model. The live microphone has not been tested.

Reported (2026-10-28): the user paused about a second in the middle of "поставь музыку ... Astra"; the first half
ran ("поставь музыку" = resume) and the rest was thrown away; a click while recognition ran dropped the audio; and
"поставь на паузу и поищи информацию про пауков в гугле" went to Yandex Music as the name of a song.
"""

import pytest

from dronedesk.assistant import Assistant, State
from dronedesk.commands.engine import Call, Compound, Engine
from dronedesk.config import Settings
from dronedesk.entities import EntityStore
from dronedesk.tools.base import Param, Registry, Result, Risk, Tool

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


def world(music="yandex", fail=()):
    ran = []
    registry = Registry()

    def tool(name, **params):
        def handler(**kw):
            ran.append((name, kw.get("query")))
            return Result.fail("Не вышло.") if name in fail else Result.done("Готово.")

        registry.register(Tool(name, name, handler, {k: Param(str) for k in params}))

    tool("music.play", query=1)
    tool("web.search", query=1)
    registry.register(Tool("web.youtube", "yt", lambda query, play=False: (ran.append(("web.youtube", query)), Result.done("ok"))[1],
                           {"query": Param(str), "play": Param(bool, required=False)}))
    tool("media.pause")
    tool("media.play")
    tool("system.screenshot")
    registry.register(Tool("telegram.send", "tg", lambda chat, text: (ran.append(("tg", text)), Result.done("ok"))[1],
                           {"chat": Param(str), "text": Param(str)}, risk=Risk.HIGH, confirm_text=lambda p: "?"))
    store = EntityStore(None)
    engine = Engine(Resolver(), music=music)
    engine.entities = store
    clock, speaker, listener, ui = Clock(), FakeSpeaker(), FakeListener(), FakeUi()
    assistant = Assistant(Settings(), engine, registry, speaker, listener, ui, ai=FakeAI(), clock=clock, threaded=False, entities=store)
    assistant.start()
    return assistant, ran, clock, speaker, listener, ui


# ----------------------------------------------------- a pause inside a command


def test_a_pause_inside_a_command_does_not_run_the_first_half():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори поставь музыку")
    assert ran == [] and assistant.state is State.LISTENING  # held: it may be the first half
    clock.now += 1.0  # the pause
    assistant.tick()
    assert ran == []
    assistant.on_final("эйстра")  # no name: the rest of the same command
    assert ran == [("music.play", "Astra")]


def test_the_rest_may_start_with_the_name_again():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори поставь музыку")
    clock.now += 0.8
    assistant.on_final("нори astra")
    assert ran == [("music.play", "Astra")]


def test_a_command_that_stops_on_a_preposition_waits_too():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори найди информацию про")
    assert ran == []
    clock.now += 0.5
    assistant.on_final("пауков")
    assert ran == [("web.search", "пауков")]


def test_nothing_follows_so_the_half_was_the_whole_command():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори поставь музыку")  # "resume the music", said with nothing after it
    clock.now += 2.0
    assistant.tick()
    assert ran == [("media.play", None)]


def test_a_normal_complete_command_runs_at_once_without_waiting():
    assistant, ran, *_ = world()
    assistant.on_final("нори поставь на паузу")
    assert ran == [("media.pause", None)]


def test_a_late_rest_after_the_window_is_not_glued_to_the_old_command():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори поставь музыку")
    clock.now += 2.0
    assistant.tick()
    ran.clear()
    assistant.on_final("эйстра")  # nobody asked for it any more: not a command, not her name
    assert ran == []


def test_two_separate_commands_one_after_the_other_both_run_in_order():
    assistant, ran, clock, *_ = world()
    assistant.on_final("нори сделай скриншот")
    clock.now += 5
    assistant.on_final("нори поставь на паузу")
    assert [r[0] for r in ran] == ["system.screenshot", "media.pause"]


def test_the_same_command_delivered_twice_runs_once():
    assistant, ran, *_ = world()
    assistant.on_final("нори сделай скриншот")
    assistant.on_final("нори сделай скриншот")
    assert [r[0] for r in ran] == ["system.screenshot"]


# ------------------------------------------------------------ compound commands


def test_pause_and_search_in_one_phrase_both_run_in_order():
    """The screenshot: it went to Yandex Music as the name of a song."""
    assistant, ran, *_ = world()
    assistant.on_final("нори поставь на паузу и поищи информацию про пауков в гугле")
    assert ran == [("media.pause", None), ("web.search", "пауков")]


def test_the_misheard_verb_in_the_screenshot_phrase_is_still_a_pause():
    assistant, ran, *_ = world()
    assistant.on_final("нори включи на паузу и поищи информацию про пауков в гугле")
    assert ran == [("media.pause", None), ("web.search", "пауков")]


def test_a_compound_stops_at_the_first_failure():
    assistant, ran, *_ = world(fail=("media.pause",))
    assistant.on_final("нори поставь на паузу и поищи пауков")
    assert ran == [("media.pause", None)]


def test_a_search_for_two_things_is_not_split():
    engine = Engine(Resolver())
    outcome = engine.match("найди хлеб и масло")
    assert isinstance(outcome, Call) and outcome.params == {"query": "хлеб и масло"}


def test_a_part_that_is_not_a_command_keeps_the_phrase_whole():
    assert not isinstance(Engine(Resolver()).match("открой телеграм и расскажи анекдот"), Compound)


def test_the_engine_splits_into_calls_in_the_order_said():
    outcome = Engine(Resolver()).match("сделай скриншот и открой ютуб")
    assert isinstance(outcome, Compound) and [c.tool for c in outcome.calls] == ["system.screenshot", "web.open"]


# --------------------------------------------------------------- provider and query


def test_where_the_music_plays_is_not_part_of_the_query():
    assistant, ran, *_ = world()
    assistant.on_final("нори поставь музыку astra на youtube")
    assert ran == [("web.youtube", "Astra")]


def test_a_browser_search_for_a_music_name_is_a_search_not_music():
    assistant, ran, *_ = world()
    assistant.on_final("нори открой браузер и найди astra")
    assert ran == [("web.search", "Astra")]


# ------------------------------------------------------------------------- clicks


def test_a_click_while_the_user_is_speaking_does_not_throw_their_audio_away():
    assistant, _ran, _clock, _speaker, listener, _ui = world()
    assistant.activate()
    assert listener.resets == 0


def test_a_click_while_she_is_talking_does_clear_what_the_microphone_caught_of_her():
    assistant, _ran, _clock, speaker, listener, _ui = world()
    speaker.speaking = True
    assistant.activate()
    assert listener.resets == 1


@pytest.mark.parametrize("state", [State.THINKING, State.EXECUTING, State.SPEAKING, State.ERROR, State.WAITING])
def test_a_click_is_defined_in_every_state_and_never_leaves_her_stuck(state):
    assistant, _ran, clock, *_ = world()
    assistant._set(state)
    assistant.activate()
    assert assistant.state in (State.LISTENING, State.WAITING)
    for _ in range(4):
        assistant.activate()
    clock.now += 60
    assistant.tick()
    assert assistant.state is State.WAITING


def test_a_command_spoken_while_the_last_one_runs_in_a_click_window_is_queued_in_order():
    assistant, ran, *_ = world()
    assistant.activate()
    assistant._set(State.EXECUTING)  # the first command is still running
    assistant.on_final("сделай скриншот")
    assert [r[0] for r in ran] == ["system.screenshot"]


# ----------------------------------------------------------- recovery after outcomes


@pytest.mark.parametrize("said", ["нори сделай скриншот", "нори поставь на паузу и поищи пауков", "нори включи что-то непонятное"])
def test_every_outcome_returns_to_waiting(said):
    assistant, _ran, clock, *_ = world()
    assistant.on_final(said)
    for _ in range(5):
        clock.now += 10
        assistant.tick()
        assistant.speech_finished()
    assert assistant.state is State.WAITING


def test_a_failed_command_is_followed_by_a_valid_one():
    assistant, ran, clock, *_ = world(fail=("web.search",))
    assistant.on_final("нори поищи пауков")
    clock.now += 10
    assistant.tick()
    assistant.speech_finished()
    assistant.on_final("нори сделай скриншот")
    assert ran[-1][0] == "system.screenshot"
