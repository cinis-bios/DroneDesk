"""Assistant state machine, wake logic, permissions and AI boundaries.

MOCKED: speaker, microphone, local LLM and tools are fakes here. Real
hardware is exercised separately (scripts/smoke_real.py).
"""

import pytest

from dronedesk.ai import Proposal
from dronedesk.assistant import Assistant, State
from dronedesk.commands.engine import Engine, Target
from dronedesk.commands.names import candidates
from dronedesk.config import Settings
from dronedesk.tools.base import Param, Registry, Result, Risk, Tool


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeSpeaker:
    def __init__(self):
        self.said = []
        self.speaking = False
        self.current_text = ""
        self.stops = 0

    def say(self, text, append=False):
        self.said.append(text)

    def stop(self):
        self.stops += 1
        self.speaking = False


class FakeListener:
    def __init__(self):
        self.open = False
        self.resets = 0

    def open_mic(self):
        self.open = True

    def close_mic(self):
        self.open = False

    def reset(self):
        self.resets += 1


class FakeUi:
    def __init__(self):
        self.states = []
        self.bubbles = []

    def state_changed(self, state):
        self.states.append(state)

    def bubble(self, text, kind):
        self.bubbles.append((kind, text))


class FakeAI:
    def __init__(self, answer="Чёрная дыра — это область, откуда не выходит даже свет."):
        self.answer = answer
        self.calls = []
        self.status = "ready"

    def check(self):
        return self.status

    def warm_up(self):
        pass

    def ask(self, text, on_sentence, cancel):
        self.calls.append(text)
        if isinstance(self.answer, str):
            on_sentence(self.answer)
        return self.answer


class Resolver:
    def resolve(self, name):
        table = {"телеграм": Target("app", "tg", "Telegram"), "ютуб": Target("url", "https://www.youtube.com", "YouTube")}
        for c in candidates(name):
            if c in table:
                return table[c]
        return None

    def has_alias(self, name):
        return False


@pytest.fixture
def world():
    ran = []
    registry = Registry()
    registry.register(Tool("apps.open", "open", lambda value, label: (ran.append(("open", value)), Result.done(f"Открываю {label}."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.open", "site", lambda value, label: (ran.append(("web", value)), Result.done("Открываю."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("system.screenshot", "shot", lambda: Result.fail("Скриншот не сохранился.")))
    registry.register(Tool("volume.set", "vol", lambda level: (ran.append(("vol", level)), Result.done("ok"))[1],
                           {"level": Param(int, minimum=0, maximum=100)}))
    registry.register(Tool("telegram.send", "tg", lambda chat, text: (ran.append(("tg", chat, text)), Result.done("Отправила."))[1],
                           {"chat": Param(str), "text": Param(str)}, risk=Risk.HIGH,
                           confirm_text=lambda p: f"Отправить «{p['text']}» в чат {p['chat']}?"))
    settings = Settings()
    clock = Clock()
    speaker, listener, ui, ai = FakeSpeaker(), FakeListener(), FakeUi(), FakeAI()
    assistant = Assistant(settings, Engine(Resolver()), registry, speaker, listener, ui, ai=ai, clock=clock, threaded=False)
    assistant.start()
    return assistant, ran, speaker, listener, ui, ai, clock


def test_starts_waiting_with_mic_open(world):
    assistant, _ran, _s, listener, _ui, _ai, _c = world
    assert assistant.state is State.WAITING and listener.open


def test_speech_without_the_name_is_ignored(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    assistant.on_final("открой телеграм")
    assert ran == [] and speaker.said == [] and ai.calls == []


def test_name_plus_command_runs_without_the_llm(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    assistant.on_final("нори открой телеграм")
    assert ran == [("open", "tg")]
    assert speaker.said == ["Открываю Telegram."]
    assert ai.calls == []  # ordinary commands never reach the model


def test_weak_name_only_counts_before_a_real_command(world):
    assistant, ran, _s, _l, _ui, ai, _c = world
    assistant.on_final("но открой телеграм")
    assert ran == [("open", "tg")]
    assistant.awake_until = 0
    assistant.state = State.WAITING
    assistant.on_final("но я думаю что это неправильно")
    assert ai.calls == []


def test_follow_up_without_the_name_inside_the_window(world):
    assistant, ran, _s, _l, _ui, _ai, clock = world
    assistant.on_final("нори открой телеграм")
    assistant.speech_finished()
    clock.now += 3
    assistant.on_final("открой ютуб")
    assert ran[-1] == ("web", "https://www.youtube.com")


def test_window_closes_back_to_waiting(world):
    assistant, ran, _s, _l, _ui, _ai, clock = world
    assistant.on_final("нори")
    assert assistant.state is State.LISTENING
    clock.now += 60
    assistant.tick()
    assert assistant.state is State.WAITING
    assistant.on_final("открой телеграм")
    assert ran == []


def test_conversation_goes_to_the_local_model(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    assistant.on_final("нори расскажи что такое черная дыра")
    assert ai.calls == ["расскажи что такое черная дыра"]
    assert speaker.said and "свет" in speaker.said[0]


def test_high_risk_needs_yes(world):
    assistant, ran, speaker, _l, _ui, _ai, _c = world
    assistant.on_final("нори напиши в телеграм маме привет")
    assert ran == [] and "Отправить" in speaker.said[-1]
    assistant.on_final("да")
    assert ran == [("tg", "маме", "привет")]


def test_high_risk_no_cancels(world):
    assistant, ran, _s, _l, _ui, _ai, _c = world
    assistant.on_final("нори напиши в телеграм маме привет")
    assistant.on_final("нет")
    assert ran == []


def test_high_risk_unrelated_answer_does_not_send(world):
    assistant, ran, _s, _l, _ui, _ai, _c = world
    assistant.on_final("нори напиши в телеграм маме привет")
    assistant.on_final("открой ютуб")
    assert ("tg", "маме", "привет") not in ran
    assert ran[-1] == ("web", "https://www.youtube.com")


def test_failed_tool_is_never_reported_as_success(world):
    assistant, _ran, speaker, _l, ui, _ai, _c = world
    assistant.on_final("нори сделай скриншот")
    assert speaker.said[-1] == "Скриншот не сохранился."
    assert ui.bubbles[-1][0] == "error"


def test_own_voice_is_ignored(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    assistant.on_final("нори открой телеграм")
    ran.clear()
    speaker.speaking, speaker.current_text = True, "Открываю Telegram."
    assistant.state = State.SPEAKING
    assistant.on_final("открываю телеграм")
    assert ran == [] and ai.calls == []


def test_barge_in_with_stop(world):
    assistant, _ran, speaker, _l, _ui, _ai, _c = world
    speaker.speaking, speaker.current_text = True, "Длинный ответ про космос."
    assistant.state = State.SPEAKING
    assistant.on_final("нори стоп")
    assert speaker.stops >= 1 and assistant.state is State.LISTENING


def test_ai_proposal_is_validated_like_any_call(world):
    assistant, ran, _s, _l, _ui, ai, _c = world
    ai.answer = Proposal("volume.set", {"level": 900})
    assistant.on_final("нори сделай так чтобы было оглушительно громко")
    assert ("vol", 900) not in ran  # out of range: refused by validation


def test_ai_cannot_bypass_confirmation(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    ai.answer = Proposal("telegram.send", {"chat": "маме", "text": "привет"})
    assistant.on_final("нори передай маме привет в телеге пожалуйста как-нибудь")
    assert ran == []


def test_ai_unavailable_gives_russian_message(world):
    assistant, _ran, speaker, _l, _ui, ai, _c = world
    ai.status = "unavailable"
    ai.check = lambda: "unavailable"
    assistant.on_final("нори как дела")
    assert "недоступна" in speaker.said[-1]


def test_ai_disabled_means_commands_still_work(world):
    assistant, ran, speaker, _l, _ui, ai, _c = world
    assistant.settings.ai.enabled = False
    assistant.on_final("нори открой ютуб")
    assistant.speech_finished()
    assistant.on_final("нори как дела")
    assert ran == [("web", "https://www.youtube.com")]
    assert ai.calls == [] and speaker.said[-1] == "Не поняла команду."


def test_sleep_closes_the_microphone(world):
    assistant, ran, _s, listener, _ui, _ai, _c = world
    assistant.on_final("нори спи")
    assert assistant.state is State.SLEEPING and not listener.open
    assistant.on_final("нори открой телеграм")
    assert ran == []
    assistant.activate()
    assert listener.open and assistant.state is State.LISTENING


def test_ambiguous_seek_asks_then_finishes(world):
    assistant, _ran, speaker, _l, _ui, _ai, _c = world
    assistant.registry.register(Tool("media.seek", "seek", lambda seconds: Result.done(f"seek {seconds}"),
                                     {"seconds": Param(int, minimum=0)}))
    assistant.on_final("нори поставь на пять")
    assert "минуты или секунды" in speaker.said[-1]
    assistant.on_final("минут")
    assert speaker.said[-1] == "seek 300"


def test_a_command_the_watchdog_gave_up_on_does_not_answer_twice(world):
    assistant, ran, speaker, _listener, ui, _ai, clock = world
    assistant._handle_serial += 1  # a command is being handled (a tool that has not come back)
    assistant._set(State.EXECUTING)
    clock.now += 61
    assistant.tick()
    assert ui.bubbles[-1] == ("error", "Команда выполняется слишком долго, остановила.")
    said, shown = len(speaker.said), len(ui.bubbles)
    assistant._finish(Result.done("Открываю Telegram."), "apps.open")  # the tool comes back after all
    assert (len(speaker.said), len(ui.bubbles)) == (said, shown)
    clock.now += 5
    assistant.submit("открой ютуб")  # the next command is not cancelled with it
    assert ran == [("web", "https://www.youtube.com")]
