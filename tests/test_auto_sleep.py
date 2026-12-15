"""Automatic sleep: nobody at the computer (or a locked screen) closes the microphone; coming back wakes her."""

from dronedesk.assistant import Assistant, State
from dronedesk.commands.engine import Engine
from dronedesk.config import Settings
from dronedesk.tools.base import Registry

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


def make(minutes=10):
    state = {"idle": 0.0, "locked": False}
    settings = Settings()
    settings.wake.auto_sleep_minutes = minutes
    clock, listener, ui = Clock(), FakeListener(), FakeUi()
    assistant = Assistant(settings, Engine(Resolver()), Registry(), FakeSpeaker(), listener, ui, ai=FakeAI(), clock=clock,
                          threaded=False, presence=lambda: (state["idle"], state["locked"]))
    assistant.start()
    return assistant, state, clock, listener, ui


def test_nobody_there_for_the_limit_puts_her_to_sleep_with_the_microphone_closed():
    assistant, state, clock, listener, ui = make()
    state["idle"], clock.now = 601.0, clock.now + 10
    assistant.tick()
    assert assistant.state is State.SLEEPING and not listener.open and any(kind == "status" for kind, _ in ui.bubbles)


def test_a_short_pause_does_not():
    assistant, state, clock, listener, _ui = make()
    state["idle"], clock.now = 120.0, clock.now + 10
    assistant.tick()
    assert assistant.state is State.WAITING and listener.open


def test_a_locked_screen_does_at_once():
    assistant, state, clock, listener, _ui = make()
    state["locked"], clock.now = True, clock.now + 10
    assistant.tick()
    assert assistant.state is State.SLEEPING and not listener.open


def test_the_user_coming_back_wakes_her_after_an_automatic_sleep():
    assistant, state, clock, listener, _ui = make()
    state["idle"], clock.now = 700.0, clock.now + 10
    assistant.tick()
    state["idle"], clock.now = 1.0, clock.now + 10
    assistant.tick()
    assert assistant.state is State.WAITING and listener.open


def test_a_sleep_the_user_asked_for_is_not_undone_by_activity():
    assistant, state, clock, listener, _ui = make()
    assistant.sleep()  # "спи"
    state["idle"], clock.now = 1.0, clock.now + 10
    assistant.tick()
    assert assistant.state is State.SLEEPING and not listener.open


def test_zero_minutes_means_never():
    assistant, state, clock, listener, _ui = make(minutes=0)
    state["idle"], clock.now = 99999.0, clock.now + 10
    assistant.tick()
    assert assistant.state is State.WAITING


def test_she_does_not_fall_asleep_while_talking():
    assistant, state, clock, _listener, _ui = make()
    assistant.speaker.speaking = True
    state["idle"], clock.now = 9999.0, clock.now + 10
    assistant.tick()
    assert assistant.state is not State.SLEEPING
