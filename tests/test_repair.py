"""A garbled phrase gets a second reading; an ordinary sentence is left to the conversation. The garbled readings below are
what Qwen3-ASR really wrote for a synthetic voice."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import Assistant  # noqa: E402
from dronedesk.commands.engine import Call, Engine, NoMatch, Reply  # noqa: E402
from dronedesk.commands.normalize import normalize  # noqa: E402
from dronedesk.commands.repair import repair  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.tools.base import Param, Registry, Result, Tool  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402


@pytest.fixture
def engine():
    return Engine(Resolver())


@pytest.mark.parametrize("heard,tool", [
    ("выплучи компьютер.", "system.shutdown"),
    ("Вставь таймер на пять минут.", "timer.set"),
    ("Постарт таймер на пять минут.", "timer.set"),
    ("Поставь пуддинг на семь тридцать.", "timer.set"),
    ("Поставь поздерник на 7:30.", "timer.set"),
    ("Оставь пудиник на семь тридцать.", "timer.set"),
    ("Воскресенье на семь утра.", "timer.set"),
    ("Админитаймер.", "timer.cancel"),
    ("От меня таймер.", "timer.cancel"),
    ("Отмене выключения.", "system.power_cancel"),
    ("отменя выключения.", "system.power_cancel"),
    ("Напомнив шесть вечера про тренировку.", "reminder.add"),  # every reminder is in the reminder book now
    ("Сколько ставишь?", "timer.status"),
    ("колько заряда.", "system.battery"),
    ("Стоек заряда.", "system.battery"),
    ("Посчитает пятнадцать процентов от двух тысяч.", "Reply"),
    ("Корка будет двенадцать умножить на семь.", "Reply"),
    ("Кто ты сказала?", "assistant.repeat"),
    ("Где загрузить компьютер?", "system.restart"),
    ("Ты пиши заметку, купить молоко.", "notes.add"),
    ("Прочитаю заметки.", "notes.read"),
    ("До бах задача написать отчет.", "tasks.add"),
    ("Давал встречу завтра в пятнадцать часов.", "schedule.add"),
    ("Что меня завтра?", "schedule.day"),
    ("Сдать гугу таблицу.", "google.new"),
    ("создаю документ Word.", "office.new_doc"),
    ("тифли режим.", "assistant.quiet"),
    ("Постав на паузу.", "media.pause"),
    ("запомнишь что я люблю кофе.", "memory.remember"),
    ("Про читай заметки.", "notes.read"),
    ("Запиши за метку купить молоко.", "notes.add"),
    ("Создай гугл кумен.", "google.new"),
])
def test_the_garbled_readings_are_understood(engine, heard, tool):
    fixed = repair(heard)
    assert fixed, heard
    outcome = engine.match(fixed)
    kind = outcome.tool if isinstance(outcome, Call) else type(outcome).__name__
    assert kind == tool, (heard, fixed, outcome)


@pytest.mark.parametrize("sentence", ["что такое черная дыра", "расскажи анекдот", "мне грустно", "как дела", "где мои ключи",
                                      "почему небо голубое", "посоветуй фильм", "напиши стих про кота"])
def test_ordinary_sentences_stay_ordinary(engine, sentence):
    fixed = repair(sentence)
    assert fixed is None or isinstance(engine.match(fixed), NoMatch), fixed


def test_a_colon_from_the_recogniser_does_not_break_a_command(engine):
    assert normalize("Запиши заметку: купить молоко.") == "запиши заметку купить молоко"
    assert normalize("в 18:30") == "в 18:30"
    assert engine.match("Запиши заметку: купить молоко.").tool == "notes.add"


@pytest.fixture
def world():
    ran = []
    registry = Registry()
    registry.register(Tool("notes.add", "заметка", lambda text: (ran.append(text), Result.done("Записала."))[1], {"text": Param(str)}))
    clock = Clock()
    speaker, ui, ai = FakeSpeaker(), FakeUi(), FakeAI()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), ui, ai=ai, clock=clock, threaded=False)
    assistant.start()
    return assistant, ran, speaker, ui, ai


def test_a_repaired_command_runs_and_shows_what_she_understood(world):
    assistant, ran, speaker, ui, ai = world
    assistant.on_final("нори ты пиши заметку купить молоко")
    assert ran == ["купить молоко"] and ai.calls == []
    assert ("heard", "запиши заметку купить молоко") in ui.bubbles


def test_a_phrase_that_stays_no_command_goes_to_the_conversation(world):
    assistant, ran, speaker, ui, ai = world
    assistant.on_final("нори расскажи анекдот")
    assert ai.calls == ["расскажи анекдот"] and ran == []
