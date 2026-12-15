"""Command engine: Russian phrasing -> the right tool and parameters, no LLM."""

import pytest

from dronedesk.commands.engine import Ask, Call, Engine, NoMatch, Reply, Target
from dronedesk.commands.names import candidates
from dronedesk.commands.normalize import normalize, tokenize
from dronedesk.commands.parsers import parse_keys, parse_level, parse_timestamp


class FakeResolver:
    def __init__(self):
        self.aliases = {"музыка": Target("url", "https://music.youtube.com", "YouTube Music")}
        self.known = {
            "телеграм": Target("app", "telegram", "Telegram"),
            "телеграмм": Target("app", "telegram", "Telegram"),
            "хром": Target("app", "chrome", "Google Chrome"),
            "браузер": Target("app", "chrome", "Google Chrome"),
            "ютуб": Target("url", "https://www.youtube.com", "YouTube"),
            "загрузки": Target("folder", "C:/Users/x/Downloads", "Загрузки"),
            "папку загрузок": Target("folder", "C:/Users/x/Downloads", "Загрузки"),
            "загрузок": Target("folder", "C:/Users/x/Downloads", "Загрузки"),
            "youtube music": Target("url", "https://music.youtube.com", "YouTube Music"),
            "youtube": Target("url", "https://www.youtube.com", "YouTube"),
        }

    def resolve(self, name):
        for candidate in candidates(name):
            hit = self.aliases.get(candidate) or self.known.get(candidate)
            if hit:
                return hit
        return None

    def has_alias(self, name):
        return any(c in self.aliases for c in candidates(name))


@pytest.fixture
def engine():
    return Engine(FakeResolver())


def call(engine, text):
    outcome = engine.match(text)
    assert isinstance(outcome, Call), f"{text!r} -> {outcome!r}"
    return outcome


# ------------------------------------------------------------ normalisation


def test_normalize_case_punctuation_yo():
    assert normalize("Открой  Telegram.") == "открой telegram"
    assert normalize("Чёрная дыра?!") == "черная дыра"
    assert normalize("на 3:14.") == "на 3:14"


@pytest.mark.parametrize(
    "text,value,ordinal",
    [
        ("двадцать семь", 27, False),
        ("сто девяносто четвертую", 194, True),
        ("двадцать седьмую", 27, True),
        ("двадцать седьмое", 27, True),
        ("тысяча двадцать", 1020, False),
        ("пятнадцать", 15, False),
        ("сто пятнадцать", 115, False),
    ],
)
def test_number_words(text, value, ordinal):
    numbers = [t for t in tokenize(text) if t.is_number]
    assert len(numbers) == 1
    assert numbers[0].number == value
    assert numbers[0].ordinal is ordinal


def test_adjacent_units_stay_separate_numbers():
    assert [t.number for t in tokenize("три четырнадцать") if t.is_number] == [3, 14]


def test_semya_is_not_seven():
    assert not any(t.is_number for t in tokenize("моя семья"))


# --------------------------------------------------------------- timestamps


@pytest.mark.parametrize(
    "text,seconds",
    [
        ("на 3:14", 194),
        ("на три минуты четырнадцать секунд", 194),
        ("на 194 секунду", 194),
        ("на сто девяносто четвертую секунду", 194),
        ("с двадцать седьмой минуты", 27 * 60),
        ("на двадцать седьмое минуту", 27 * 60),  # what Vosk actually wrote
        ("на три четырнадцать", 194),
        ("на полторы минуты", 90),
        ("на 1:02:03", 3723),
        ("на час", 3600),
    ],
)
def test_parse_timestamp(text, seconds):
    assert parse_timestamp(text) == seconds


def test_bare_single_number_is_ambiguous():
    assert parse_timestamp("на пять") is None


def test_parse_level():
    assert parse_level("на тридцать процентов") == 30
    assert parse_level("50") == 50
    assert parse_level("на двести") is None


@pytest.mark.parametrize(
    "text,keys",
    [
        ("вин таб", ["win", "tab"]),
        ("контрол шифт эскейп", ["ctrl", "shift", "esc"]),
        ("альт эф четыре", ["alt", "f4"]),
        ("ctrl c", ["ctrl", "c"]),
        ("клавишу энтер", ["enter"]),
    ],
)
def test_parse_keys(text, keys):
    assert parse_keys(text) == keys


def test_parse_keys_refuses_non_keys():
    assert parse_keys("ножны которого шеф тоски") is None


# ------------------------------------------------------------------- engine


@pytest.mark.parametrize(
    "text,tool,params",
    [
        ("Открой Telegram.", "apps.open", {"value": "telegram", "label": "Telegram"}),
        ("открой телеграмм", "apps.open", {"value": "telegram", "label": "Telegram"}),
        ("Запусти браузер", "apps.open", {"value": "chrome", "label": "Google Chrome"}),
        ("Открой YouTube", "web.open", None),
        ("открой ютуб", "web.open", {"value": "https://www.youtube.com", "label": "YouTube"}),
        ("Открой папку загрузок", "files.open_folder", None),
        ("открой загрузки", "files.open_folder", None),
        ("Поставь на паузу", "media.pause", {}),
        ("пауза", "media.pause", {}),
        ("Продолжи воспроизведение", "media.play", {}),
        ("Поставь музыку", "media.play", {}),
        ("следующий трек", "media.next", {}),
        ("предыдущая песня", "media.previous", {}),
        ("Поставь видео на три минуты четырнадцать секунд", "media.seek", {"seconds": 194}),
        ("Перемотай на двадцать седьмую минуту", "media.seek", {"seconds": 1620}),
        ("Перейди на 194 секунду", "media.seek", {"seconds": 194}),
        ("Начни с двадцать седьмой минуты", "media.seek", {"seconds": 1620}),
        ("поставь на 3:14", "media.seek", {"seconds": 194}),
        ("перемотай вперед на 10 секунд", "media.seek_relative", {"seconds": 10}),
        ("отмотай на полминуты", "media.seek_relative", {"seconds": -30}),
        ("перемотай назад", "media.seek_relative", {"seconds": -10}),
        ("Убавь громкость", "volume.change", {"delta": -10}),
        ("Сделай звук потише", "volume.change", {"delta": -10}),
        ("прибавь громкость на 20", "volume.change", {"delta": 20}),
        ("громкость на 50", "volume.set", {"level": 50}),
        ("громкость пятьдесят процентов", "volume.set", {"level": 50}),
        ("выключи звук", "volume.mute", {"on": True}),
        ("включи звук", "volume.mute", {"on": False}),
        ("убавь яркость", "brightness.change", {"delta": -10}),
        ("Нажми Win Tab", "keys.press", {"keys": ["win", "tab"]}),
        ("Нажми Ctrl Shift Escape", "keys.press", {"keys": ["ctrl", "shift", "esc"]}),
        ("нажми альт эф четыре", "keys.press", {"keys": ["alt", "f4"]}),
        ("Сделай скриншот", "system.screenshot", {}),
        ("делай скриншот", "system.screenshot", {}),  # what Vosk actually wrote
        ("Сверни окно", "windows.minimize", {}),
        ("сверни все окна", "windows.show_desktop", {}),
        ("Переключись на следующее окно", "windows.switch", {}),
        ("закрой окно", "windows.close", {}),
        ("новая вкладка", "keys.press", {"keys": ["ctrl", "t"]}),
        ("закрой вкладку", "keys.press", {"keys": ["ctrl", "w"]}),
        ("прокрути вниз", "keys.scroll", {"direction": "down"}),
        ("заблокируй компьютер", "system.lock", {}),
        ("который час", "system.time", {}),
        ("что грузит компьютер", "system.load", {}),
        ("найди на ютубе музыку для концентрации", "web.youtube", {"query": "музыку для концентрации"}),
        ("найди в интернете рецепт борща", "web.search", {"query": "рецепт борща"}),
        ("напечатай привет мир", "keys.type", {"text": "привет мир"}),
        ("создай папку проекты", "files.create_folder", {"name": "проекты"}),
        ("закрой телеграм", "apps.close", {"value": "telegram", "label": "Telegram"}),
        ("стоп", "assistant.stop", {}),
        ("что ты умеешь", "assistant.help", {}),
        ("напиши в телеграм маме привет как дела", "telegram.send", {"chat": "маме", "text": "привет как дела"}),
        ("пожалуйста открой телеграм", "apps.open", {"value": "telegram", "label": "Telegram"}),
    ],
)
def test_commands(engine, text, tool, params):
    outcome = call(engine, text)
    assert outcome.tool == tool
    if params is not None:
        assert outcome.params == params


def test_alias_resolution(engine):
    outcome = call(engine, "Открой музыку")
    assert outcome.tool == "web.open"
    assert outcome.params["value"] == "https://music.youtube.com"


def test_remember_alias(engine):
    outcome = call(engine, "Запомни YouTube Music под названием музыка")
    assert outcome.tool == "memory.save_alias"
    assert outcome.params == {
        "alias": "музыка", "kind": "url", "value": "https://music.youtube.com", "label": "YouTube Music",
    }


def test_remember_unknown_target_does_not_save(engine):
    assert isinstance(engine.match("запомни абракадабра как штука"), Reply)


def test_forget_only_existing_alias(engine):
    assert call(engine, "забудь музыка").tool == "memory.forget_alias"
    assert not isinstance(engine.match("удали отчёт"), Call)  # never a file delete


def test_unknown_app_is_an_honest_reply(engine):
    outcome = engine.match("открой фотошоп")
    assert isinstance(outcome, Reply) and not outcome.ok


def test_vkluchi_unknown_plays_on_youtube(engine):
    outcome = call(engine, "включи imagine dragons")
    assert outcome.tool == "web.youtube" and outcome.params["play"] is True


def test_ambiguous_seek_asks_and_resumes(engine):
    outcome = engine.match("поставь на пять")
    assert isinstance(outcome, Ask)
    resumed = outcome.resume("минут")
    assert isinstance(resumed, Call) and resumed.params == {"seconds": 300}


def test_garbled_keys_ask_instead_of_pressing(engine):
    assert isinstance(engine.match("нажми ножны которого шеф тоски"), Ask)


@pytest.mark.parametrize(
    "text",
    [
        "расскажи что такое черная дыра",
        "привет как дела",
        "составь мне план на завтра",
        "мне грустно",
        "что ты думаешь о море",
    ],
)
def test_conversation_is_not_a_command(engine, text):
    assert isinstance(engine.match(text), NoMatch)


def test_matching_is_fast(engine):
    import time

    phrases = ["открой телеграм", "поставь видео на три минуты четырнадцать секунд", "расскажи анекдот"] * 100
    start = time.perf_counter()
    for phrase in phrases:
        engine.match(phrase)
    per_call_ms = (time.perf_counter() - start) * 1000 / len(phrases)
    assert per_call_ms < 5, per_call_ms
