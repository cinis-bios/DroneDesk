"""What the log of 12.12.2026 showed: small talk written into the notes, refused actions remembered as done, "поставь музыка ..."
not understood. And the memory measures of the same day: the voice model rests, the language model leaves sooner."""

import json
import time
import types

import pytest

from dronedesk.ai import SYSTEM_PROMPT, LocalAI, Proposal, is_small_talk
from dronedesk.commands.engine import Call, Engine
from dronedesk.config import KEEP_ALIVE, AiConfig, VoiceConfig
from dronedesk.speech.tts import Speaker
from dronedesk.speech.xtts_client import XttsClient
from dronedesk.tools.base import Param, Result, Tool

from test_ai_memory import ask, sent  # noqa: F401  (fixture)
from test_assistant import world  # noqa: F401  (fixture)
from test_commands import FakeResolver


def with_notes(world, tool="notes.add"):
    assistant, ran, *_ = world
    assistant.registry.register(Tool(tool, "note", lambda text: (ran.append((tool, text)), Result.done("Записала."))[1], {"text": Param(str)}))
    return assistant, ran


@pytest.mark.parametrize("tool", ["notes.add", "tasks.add"])
def test_the_model_writes_nothing_down_unless_asked_to(world, tool):  # noqa: F811
    assistant, ran = with_notes(world, tool)
    world[5].answer = Proposal(tool, {"text": "мысль"})
    assistant.on_final("нори сегодня на улице было очень красиво и тихо")
    assert ran == [] and "запиши" in world[2].said[-1]


def test_asked_to_write_it_does(world):  # noqa: F811
    assistant, ran = with_notes(world)
    world[5].answer = Proposal("notes.add", {"text": "мысль"})
    assistant._converse("сделай мне заметку о том как было красиво")
    assert ran == [("notes.add", "мысль")]


def test_only_an_action_that_ran_is_remembered(world, sent):  # noqa: F811
    assistant, ran = with_notes(world)
    assistant.ai = ai = LocalAI(AiConfig())
    ai.status = "ready"
    sent.answer = ['{"tool": "web.open", "params": {"value": "https://x", "label": "x"}} has been started']
    assistant._converse("сегодня на улице было красиво")  # refused: nobody asked for the browser
    assert ran == [] and ai.history == []
    sent.answer = ['{"tool": "system.screenshot", "params": {}}']
    assistant._converse("сними то что на экране")  # this one fails
    assert ai.history == []
    sent.answer = ['{"tool": "volume.set", "params": {"level": 40}} has been started']
    assistant._converse("сделай потише чтобы не мешало")
    assert ran == [("vol", 40)]
    assert json.loads(ai.history[-1]["content"]) == {"tool": "volume.set", "params": {"level": 40}}  # the call alone, no words after it


def test_an_old_history_loses_its_broken_calls(tmp_path):
    path = tmp_path / "chat.json"
    path.write_text(json.dumps([
        {"role": "user", "content": "появился музыка"}, {"role": "assistant", "content": '{"tool": "web.youtube", "params": {}} has been started'},
        {"role": "user", "content": "привет"}, {"role": "assistant", "content": "Привет."}]), encoding="utf-8")
    assert [m["content"] for m in LocalAI(AiConfig(), path).history] == ["привет", "Привет."]


@pytest.mark.parametrize("text", ["что думаешь о музыке", "Что ты думаешь о дожде?", "как тебе этот фильм", "ты любишь кошек", "what do you think about rain",
                                  "do you like cats", "let's talk"])
def test_small_talk(text):
    assert is_small_talk(text)


@pytest.mark.parametrize("text", ["включи что думаешь о музыке", "запиши что думаешь о музыке", "что такое дерево", "напомни через час позвонить",
                                  "open what do you think", "найди погоду"])
def test_not_small_talk(text):
    assert not is_small_talk(text)


def test_small_talk_is_asked_without_the_actions_and_cannot_act(sent):  # noqa: F811
    ai = LocalAI(AiConfig())
    ai.extra_tools = {"files.find": "найти файл"}
    ai.history = [{"role": "user", "content": "тише", "who": ""}, {"role": "assistant", "content": '{"tool": "volume.set", "params": {}}', "who": ""}]
    sent.answer = ['{"tool": "notes.add", "params": {"text": "музыка"}}']
    answer, said = ask(ai, "что думаешь о музыке")
    assert isinstance(answer, str) and said == []  # not a proposal
    messages = sent.bodies[-1]["messages"]
    assert len(messages) == 2 and "notes.add" not in messages[0]["content"] and len(messages[0]["content"]) < len(SYSTEM_PROMPT) / 2
    ask(ai, "что такое дерево")
    assert "notes.add" in sent.bodies[-1]["messages"][0]["content"]


@pytest.mark.parametrize("phrase", ["поставь музыка оффенс меканизм", "поставь песня оффенс меканизм", "поставь музыку оффенс меканизм",
                                    "запусти песни оффенс меканизм"])
def test_the_word_music_in_any_case_starts_a_song(phrase):
    outcome = Engine(FakeResolver(), music="yandex").match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "music.play" and outcome.params["query"] == "оффенс меканизм"


def test_the_language_model_leaves_memory_after_three_minutes(sent):  # noqa: F811
    ask(LocalAI(AiConfig()), "привет")
    assert sent.bodies[-1]["keep_alive"] == KEEP_ALIVE == "3m"


# ------------------------------------------------------------------ the voice model rests


class Process:
    pid = 1

    def __init__(self):
        self.ended = False
        self.stdin = types.SimpleNamespace(close=lambda: None)

    def poll(self):
        return 0 if self.ended else None

    def wait(self, timeout=None):
        self.ended = True


@pytest.fixture
def client():
    c = XttsClient("python", "model", "worker")
    c._proc = Process()
    return c


def test_the_voice_worker_is_unloaded_only_when_it_has_been_idle(client):
    assert not client.rest(600) and client.alive  # it has just spoken
    client.last_used = time.monotonic() - 601
    with client._lock:  # loading or speaking right now
        assert not client.rest(600)
    assert client.alive
    assert client.rest(600) and not client.alive
    assert not client.rest(600)  # nothing left to unload


def test_the_speaker_lets_it_rest_and_calls_it_back(client, monkeypatch):
    monkeypatch.setattr("dronedesk.speech.tts.check_voice", lambda *_a: None)
    speaker = Speaker(VoiceConfig(backend="xtts"))
    started = []
    try:
        speaker._xtts, speaker._xtts_voice = client, "uzi"
        monkeypatch.setattr(speaker, "_start_xtts", lambda: started.append(1))
        client.last_used = time.monotonic() - 3600
        speaker.warm_up()
        assert started == []  # it is loaded: nothing to call back
        speaker.config.xtts_rest_min = 0
        assert not speaker.rest()  # switched off
        speaker.config.xtts_rest_min = 10
        speaker._taking = True
        assert not speaker.rest()  # she is about to speak
        speaker._taking = False
        assert speaker.rest() and not client.alive
        assert speaker._resting
        speaker.warm_up()
        deadline = time.time() + 2
        while not started and time.time() < deadline:
            time.sleep(0.01)
        assert started == [1]
    finally:
        speaker._xtts = None
        speaker.close()


def test_while_the_voice_rests_a_new_phrase_is_only_shown_and_she_is_not_deaf(client, monkeypatch, tmp_path):
    """The model takes half a minute to come back. She must not "speak", and so hear nothing, all that time."""
    import threading

    monkeypatch.setattr("dronedesk.speech.tts.check_voice", lambda *_a: None)
    ended, loading, let = [], threading.Event(), threading.Event()
    speaker = Speaker(VoiceConfig(backend="xtts"), on_end=ended.append)
    try:
        speaker._xtts, speaker._xtts_voice, speaker._resting = client, str(tmp_path), True
        speaker._ready.set()

        def load():
            loading.set()
            let.wait(5)
            speaker._resting = False

        monkeypatch.setattr(speaker, "_start_xtts", load)
        said = []
        monkeypatch.setattr(speaker, "_ensure_stream", lambda _rate: None)
        monkeypatch.setattr(speaker, "_say_xtts", lambda _x, text, *_a: said.append(text) or True)
        speaker.say("Совсем новая фраза.")
        assert loading.wait(2)  # the voice is called back ...
        deadline = time.time() + 2
        while not ended and time.time() < deadline:
            time.sleep(0.01)
        assert ended == [False] and not speaker.busy and said == []  # ... and nobody waits for it
        monkeypatch.setattr(client, "has", lambda *_a: True)
        speaker.say("Эта фраза есть на диске.")
        while len(ended) < 2 and time.time() < deadline:
            time.sleep(0.01)
        assert said == ["Эта фраза есть на диске."]
        monkeypatch.setattr(client, "has", lambda *_a: False)
        let.set()
        speaker.say_late("Таймер на чай.")  # a timer is said, however long the voice takes
        while len(ended) < 3 and time.time() < deadline + 2:
            time.sleep(0.01)
        assert said[-1] == "Таймер на чай."
    finally:
        let.set()
        speaker._xtts = None
        speaker.close()


def test_calling_her_brings_the_voice_back(world):  # noqa: F811
    assistant, _ran, speaker, *_ = world
    warmed = []
    speaker.warm_up = lambda: warmed.append(1)
    assistant.on_final("нори")
    assert warmed
