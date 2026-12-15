"""Random sequences of everything that can happen to her, on a fake clock. Whatever happened, after a quiet minute she is
waiting or asleep, her microphone agrees with that, and nothing is left armed. Seeded: a failure repeats."""

import random

import pytest

from dronedesk.assistant import Assistant, State
from dronedesk.commands.engine import Engine
from dronedesk.config import Settings
from dronedesk.knowledge import Knowledge
from dronedesk.schedule import Schedule
from dronedesk.timers import TimerBook
from dronedesk.tools import build_registry
from dronedesk.tools.base import Param, Result, Risk, Tool

from test_assistant import Clock, FakeAI, FakeSpeaker, FakeUi, Resolver

PHRASES = ["открой телеграм", "нори открой ютуб", "нори", "стоп", "да", "нет", "нори стоп", "нори поставь таймер на минуту",
           "нори поставь таймер", "на пять минут", "напомни через минуту позвонить", "нори напомни позвонить маме", "через час",
           "нори выключи компьютер", "нори тихий режим", "нори говори вслух", "нори который час", "нори повтори", "нори спи",
           "нори расскажи анекдот", "нори поставь", "нори поставь музыку", "imagine dragons", "нори добавь встречу завтра с петей",
           "в три", "нори запиши заметку молоко", "нори удали все заметки", "нори сколько будет два плюс два", "нори напиши в телеграм маме привет",
           "нори что ты умеешь", "привет как дела", "", "   ", "нори переключись на ви", "ви открой ютуб", "узи", "нори смени персонажа", "джей",
           "нори напиши", "нори поставь на", "нори отмени таймер", "нори говори тише", "нори ты настоящая"]


class Mic:
    def __init__(self):
        self.open, self.resets = False, 0

    @property
    def mic_open(self):
        return self.open

    def open_mic(self):
        self.open = True

    def close_mic(self):
        self.open = False

    def reset(self):
        self.resets += 1


def build(tmp_path):
    clock = Clock()
    clock.now = 1793800000.0  # a real date: Windows cannot make a moment out of a date before 1970
    timers, knowledge, schedule = TimerBook(None, clock), Knowledge(None, clock), Schedule(None, clock)
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=timers, knowledge=knowledge, schedule=schedule)
    registry._tools.pop("telegram.send")
    registry.register(Tool("telegram.send", "tg", lambda chat, text: Result.done("Отправила."), {"chat": Param(str), "text": Param(str)},
                           risk=Risk.HIGH, confirm_text=lambda p: "Отправить?"))
    for name in ("system.shutdown", "system.restart"):  # never the real thing, whatever the dice say
        registry._tools.pop(name)
        registry.register(Tool(name, "x", lambda: Result.done("Хорошо."), risk=Risk.HIGH, confirm_text=lambda _p: "Точно?"))
    for name in ("apps.open", "web.open"):
        registry._tools.pop(name)
        registry.register(Tool(name, "x", lambda value, label: Result.done("Открываю."), {"value": Param(str), "label": Param(str)}))
    speaker, mic, ui = FakeSpeaker(), Mic(), FakeUi()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, mic, ui, ai=FakeAI(), clock=clock, threaded=False,
                          timers=timers, schedule=schedule)
    assistant.on_character = lambda _id: None
    assistant.start()
    return assistant, speaker, mic, ui, clock, timers


def settle(assistant, speaker, clock):
    speaker.speaking = False
    assistant.speech_finished()
    for _ in range(200):
        clock.now += 1.0
        assistant.tick()
        assistant.speech_finished()


@pytest.mark.parametrize("seed", range(12))
def test_she_always_comes_back(tmp_path, seed):
    rng = random.Random(seed)
    assistant, speaker, mic, ui, clock, timers = build(tmp_path)
    log = []
    for step in range(400):
        dice = rng.random()
        if dice < 0.62:
            phrase = rng.choice(PHRASES)
            log.append(phrase)
            assistant.on_final(phrase)
        elif dice < 0.70:
            log.append("<click>")
            assistant.activate()
        elif dice < 0.75:
            log.append("<sleep>")
            assistant.sleep()
        elif dice < 0.80:
            log.append("<wake>")
            assistant.wake_up()
        elif dice < 0.85:
            on = rng.random() < 0.5
            log.append(f"<saver {on}>")
            assistant.set_power_saver(on, "заряд 10%")
        elif dice < 0.90:
            log.append("<speech end>")
            speaker.speaking = False
            assistant.speech_finished()
        elif dice < 0.93:
            log.append("<partial>")
            assistant.on_partial(rng.choice(PHRASES))
        else:
            seconds = rng.choice((0.25, 1, 5, 30, 90))
            log.append(f"<{seconds}s>")
            clock.now += seconds
            assistant.tick()
        speaker.speaking = rng.random() < 0.1

    settle(assistant, speaker, clock)
    story = " | ".join(log[-25:])
    assert assistant.state in (State.WAITING, State.SLEEPING), story
    assert assistant._pending_confirm is None, story
    assert assistant._pending_ask is None, story
    assert assistant._held is None, story
    if assistant.state is State.SLEEPING:
        assert not mic.open, story
    else:
        assert mic.open, story
    if assistant.power_saver and not assistant._manual_sleep:
        assert assistant.state is State.SLEEPING or not assistant.settings.wake.enabled, story


@pytest.mark.parametrize("seed", range(6))
def test_nothing_runs_without_a_yes_however_the_words_fall(tmp_path, seed):
    """The dangerous commands run only when "да" answers their question directly."""
    rng = random.Random(seed + 500)
    assistant, speaker, mic, ui, clock, timers = build(tmp_path)
    ran = []
    registry = assistant.registry
    for name in ("system.shutdown", "system.restart"):
        registry._tools.pop(name)
        registry.register(Tool(name, "x", lambda n=name: (ran.append(n), Result.done("Хорошо."))[1], risk=Risk.HIGH, confirm_text=lambda _p: "Точно?"))
    words = ["нори выключи компьютер", "нори перезагрузи компьютер", "нет", "стоп", "открой ютуб", "нори который час", "нори", "ага нет"]
    asked = False
    for _ in range(500):
        said = rng.choice(words)
        assistant.on_final(said)
        asked = asked or assistant._pending_confirm is not None
        clock.now += rng.choice((0.5, 3, 30))
        assistant.tick()
        speaker.speaking = False
        assistant.speech_finished()
    assert asked and ran == []
