"""Her voice converter (RVC) starts in the background after hearing is ready: on 2026-12-22 it started side by side with
Qwen3-ASR and took 21-132 s, and until then not even her recorded greeting could play. No real converter runs here."""

import threading

from dronedesk.config import VoiceConfig
from dronedesk.speech.rvc_client import RvcError
from dronedesk.speech.tts import Speaker

from test_character_voices import FakeRvc, wait_for


def _speaker():
    problems = []
    s = Speaker(VoiceConfig(backend="piper"), on_problem=problems.append, rvc=FakeRvc())
    s.problems = problems
    return s


def test_the_converter_waits_for_hearing_then_starts():
    s = _speaker()
    started = []
    s._start_rvc = lambda: started.append("rvc")
    s.start_gate = threading.Event()
    s._rvc_settled.clear()
    threading.Thread(target=s._start_rvc_quietly, daemon=True).start()
    assert not wait_for(lambda: started, 0.3)  # hearing is still loading: the converter waits
    assert not s._rvc_settled.is_set()
    s.start_gate.set()
    assert wait_for(lambda: s._rvc_settled.is_set())
    assert started == ["rvc"] and s.problems == []


def test_a_converter_that_fails_to_start_is_said_and_nothing_waits_for_ever():
    s = _speaker()

    def boom():
        raise RvcError("Преобразователь голоса не загрузился.")

    s._start_rvc = boom
    s._rvc_settled.clear()
    s._start_rvc_quietly()
    assert s._rvc_settled.is_set()
    assert s.problems == ["Преобразователь голоса не загрузился."]


def test_nothing_is_starting_before_load():
    assert _speaker()._rvc_settled.is_set()  # a speaker that never loads never makes a phrase wait
