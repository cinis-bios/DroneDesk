"""UI state handling: every path ends in IDLE, stale events change nothing, errors are visible.

MOCKED speaker/microphone/LLM, as in test_assistant.py.
"""

import pytest

from dronedesk.ai import CLARIFY, Proposal, is_leak
from dronedesk.assistant import State
from dronedesk.ui.uistate import UiState, asleep, to_ui

from test_assistant import world  # noqa: F401  (fixture)


def test_every_assistant_state_maps_to_one_of_five_ui_states():
    assert {to_ui(s) for s in State} == set(UiState)
    assert to_ui(State.THINKING) is to_ui(State.EXECUTING) is UiState.PROCESSING
    assert to_ui(State.SLEEPING) is to_ui(State.WAITING) is UiState.IDLE
    assert asleep(State.SLEEPING) and not asleep(State.WAITING)


def test_success_goes_speaking_then_back_to_idle(world):  # noqa: F811
    assistant, _r, speaker, _l, ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assert assistant.state is State.SPEAKING
    assistant.speech_finished()
    assert to_ui(assistant.state) is UiState.IDLE


def test_failure_shows_error_then_returns_to_idle(world):  # noqa: F811
    assistant, _r, speaker, _l, ui, _ai, clock = world
    assistant.on_final("нори сделай скриншот")  # the fake tool fails
    assert assistant.state is State.ERROR
    kind, text = ui.bubbles[-1]
    assert kind == "error" and "Скриншот не сохранился" in text
    assistant.speech_finished()
    clock.now += 2.5
    assistant.tick()
    assert to_ui(assistant.state) is UiState.IDLE


def test_stale_speech_end_does_not_cut_off_a_new_reply(world):  # noqa: F811
    assistant, _r, speaker, _l, _ui, _ai, _c = world
    assistant.on_final("нори открой телеграм")
    assert assistant.state is State.SPEAKING
    speaker.busy = True  # a newer utterance is already queued; the old one's end event arrives late
    assistant.speech_finished()
    assert assistant.state is State.SPEAKING


def test_lost_end_event_is_recovered_by_the_watchdog(world):  # noqa: F811
    assistant, _r, _s, _l, _ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assert assistant.state is State.SPEAKING
    clock.now += 1.0  # speech_finished never arrives
    assistant.tick()
    assert to_ui(assistant.state) is UiState.IDLE


def test_without_a_voice_the_state_never_sticks_on_speaking(world):  # noqa: F811
    assistant, _r, speaker, _l, _ui, _ai, _c = world
    speaker.ready = False  # voice missing or still loading: answer is bubble-only
    assistant.on_final("нори открой телеграм")
    assert to_ui(assistant.state) is UiState.IDLE


def test_late_partial_cannot_repaint_listening_over_a_running_command(world):  # noqa: F811
    assistant, _r, _s, _l, ui, ai, _c = world
    assistant.on_final("нори открой телеграм")
    before = len(ui.bubbles)
    assistant.on_partial("открой")
    assert assistant.state is not State.LISTENING
    assert not [b for b in ui.bubbles[before:] if b[0] == "partial"]


def test_bare_name_while_thinking_changes_nothing(world):  # noqa: F811
    assistant, *_ = world
    assistant.state = State.THINKING
    assistant.on_final("нори")
    assert assistant.state is State.THINKING


def test_background_speech_after_a_reply_does_not_light_up_listening(world):  # noqa: F811
    assistant, ran, _s, _l, ui, ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant.speech_finished()
    assert assistant.state is State.WAITING
    clock.now += 1
    before = len(ui.bubbles)
    assistant.on_partial("потом всю свою жизнь он сыграл свой последний матч")  # a video playing
    assert assistant.state is State.WAITING and len(ui.bubbles) == before
    assistant.on_final("потом всю свою жизнь он сыграл свой последний матч за сборную")
    assert ai.calls == []  # not a command, no name: not hers to answer


def test_a_real_command_in_the_follow_up_window_still_works_without_the_name(world):  # noqa: F811
    assistant, ran, _s, _l, _ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant.speech_finished()
    clock.now += 2
    ran.clear()
    assistant.on_final("открой ютуб")
    assert ran == [("web", "https://www.youtube.com")]


def test_listening_window_closes_to_idle(world):  # noqa: F811
    assistant, _r, _s, _l, _ui, _ai, clock = world
    assistant.activate()
    assert assistant.state is State.LISTENING
    clock.now += 30
    assistant.tick()
    assert to_ui(assistant.state) is UiState.IDLE


# ----------------------------------------------------------- model boundaries


@pytest.mark.parametrize(
    "text",
    [
        "media.play",
        "`media.play`",
        "ТОЛЬКО одним JSON-объектом видала вопрос, но не получил указания",
        'Ответ: {"tool": "web.search"}',
        "Вот список действий: web.open",
    ],
)
def test_leaks_are_recognised(text):
    assert is_leak(text)


@pytest.mark.parametrize("text", ["Чёрная дыра — это область, откуда не выходит свет.", "Привет! Чем помочь?"])
def test_speech_is_not_a_leak(text):
    assert not is_leak(text)


def test_unspoken_clarification_is_shown_as_an_error_state(world):  # noqa: F811
    assistant, _r, speaker, _l, ui, ai, _c = world
    ai.answer = CLARIFY
    ai.ask = lambda text, on_sentence, cancel: CLARIFY  # model refused before saying anything
    assistant.on_final("нори настрой мне что-нибудь")
    assert assistant.state is State.ERROR
    assert speaker.said[-1] == CLARIFY


# ---------------------------------------------------------- hearing check


def test_hearing_check_shows_what_was_heard_and_runs_nothing(world):  # noqa: F811
    assistant, ran, speaker, _l, ui, ai, _c = world
    assistant.settings.stt.diagnostic = True
    assistant.on_final("нори открой пожалуйста ютуб")
    assert ran == [] and ai.calls == [] and speaker.said == []
    kind, text = ui.bubbles[-1]
    assert kind == "diag"
    assert "открой пожалуйста ютуб" in text and "Поняла: «открой ютуб»" in text and "web.open" in text


def test_hearing_check_off_executes_normally(world):  # noqa: F811
    assistant, ran, *_ = world
    assistant.on_final("нори открой пожалуйста ютуб")
    assert ran == [("web", "https://www.youtube.com")]
