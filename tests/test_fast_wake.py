"""IDEAS_PLAN item 1: on her name the voice converter and the language model come back together, once per phrase, and
the log can tell how long it was from her name to her first sound. MOCKED: speaker, microphone and model are fakes."""

import threading
from types import SimpleNamespace

from dronedesk import ai as ai_module
from dronedesk.ai import LocalAI
from dronedesk.assistant import WARM_AGAIN_S, Assistant
from dronedesk.commands.engine import Engine
from dronedesk.config import AiConfig, Settings
from dronedesk.tools.base import Registry

from test_assistant import Clock, FakeListener, FakeUi, Resolver


class WarmSpeaker:
    def __init__(self):
        self.said, self.speaking, self.current_text = [], False, ""
        self.warmed = self.woken = 0

    def say(self, text, append=False):
        self.said.append(text)

    def stop(self):
        pass

    def warm_up(self):
        self.warmed += 1

    def note_wake(self):
        self.woken += 1


class WarmAI:
    status = "ready"

    def __init__(self):
        self.warmed = 0

    def check(self):
        return self.status

    def warm_up(self):
        self.warmed += 1


def make(ai_enabled=True):
    settings = Settings()
    settings.ai.enabled = ai_enabled
    clock, speaker, ai = Clock(), WarmSpeaker(), WarmAI()
    assistant = Assistant(settings, Engine(Resolver()), Registry(), speaker, FakeListener(), FakeUi(), ai=ai, clock=clock,
                          threaded=False)
    assistant.start()
    return assistant, speaker, ai, clock


def test_her_name_brings_back_the_voice_and_the_model_together():
    assistant, speaker, ai, _clock = make()
    assistant._warm_models()
    assert (speaker.warmed, speaker.woken, ai.warmed) == (1, 1, 1)


def test_her_voice_comes_back_even_with_the_language_model_off():
    assistant, speaker, ai, _clock = make(ai_enabled=False)
    assistant._warm_models()
    assert speaker.warmed == 1 and speaker.woken == 1
    assert ai.warmed == 0


def test_every_partial_of_one_phrase_warms_once():
    assistant, speaker, ai, clock = make()
    for _ in range(10):
        assistant._warm_models()
        clock.now += 0.3
    assert (speaker.warmed, ai.warmed) == (1, 1)
    clock.now += WARM_AGAIN_S
    assistant._warm_models()
    assert (speaker.warmed, ai.warmed) == (2, 2)


def test_a_click_wakes_the_voice_with_the_ai_off():
    assistant, speaker, _ai, _clock = make(ai_enabled=False)
    assistant.activate()
    assert speaker.warmed >= 1


def test_the_model_is_loaded_once_while_a_load_is_under_way(monkeypatch):
    release, started = threading.Event(), []

    class Slow:
        def __enter__(self):
            started.append(1)
            release.wait(5)
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b"{}"

    monkeypatch.setattr(ai_module.urllib.request, "urlopen", lambda *a, **k: Slow())
    model = LocalAI(AiConfig(enabled=True))
    model.status = "ready"
    for _ in range(5):
        model.warm_up()
    assert model._loading  # the first one is still loading
    release.set()
    for _ in range(100):
        if not model._loading:
            break
        threading.Event().wait(0.02)
    assert len(started) == 1
    assert model._loading == ""


def test_note_wake_remembers_whether_the_converter_was_resting():
    from dronedesk.speech.tts import Speaker

    sp = Speaker.__new__(Speaker)
    sp._rvc_wanted = lambda: True
    sp._rvc = SimpleNamespace(alive=False)
    sp.note_wake()
    assert sp._woken[1] is True
    sp._rvc.alive = True
    sp.note_wake()
    assert sp._woken[1] is False
    sp._rvc_wanted = lambda: False  # Piper only: nothing to come back
    sp._rvc.alive = False
    sp.note_wake()
    assert sp._woken[1] is False
