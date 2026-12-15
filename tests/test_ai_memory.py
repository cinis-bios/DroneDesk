"""The local model gets what is true right now and remembers the conversation; it may only propose what it was told about."""

import datetime as dt
import json
import threading

import pytest

from dronedesk.ai import AI_TOOLS, MAX_HISTORY, PROMPT_HISTORY, SYSTEM_PROMPT, LocalAI, Proposal, build_context, is_leak
from dronedesk.config import AiConfig
from dronedesk.knowledge import Knowledge
from dronedesk.schedule import Schedule
from dronedesk.timers import TimerBook

from test_assistant import Clock

NOON = dt.datetime(2026, 11, 4, 12, 5, 0).timestamp()


class Response:
    def __init__(self, pieces):
        self.pieces = pieces

    def __iter__(self):
        for piece in self.pieces:
            yield (json.dumps({"message": {"content": piece}, "done": False}) + "\n").encode()
        yield (json.dumps({"message": {"content": ""}, "done": True}) + "\n").encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


@pytest.fixture
def sent(monkeypatch):
    """What the model is sent; it answers with whatever `sent.answer` holds."""
    box = type("Box", (), {"bodies": [], "answer": ["Хорошо."]})()

    def urlopen(request, timeout=None, cancel=None):
        box.bodies.append(json.loads(request.data))
        return Response(box.answer)

    monkeypatch.setattr("dronedesk.ai._open", urlopen)
    return box


def ask(ai, text):
    said = []
    return ai.ask(text, said.append, threading.Event()), said


def test_the_context_says_when_and_what_is_known():
    clock = Clock()
    clock.now = NOON
    knowledge, timers, schedule = Knowledge(None, clock), TimerBook(None, clock), Schedule(None, clock)
    assert build_context(NOON) == "Сейчас среда, 4 ноября 2026, 12:05."
    knowledge.remember("пользователя зовут Сардор")
    knowledge.add_task("написать отчёт")
    timers.add(600)
    schedule.add(NOON + 3600, "созвон")
    text = build_context(NOON, knowledge, timers, schedule, "Таймер запущен.")
    for piece in ("Сардор", "написать отчёт", "через 10 мин", "созвон в 13:05", "Таймер запущен."):
        assert piece in text


def test_a_meeting_next_week_is_not_in_the_context():
    clock = Clock()
    clock.now = NOON
    schedule = Schedule(None, clock)
    schedule.add(NOON + 7 * 86400, "далеко")
    assert "далеко" not in build_context(NOON, schedule=schedule)


def test_the_context_goes_with_the_question_and_the_instructions_stay_first(sent):
    ai = LocalAI(AiConfig())
    ai.persona = "Ты — Узи."
    ai.context = lambda: "Сейчас среда."
    ask(ai, "какой день")
    messages = sent.bodies[-1]["messages"]
    assert messages[0]["role"] == "system" and messages[0]["content"].startswith("Ты — Узи.") and SYSTEM_PROMPT in messages[0]["content"]
    assert messages[-1] == {"role": "user", "content": "[Сейчас среда.]\nкакой день"}


def test_the_context_is_not_kept_in_the_history(sent):
    ai = LocalAI(AiConfig())
    ai.context = lambda: "Сейчас среда."
    ask(ai, "привет")
    assert ai.history[0] == {"role": "user", "content": "привет", "who": ""}  # who: the drone who talked (none here)


def test_the_conversation_survives_a_restart_and_can_be_forgotten(sent, tmp_path):
    path = tmp_path / "chat.json"
    first = LocalAI(AiConfig(), path)
    ask(first, "меня зовут Сардор")
    again = LocalAI(AiConfig(), path)
    assert again.history[0]["content"] == "меня зовут Сардор"
    ask(again, "как меня зовут")
    assert sent.bodies[-1]["messages"][1]["content"] == "меня зовут Сардор"
    again.forget_chat()
    assert again.history == [] and not path.exists()
    assert LocalAI(AiConfig(), path).history == []


def test_the_setting_switches_it_off(sent, tmp_path):
    path = tmp_path / "chat.json"
    ai = LocalAI(AiConfig(remember_chat=False), path)
    ask(ai, "привет")
    assert not path.exists() and ai.history  # within the session it still follows the conversation


def test_a_broken_history_file_is_not_fatal(tmp_path):
    path = tmp_path / "chat.json"
    path.write_text("{broken", encoding="utf-8")
    assert LocalAI(AiConfig(), path).history == []
    path.write_text(json.dumps([{"nonsense": 1}]), encoding="utf-8")
    assert LocalAI(AiConfig(), path).history == []


def test_history_is_bounded(sent):
    ai = LocalAI(AiConfig())
    for i in range(40):
        ask(ai, f"вопрос {i}")
    assert len(ai.history) == MAX_HISTORY
    assert len(sent.bodies[-1]["messages"]) == 1 + PROMPT_HISTORY + 1


def test_new_actions_can_be_proposed(sent):
    ai = LocalAI(AiConfig())
    sent.answer = ['{"tool": "timer.set", "params": {"seconds": 1200, "kind": "reminder", "label": "духовка"}}']
    answer, said = ask(ai, "напомни через двадцать минут про духовку")
    assert isinstance(answer, Proposal) and answer.tool == "timer.set" and said == []
    assert ai.history == []  # only proposed so far: it may still be refused or fail
    ai.acted()
    assert ai.history[-1]["content"].startswith('{"tool": "timer.set"')  # the call itself: told "Сделано." it stops acting


def test_a_dangerous_action_cannot_be_proposed(sent):
    ai = LocalAI(AiConfig())
    for tool in ("system.shutdown", "system.restart", "telegram.send", "memory.forget_all", "notes.clear", "apps.close"):
        assert tool not in AI_TOOLS
        sent.answer = [json.dumps({"tool": tool, "params": {}})]
        answer, said = ask(ai, "сделай это")
        assert not isinstance(answer, Proposal), tool


def test_the_word_instruction_in_an_answer_is_not_a_leak_but_the_prompt_is():
    assert not is_leak("Собери шкаф по инструкции из коробки.")
    assert not is_leak("Инструкция лежит в коробке.")
    assert is_leak("Согласно моим инструкциям я не могу.")
    assert is_leak('Ответ: {"tool": "web.search"}')
    assert is_leak("[Контекст: среда]")


def test_an_invented_argument_is_dropped_not_fatal(tmp_path):
    """The model added "play" to a search (seen with the real model): the action still runs, without it."""
    from dronedesk.assistant import Assistant
    from dronedesk.commands.engine import Engine
    from dronedesk.config import Settings
    from dronedesk.tools.base import Param, Registry, Result, Tool

    from test_assistant import FakeListener, FakeSpeaker, FakeUi, Resolver

    ran = []
    registry = Registry()
    registry.register(Tool("web.search", "поиск", lambda query: (ran.append(query), Result.done("Ищу."))[1], {"query": Param(str)}))

    class AI:
        status = "ready"

        def check(self):
            return "ready"

        def warm_up(self):
            pass

        def ask(self, text, on_sentence, cancel):
            return Proposal("web.search", {"query": "погода", "play": False})

    clock = Clock()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, FakeSpeaker(), FakeListener(), FakeUi(), ai=AI(), clock=clock, threaded=False)
    assistant.start()
    assistant.on_final("нори расскажи про погоду в интернете")
    assert ran == ["погода"]
