"""Room sound (a video, a call) is read only as far as its start while she waits for her name: the log of 2026-12-22 showed
482 phrases and 885 s of Qwen3-ASR in 75 minutes, not one of them addressed to her. The rule may never cost a command:
she only wakes on her name as the first word, and anything inside a window she opened is read whole."""

from __future__ import annotations

import numpy as np

from dronedesk.assistant import State
from dronedesk.config import SttConfig
from dronedesk.speech.stt import HEAD_FROM_S, HEAD_S, RATE, RESCUE_HEAD_S, Listener

from test_assistant import world  # noqa: F401 - the fixture


class _Qwen:
    """Writes what the test says the audio holds; a cut start gets the words of the start only."""

    def __init__(self, words_at: list[tuple[float, str]]):
        self.words_at, self.lengths = words_at, []

    def transcribe(self, audio) -> str:
        seconds = len(audio) / RATE
        self.lengths.append(round(seconds, 1))
        return " ".join(word for at, word in self.words_at if at < seconds)


def _listener(qwen, wants_whole):
    listener = Listener.__new__(Listener)
    listener.config = SttConfig(backend="qwen")
    listener._model, listener._qwen, listener._english = None, qwen, None
    listener._latest = listener._epoch = 0
    listener.wants_whole = wants_whole
    heard = []
    listener.on_final = lambda text, accurate, doubtful: heard.append(text)
    return listener, heard


def _pcm(seconds: float) -> bytes:
    return (np.ones(int(seconds * RATE)) * 3000).astype(np.int16).tobytes()


def test_room_talk_is_read_only_as_far_as_its_start():
    qwen = _Qwen([(0.5, "а"), (1.0, "вот"), (2.0, "и"), (5.0, "погода")])
    listener, heard = _listener(qwen, lambda head: False)
    listener._finished(_pcm(7))
    assert qwen.lengths == [HEAD_S] and heard == []


def test_a_start_with_her_name_is_read_whole():
    qwen = _Qwen([(0.3, "нори"), (1.0, "открой"), (5.5, "ютуб")])
    listener, heard = _listener(qwen, lambda head: head.startswith("нори"))
    listener._finished(_pcm(7))
    assert qwen.lengths == [HEAD_S, 7.0] and heard == ["нори открой ютуб"]


def test_short_phrases_are_read_whole_at_once():
    qwen = _Qwen([(0.3, "нори"), (1.0, "стоп")])
    listener, heard = _listener(qwen, lambda head: False)
    listener._finished(_pcm(HEAD_FROM_S - 0.5))
    assert qwen.lengths == [HEAD_FROM_S - 0.5] and heard == ["нори стоп"]


def test_without_the_assistant_question_everything_is_read_as_before():
    qwen = _Qwen([(0.5, "слово"), (5.0, "дальше")])
    listener, heard = _listener(qwen, None)
    listener._finished(_pcm(7))
    assert qwen.lengths == [7.0] and heard == ["слово дальше"]


def _behind(listener, calls_her):
    """The listener has fallen behind: a newer phrase (serial 2) waits while phrase 1 comes up."""
    listener.calls_her = calls_her
    listener._latest = 2


def test_a_waiting_phrase_that_starts_with_her_name_is_kept():
    qwen = _Qwen([(0.3, "нори"), (1.0, "открой"), (2.5, "ютуб")])
    listener, heard = _listener(qwen, lambda head: True)
    _behind(listener, lambda head: head.startswith("нори"))
    listener._finished(_pcm(3), serial=1)
    assert qwen.lengths == [RESCUE_HEAD_S, 3.0] and heard == ["нори открой ютуб"]


def test_a_long_kept_phrase_is_not_read_from_the_start_twice():
    qwen = _Qwen([(0.3, "нори"), (1.0, "открой"), (5.5, "ютуб")])
    listener, heard = _listener(qwen, lambda head: True)
    _behind(listener, lambda head: head.startswith("нори"))
    listener._finished(_pcm(7), serial=1)
    assert qwen.lengths == [RESCUE_HEAD_S, 7.0] and heard == ["нори открой ютуб"]


def test_a_waiting_room_phrase_is_still_dropped_after_a_short_look():
    qwen = _Qwen([(0.5, "а"), (1.0, "вот"), (5.0, "погода")])
    listener, heard = _listener(qwen, lambda head: True)
    _behind(listener, lambda head: head.startswith("нори"))
    listener._finished(_pcm(7), serial=1)
    assert qwen.lengths == [RESCUE_HEAD_S] and heard == []


def test_without_the_name_hook_a_waiting_phrase_is_dropped_unread_as_before():
    qwen = _Qwen([(0.3, "нори"), (1.0, "открой")])
    listener, heard = _listener(qwen, lambda head: True)
    _behind(listener, None)
    listener._finished(_pcm(3), serial=1)
    assert qwen.lengths == [] and heard == []


def test_the_newest_phrase_needs_no_look():
    qwen = _Qwen([(0.3, "нори"), (1.0, "стоп")])
    listener, heard = _listener(qwen, lambda head: True)
    _behind(listener, lambda head: False)
    listener._finished(_pcm(2), serial=2)
    assert qwen.lengths == [2.0] and heard == ["нори стоп"]


def test_called_by_name_ignores_open_windows(world):  # noqa: F811
    assistant, _ran, _s, _l, _ui, _ai, clock = world
    assistant.awake_until = clock() + 10  # a window is open, yet a stale phrase is only kept for her name
    assert assistant.called_by_name("нори открой")
    assert not assistant.called_by_name("сделай погромче")


def test_the_assistant_wants_the_whole_phrase_only_when_it_could_matter(world):  # noqa: F811
    assistant, _ran, _s, _l, _ui, _ai, clock = world
    assistant.awake_until = 0.0
    assert assistant.state is State.WAITING and not assistant.awake
    assert not assistant.wants_whole_phrase("а вот и погода")
    assert not assistant.wants_whole_phrase("")
    assert assistant.wants_whole_phrase("нори открой")  # her name first
    assistant.awake_until = clock() + 10  # the follow-up window after a reply: no name needed
    assert assistant.wants_whole_phrase("сделай погромче")
    assistant.awake_until = 0.0
    assistant._set(State.LISTENING)
    assert assistant.wants_whole_phrase("открой ютуб")
