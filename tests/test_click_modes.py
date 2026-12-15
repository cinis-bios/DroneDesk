"""A click on the avatar switches between the two modes; speech during a running command is not a new command.

Real cases (journal 2026-10-28): she said "Не нашла ..." and the words the user spoke in the meantime were queued
and processed after it as a second command; after a click she asked what help was needed and went back to waiting.
"""

from dronedesk.assistant import State

from test_assistant import world  # noqa: F401  (fixture)


def test_a_click_while_waiting_for_the_name_starts_listening_for_a_command(world):
    assistant, _ran, _speaker, listener, ui, _ai, clock = world
    assistant.activate()
    assert assistant.state is State.LISTENING and listener.open
    assert assistant.awake_until - clock.now == assistant.settings.wake.click_window_s


def test_a_click_while_listening_goes_back_to_waiting_for_the_name(world):
    assistant, _ran, _speaker, _listener, ui, *_ = world
    assistant.activate()
    assistant.activate()
    assert assistant.state is State.WAITING and assistant.awake_until == 0.0
    assert ("status", "Жду «Нори».") in ui.bubbles


def test_a_third_click_listens_again(world):
    assistant, *_ = world
    for _ in range(3):
        assistant.activate()
    assert assistant.state is State.LISTENING


def test_listening_after_a_click_does_not_run_out_after_a_few_seconds(world):
    assistant, *_rest, clock = world
    assistant.activate()
    clock.now += 20
    assistant.tick()
    assert assistant.state is State.LISTENING
    clock.now += 15
    assistant.tick()
    assert assistant.state is State.WAITING  # nobody said anything for the whole window


def test_a_command_after_a_click_needs_no_name(world):
    assistant, ran, *_ = world
    assistant.activate()
    assistant.on_final("открой телеграм")
    assert ran == [("open", "tg")]


def test_a_click_while_a_confirmation_is_pending_does_not_cancel_it(world):
    assistant, ran, *_ = world
    assistant.on_final("нори напиши в телеграм маме привет")
    assert assistant._pending_confirm is not None
    assistant.activate()
    assert assistant._pending_confirm is not None


def test_speech_while_a_command_runs_is_not_queued_as_another_one(world):
    assistant, ran, *_ = world
    for busy in (State.EXECUTING, State.THINKING, State.ERROR):
        assistant._set(busy)
        assistant.on_final("открой телеграм")  # no name: the room, or the user talking over the result
    assert ran == []


def test_the_name_still_gets_through_while_a_command_runs(world):
    assistant, ran, *_ = world
    assistant._set(State.EXECUTING)
    assistant.on_final("нори открой телеграм")
    assert ran == [("open", "tg")]
