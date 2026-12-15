"""DroneDesk must not take her own voice for a command ("какую папку мне открыть?" -> "открыть").

MOCKED speaker/microphone as in test_assistant.py.
"""

from dronedesk.assistant import State
from dronedesk.speech.stt import DeafSwitch

from test_assistant import world  # noqa: F401  (fixture)


def test_deaf_while_she_talks_and_for_a_moment_after(world):  # noqa: F811
    assistant, _r, speaker, _l, _ui, _ai, clock = world
    assert not assistant.is_deaf()
    speaker.busy = True
    assert assistant.is_deaf()
    speaker.busy = False
    assert assistant.is_deaf()  # the tail: the room still rings, the recogniser finishes late
    clock.now += assistant.settings.wake.echo_guard_s + 0.1
    assert not assistant.is_deaf()


def test_deaf_while_the_model_is_still_composing(world):  # noqa: F811
    assistant, *_ , clock = world
    assistant._generating = True
    assert assistant.is_deaf()
    assistant._generating = False
    clock.now += 5
    assert not assistant.is_deaf()


def test_hotkey_cuts_the_deaf_tail_short(world):  # noqa: F811
    assistant, _r, speaker, _l, _ui, _ai, clock = world
    speaker.busy = True
    assistant.is_deaf()
    speaker.busy = False
    assistant.activate()  # she was cut off by the user: nothing of hers remains to echo
    assert not assistant.is_deaf()


def test_the_last_word_of_her_own_question_is_not_a_command(world):  # noqa: F811
    assistant, ran, speaker, _l, _ui, ai, clock = world
    assistant.on_final("нори открой телеграм")
    ran.clear()
    assistant._speak("Какую папку мне открыть?")
    assistant.speech_finished()
    clock.now += 0.5
    assistant.on_final("открыть")
    assert ai.calls == [] and ran == []


def test_her_whole_sentence_coming_back_is_ignored(world):  # noqa: F811
    assistant, ran, speaker, _l, _ui, ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant._speak("Открываю Telegram для тебя прямо сейчас.")
    assistant.speech_finished()
    clock.now += 0.4
    assistant.on_final("открываю telegram для тебя")
    assert ai.calls == []


def test_a_real_request_a_few_seconds_later_still_works(world):  # noqa: F811
    assistant, ran, speaker, _l, _ui, ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant._speak("Какую папку мне открыть?")
    assistant.speech_finished()
    clock.now += 12  # the echo window is over
    ran.clear()
    assistant.awake_until = clock.now + 5
    assistant.on_final("открой ютуб")
    assert ran == [("web", "https://www.youtube.com")]


def test_answering_her_question_may_repeat_her_words(world):  # noqa: F811
    assistant, ran, speaker, _l, _ui, _ai, clock = world
    assistant.registry.register  # noqa: B018 - registry already has what we need
    assistant.on_final("нори поставь на пять")  # ambiguous seek: she asks "минуты или секунды?"
    clock.now += 0.3
    assert assistant._pending_ask is not None
    assert not assistant._is_echo("минут")  # a legitimate answer is never filtered as echo


def test_deaf_switch_feeds_silence_and_resets_at_both_edges():
    switch = DeafSwitch()
    audio = b"\x01\x02" * 800
    data, reset = switch.process(audio, False)
    assert data == audio and reset is False
    data, reset = switch.process(audio, True)
    assert data == bytes(len(audio)) and reset is True  # she starts talking: silence in, half-heard words dropped
    data, reset = switch.process(audio, True)
    assert data == bytes(len(audio)) and reset is False
    data, reset = switch.process(audio, False)
    assert data == audio and reset is True  # she stopped: anything she left in the recogniser is dropped
