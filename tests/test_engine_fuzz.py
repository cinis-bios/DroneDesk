"""No phrase may crash the command engine: random mixes of the words commands are made of, odd spacing and punctuation, and
random answers to its questions. What is checked is only that an outcome comes back and its shape is sane. Seeded: a failure
repeats."""

import random

import pytest

from dronedesk.commands.engine import Ask, Call, Compound, Engine, NoMatch, Plan, Reply
from dronedesk.commands.normalize import normalize
from dronedesk.commands.repair import repair
from dronedesk.commands.when import parse_when

from test_assistant import Resolver

WORDS = """поставь таймер будильник на в во через час минут минуту секунд пять десять двадцать 7:30 18:00 25:99 0:00 завтра сегодня
послезавтра понедельник среду ноября 31 февраля 0 -5 2,5 полчаса полтора напомни напоминай каждый день по будням что у меня
встречу встреча созвон добавь создай запланируй отмени все таймеры заметку заметки задачу задача выполнена запиши прочитай
забудь запомни меня зовут сколько будет плюс минус умножить разделить процентов от квадрате кубе посчитай ноль сто тысяч
гугл google таблицу документ диске почте письмо ворд эксель word excel с текстом названием строку допиши открой закрой
скопируй вставь буфер окно влево вправо экран секундомер говори тише громче тихий режим вслух выключи перезагрузи компьютер
повтори кто ты лучше секрет спой настоящая переключись ви узи эн джей син да нет стоп и потом затем а также мне пожалуйста
нори можешь включи музыку видео ютуб найди про с о об для утра вечера ночи дня""".split()
ODD = ["", " ", "   ", ".", ",", ":", "?", "!!", "...", "—", "-", "«", "»", "(", ")", "[", "]", "{", "}", "*", "\\", "%", "+", "=", "😀", "\n", "\t", "ё"]


def phrases(seed, count):
    rng = random.Random(seed)
    for _ in range(count):
        size = rng.randint(1, 9)
        parts = []
        for _ in range(size):
            parts.append(rng.choice(WORDS))
            if rng.random() < 0.15:
                parts.append(rng.choice(ODD))
        yield " ".join(parts)


NOW = 1793800000.0


@pytest.mark.parametrize("seed", range(6))
def test_no_phrase_crashes_the_engine(seed):
    engine = Engine(Resolver(), clock=lambda: NOW)
    rng = random.Random(seed + 100)
    for phrase in phrases(seed, 1500):
        outcome = engine.match(phrase)
        assert isinstance(outcome, (Call, Ask, Reply, NoMatch, Compound, Plan)), phrase
        if isinstance(outcome, Call):
            assert isinstance(outcome.params, dict), phrase
        if isinstance(outcome, Ask) and outcome.resume is not None:
            answer = outcome.resume(" ".join(rng.choice(WORDS) for _ in range(rng.randint(1, 4))))
            assert isinstance(answer, (Call, Ask, Reply, NoMatch, Compound, Plan)), phrase


@pytest.mark.parametrize("seed", range(2))
def test_nothing_crashes_the_helpers(seed):
    for phrase in phrases(seed + 50, 1500):
        normalize(phrase)
        repair(phrase)
        parse_when(phrase, NOW)


def test_what_is_asked_of_the_tools_is_valid_for_their_declarations(tmp_path):
    """Every call the engine can produce passes the registry's own validation: a rule and its tool agree."""
    from dronedesk.knowledge import Knowledge
    from dronedesk.schedule import Schedule
    from dronedesk.timers import TimerBook
    from dronedesk.tools import build_registry
    from dronedesk.tools.base import ValidationError

    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=TimerBook(None), knowledge=Knowledge(None),
                              schedule=Schedule(None))
    engine = Engine(Resolver(), clock=lambda: NOW)
    unknown = set()
    for seed in range(4):
        for phrase in phrases(seed + 200, 1500):
            outcome = engine.match(phrase)
            for call in (outcome.calls if isinstance(outcome, Compound) else [outcome] if isinstance(outcome, Call) else []):
                if call.tool.startswith("assistant."):
                    continue
                if registry.get(call.tool) is None:
                    unknown.add(call.tool)
                    continue
                try:
                    registry.validate(call.tool, call.params)
                except ValidationError as error:
                    pytest.fail(f"{phrase!r} -> {call}: {error}")
    assert unknown <= {"apps.open", "web.open"} or not unknown, unknown
