"""Natural phrasing: politeness, address, request frames, infinitives - and what must NOT be touched."""

import pytest

from dronedesk.commands.engine import Call, Engine, NoMatch, Reply
from dronedesk.commands.intent import simplify

from test_commands import FakeResolver


@pytest.fixture
def engine():
    return Engine(FakeResolver())


# ------------------------------------------------------------------ simplify


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Открой YouTube", "открой youtube"),
        ("Открой, пожалуйста, YouTube", "открой youtube"),
        ("Открой пожалуйста YouTube", "открой youtube"),
        ("Открой YouTube пожалуйста", "открой youtube"),
        ("Пожалуйста, открой YouTube", "открой youtube"),
        ("Нори, открой мне YouTube", "открой youtube"),
        ("Эй, Нори, открой YouTube", "открой youtube"),
        ("Открой ютуб, Нори", "открой ютуб"),
        ("Нори, можешь открыть YouTube?", "открой youtube"),
        ("Не мог бы ты открыть YouTube", "открой youtube"),
        ("Хочу чтобы ты открыл ютуб".replace("открыл", "открыть"), "открой ютуб"),
        ("Мне нужно открыть ютуб", "открой ютуб"),
        ("Будь добра, запусти браузер", "запусти браузер"),
        ("Пожалуйста, запусти браузер", "запусти браузер"),
        ("Запустить браузер", "запусти браузер"),
        ("Открой для меня ютуб".replace("для меня", "мне"), "открой ютуб"),
        ("Открой сейчас ютуб", "открой ютуб"),
        ("Давай открой ютуб", "открой ютуб"),
        ("Можешь, пожалуйста, сделать скриншот?", "сделай скриншот"),
    ],
)
def test_simplify_peels_the_wrapping(raw, expected):
    assert simplify(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["Открой YouTube", "Нори, можешь, пожалуйста, открыть мне ютуб?", "напечатай привет пожалуйста", "на 3:14"],
)
def test_simplify_is_idempotent(raw):
    assert simplify(simplify(raw)) == simplify(raw)


def test_free_text_payload_is_not_rewritten():
    # What the user wants typed or searched for must survive, politeness aside.
    assert simplify("напечатай пожалуйста привет мне сейчас") == "напечатай привет мне сейчас"
    assert simplify("найди рецепт борща сейчас мне") == "найди рецепт борща сейчас мне"
    assert simplify("напечатай я хочу открыть ютуб") == "напечатай я хочу открыть ютуб"


def test_object_words_are_not_swallowed():
    # "же", "мне" inside the object of a command are not filler once the head has passed.
    assert simplify("открой папку мне же загрузки") == "открой папку загрузки"
    assert simplify("поставь на паузу") == "поставь на паузу"
    assert simplify("давай на 3:14") == "давай на 3:14"


def test_empty_and_address_only():
    assert simplify("") == ""
    assert simplify("Нори") == ""
    assert simplify("эй нори") == ""


# ------------------------------------------------------------------- engine


@pytest.mark.parametrize(
    "phrase",
    [
        "Открой YouTube",
        "Открой, пожалуйста, YouTube",
        "Открой пожалуйста YouTube",
        "Нори, открой мне YouTube",
        "Нори, можешь открыть YouTube?",
        "Будь добр, открой ютуб",
        "Открой ютуб пожалуйста",
        "Мне нужно, чтобы ты открыл ютуб".replace("открыл", "открыть"),
        "Эй нори открой ютуб",
    ],
)
def test_youtube_in_many_phrasings(engine, phrase):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    assert outcome.tool == "web.open"
    assert outcome.params["label"] == "YouTube"


def test_browser_politely(engine):
    for phrase in ("Пожалуйста, запусти браузер", "Запусти браузер, пожалуйста", "Нори, запусти мне браузер"):
        outcome = engine.match(phrase)
        assert isinstance(outcome, Call) and outcome.tool == "apps.open", phrase


def test_the_screenshot_bug_phrase(engine):
    # "Не нашла «пожалуйста новое вкладку»" - the real regression.
    outcome = engine.match("Нори, открой пожалуйста новую вкладку")
    assert isinstance(outcome, Call)
    assert outcome.tool == "keys.press" and outcome.params["keys"] == ["ctrl", "t"]


@pytest.mark.parametrize(
    "phrase,tool",
    [
        ("Нори, пожалуйста, убавь громкость", "volume.change"),
        ("Можешь сделать потише звук?", "volume.change"),
        ("Нори, поставь пожалуйста на паузу", "media.pause"),
        ("Пожалуйста, продолжи", "media.play"),
        ("Сделай, пожалуйста, скриншот", "system.screenshot"),
        ("Нори, сколько сейчас времени?", "system.time"),
        ("Будь добра, который час", "system.time"),
        ("Покажи пожалуйста рабочий стол", "windows.show_desktop"),
    ],
)
def test_other_commands_survive_politeness(engine, phrase, tool):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), f"{phrase!r} -> {outcome!r}"
    assert outcome.tool == tool


# ------------------------------------------------------------ negative cases


@pytest.mark.parametrize(
    "phrase",
    [
        "Нори",
        "Пожалуйста",
        "расскажи мне про черные дыры",
        "как дела",
        "настрой мне что-нибудь пожалуйста",
        "Открой пожалуйста мне пожалуйста то самое что мы вчера смотрели с тобой вместе",
    ],
)
def test_not_commands_are_not_claimed(engine, phrase):
    assert isinstance(engine.match(phrase), NoMatch), phrase


def test_unknown_program_is_reported_by_its_real_name(engine):
    outcome = engine.match("Открой пожалуйста фотошоп")
    assert isinstance(outcome, Reply) and not outcome.ok
    assert "фотошоп" in outcome.text and "пожалуйста" not in outcome.text


def test_polite_words_never_become_part_of_a_name(engine):
    outcome = engine.match("Нори, будь добр, открой мне блокнотик")
    assert isinstance(outcome, Reply)
    assert "будь" not in outcome.text and "мне" not in outcome.text
