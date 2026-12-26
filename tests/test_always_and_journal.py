"""docs/V3_PLAN.md Part F, after Telegram's Dictator: "always" to her permission question (F2), rules that only get looser
from the Settings window (F3), the memory answer in one sentence (F5) and the journal in words (F6).

Real: the engine, the assistant, the registry and its tools, the permissions, the activity log (the acceptance world of
test_productivity_acceptance.py). Faked: the speaker, the microphone, the clock, the folders, the windows she opens.
"""

from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.voicelines import lines_for  # noqa: E402
from dronedesk import i18n, journal, rules_voice  # noqa: E402
from dronedesk.agent.activity import Entry  # noqa: E402
from dronedesk.assistant import is_always  # noqa: E402
from dronedesk.commands import english  # noqa: E402
from dronedesk.commands.normalize import normalize  # noqa: E402
from dronedesk.productivity.permissions import Rule  # noqa: E402

from test_productivity_acceptance import answer, world  # noqa: E402,F401 - the shared world fixture
from test_productivity_acceptance import say as say_now  # noqa: E402


def say(w, drone, phrase):
    """Half a minute later each time: the same command twice in a row within seconds counts once (assistant.py)."""
    w.clock.now += 30
    return say_now(w, drone, phrase)


@pytest.fixture
def w(world):  # noqa: F811
    world.opened = []
    world.ui.open = world.opened.append  # the windows her answers open (app.py routes them)
    world.assistant.countdown_s = 0
    return world


def rule(w, tool_id):
    return w.assistant.permissions.rule(w.registry.get(tool_id))


# ---------------------------------------------------------------------- F2: "always"

@pytest.mark.parametrize("text", ["всегда", "Да, всегда!", "всегда разрешаю", "больше не спрашивай", "не спрашивай больше",
                                  "хватит спрашивать"])
def test_always_words_in_russian(text):
    assert is_always(normalize(text))


@pytest.mark.parametrize("text", ["да", "нет", "всегда нет", "не всегда", "спрашивай всегда", "да давай"])
def test_not_always_in_russian(text):
    assert not is_always(normalize(text))


@pytest.mark.parametrize("text, expected", [("always", True), ("Yes, always.", True), ("don't ask again", True),
                                            ("stop asking", True), ("always allow it", True), ("yes", False),
                                            ("no", False), ("not always", False), ("ask me always", False)])
def test_always_words_in_english(text, expected):
    i18n.set_language("en", "auto")
    assert is_always(normalize(text)) is expected


def test_always_runs_now_and_never_asks_again(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    w.bundle.memory.save("preference", "браузер", "Firefox")
    question = say(w, "uzi", "удали сохранённое воспоминание")
    assert "«всегда»" in question and len(w.bundle.memory.all()) == 2
    said = answer(w, "всегда")
    assert len(w.bundle.memory.all()) == 1
    assert "Вернуть вопрос можно в разделе «Разрешения»." in said
    assert rule(w, "memory.delete") is Rule.ALLOW
    assert w.settings.productivity.always == ["memory.delete"]
    assert w.settings.productivity.rules == {"memory.delete": "allow"}
    entry = w.assistant.activity.recent(5)[0]
    assert (entry.tool, entry.decision, entry.ok) == ("memory.delete", "ran", True)
    assert any(e.decision == "confirmed" and "всегда" in e.note for e in w.assistant.activity.recent(5))
    say(w, "uzi", "удали сохранённое воспоминание")  # no question this time
    assert w.bundle.memory.all() == [] and w.assistant._pending_confirm is None


def test_the_always_chip_is_offered_only_where_it_can_be_kept(w):
    chips = []
    real = w.assistant._say
    w.assistant._say = lambda text, kind, **kw: (chips.append(kw.get("chips")), real(text, kind, **kw))
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "удали сохранённое воспоминание")
    assert [c["label"] for c in chips[-1]] == ["Да", "Всегда", "Нет"]
    answer(w, "нет")
    w.knowledge.remember("я люблю кофе")
    question = say(w, "uzi", "забудь всё обо мне")  # HIGH: never "always"
    assert [c["label"] for c in chips[-1]] == ["Да", "Нет"] and "«всегда»" not in question


def test_always_on_an_action_that_cannot_be_undone_runs_once_and_asks_again(w):
    w.knowledge.remember("я люблю кофе")
    say(w, "uzi", "забудь всё обо мне")
    said = answer(w, "всегда")
    assert w.knowledge.facts == []
    assert "Такое я спрашиваю каждый раз" in said
    assert rule(w, "memory.forget_all") is Rule.ASK and w.settings.productivity.always == []
    w.knowledge.remember("я люблю чай")
    assert "?" in say(w, "uzi", "забудь всё обо мне")


def test_always_in_english(w):
    i18n.set_language("en", "auto")
    w.settings.ui.language = "en"
    w.bundle.memory.save("preference", "editor", "VS Code")
    question = say(w, "uzi", "delete the last memory")
    assert "“always”" in question
    said = answer(w, "always")
    assert w.bundle.memory.all() == [] and "Permissions page" in said
    assert rule(w, "memory.delete") is Rule.ALLOW


# ---------------------------------------------------------------------- F3: rules only get looser in Settings

@pytest.mark.parametrize("phrase", ["разреши всё", "делай всё без спроса", "не спрашивай больше", "отключи подтверждения",
                                    "разреши удалять файлы без спроса", "разреши удалять файлы"])
def test_loosening_by_voice_is_refused_and_opens_the_permissions_page(w, phrase):
    before = dict(w.assistant.permissions.rules)
    said = say(w, "uzi", phrase)
    assert "только в окне настроек" in said
    assert w.opened == ["permissions"]
    assert w.assistant.permissions.rules == before
    entry = w.assistant.activity.recent(1)[0]
    assert (entry.tool, entry.decision) == ("assistant.rules", "blocked")


def test_the_cloud_is_turned_on_only_in_settings(w):
    said = say(w, "uzi", "включи облако")
    assert "Облачный режим включается только в окне настроек" in said and w.opened == ["permissions"]
    assert w.settings.agent.backend == "local"


def test_tightening_by_voice_works(w):
    said = say(w, "uzi", "никогда не удаляй файлы")
    assert rule(w, "files.delete") is Rule.NEVER
    assert "удалять файлы я больше не буду" in said
    assert w.settings.productivity.rules["files.delete"] == "never"
    assert "Я и так спрашиваю, прежде чем перемещать файлы." in say(w, "uzi", "спрашивай перед тем как перемещать файлы")
    w.assistant.permissions.set_rule(w.registry.get("files.move"), Rule.ALLOW)
    w.settings.productivity.always = ["files.move"]
    said = say(w, "uzi", "спрашивай перед тем как перемещать файлы")
    assert rule(w, "files.move") is Rule.ASK and "буду спрашивать" in said
    assert w.settings.productivity.always == []


def test_tightening_and_loosening_in_english(w):
    i18n.set_language("en", "auto")
    said = say(w, "uzi", "never delete files")
    assert rule(w, "files.delete") is Rule.NEVER and "won't delete files" in said
    said = say(w, "uzi", "allow everything")
    assert "only get looser in the Settings window" in said and w.opened == ["permissions"]
    say(w, "uzi", "turn on cloud mode")
    assert w.opened == ["permissions", "permissions"]


@pytest.mark.parametrize("phrase, expected", [
    ("never delete files", "никогда не удаляй файлы"),
    ("never shut down the computer", "никогда не выключай компьютер"),
    ("always ask before moving files", "спрашивай перед тем как перемещать файлы"),
    ("allow everything", "разреши всё без спроса"),
    ("stop asking me", "разреши всё без спроса"),
    ("turn on cloud mode", "включи облако"),
    ("switch to claude", "включи облако"),
])
def test_english_rule_phrases(phrase, expected):
    assert english.to_russian(phrase) == expected


@pytest.mark.parametrize("phrase", ["switch to uzi", "turn on the music", "use dark mode", "go to youtube", "never mind",
                                    "run notepad", "do it"])
def test_english_rule_phrases_leave_other_commands_alone(phrase):
    assert rules_voice.english_phrase(phrase) is None


def test_a_refused_rule_change_never_reaches_a_drone_switch(w):
    say(w, "uzi", "переключись на клода")
    assert w.opened == ["permissions"] and w.assistant.character.id == "uzi"


# ---------------------------------------------------------------------- F5: what she remembers

def test_memory_is_one_sentence_and_opens_the_memory_window(w):
    for fact in ("пользователя зовут Сардор", "я люблю кофе", "мой проект называется AeroCash", "я встаю в семь"):
        w.knowledge.remember(fact)
    said = say(w, "uzi", "что ты обо мне знаешь")
    review = "Тебя зовут Сардор. Я помню 4 вещи, последняя — «я встаю в семь». Всё это в окне «Память», там любое можно забыть."
    lead = said[: said.index(review)].strip()
    assert lead in lines_for("uzi")["memory_review"]  # her lead-in (voicelines/v3.py), then the review word for word
    assert said.endswith(review) and ";" not in said and w.opened == ["memory"]


def test_the_memory_review_lead_is_hers_in_english_too(w):
    i18n.set_language("en", "auto")
    w.knowledge.remember("I like coffee")
    said = say(w, "uzi", "what do you know about me")
    assert said.split(" I remember")[0].strip() in lines_for("uzi", "en")["memory_review"] or said.startswith("I remember")


def test_whats_my_name_is_only_the_name(w):
    assert say(w, "uzi", "как меня зовут") == "Как тебя зовут, я пока не знаю. Скажи: «меня зовут …»."
    w.knowledge.remember("пользователя зовут Сардор")
    assert say(w, "uzi", "как меня зовут").startswith("Тебя зовут Сардор.")  # her remark on a repeat may follow
    assert w.opened == []


def test_the_memory_list_is_one_sentence_too(w):
    w.knowledge.remember("я люблю кофе")
    w.bundle.memory.save("preference", "редактор", "VS Code")
    said = say(w, "uzi", "что ты помнишь")
    assert "Я помню 2 вещи" in said and ";" not in said and w.opened == ["memory"]


def test_the_model_still_sees_every_fact():
    from dronedesk.agent.loop import observation
    from dronedesk.knowledge import Knowledge
    from dronedesk.tools import build_registry

    knowledge = Knowledge(None, time.time)
    for fact in ("я люблю кофе", "я встаю в семь"):
        knowledge.remember(fact)
    registry = build_registry(aliases=None, screenshot_dir=".", knowledge=knowledge)
    result = registry.execute("memory.recall", {})
    seen = observation(registry.get("memory.recall"), result)
    assert "я люблю кофе" in seen and "я встаю в семь" in seen


def test_n_speaks_of_himself_as_a_he(w):
    said = say(w, "n", "что ты обо мне знаешь")
    assert "не запоминал." in said or "не запоминал " in said


def test_memory_review_in_english():
    i18n.set_language("en", "auto")
    text = journal.memory_review(["пользователя зовут Sardor", "i love coffee"])
    assert text.startswith("Your name is Sardor. I remember 2 things about you; the newest is “i love coffee”.")
    assert not i18n.has_russian(text)
    assert journal.name_answer(["пользователя зовут Сардор"]) == "Your name is “Сардор”."


# ---------------------------------------------------------------------- F6: the journal

def entry(at, decision, ok=True, tool="timer.set"):
    return Entry(at, "command", tool, decision, ok, "")


def test_day_summary_counts_only_today():
    now = time.mktime((2026, 12, 25, 15, 0, 0, 0, 0, -1))
    rows = [entry(now - 60, "ran"), entry(now - 120, "ran"), entry(now - 180, "asked"), entry(now - 200, "declined"),
            entry(now - 300, "blocked", False, "files.delete"), entry(now - 86400 * 2, "ran")]
    text = journal.day_summary(rows, lambda tool: "удалить файл в корзину" if tool == "files.delete" else "", now)
    assert text == ("Сегодня я выполнила 2 действия, 1 раз спросила разрешения, 1 раз услышала «нет» и 1 действие не "
                    "сделала, потому что «удалить файл в корзину» стоит на «Никогда». Подробности — в журнале.")
    assert journal.day_summary([], lambda t: "", now) == "Сегодня я ещё ничего не делала."


def test_day_summary_in_english():
    i18n.set_language("en", "auto")
    now = time.mktime((2026, 12, 25, 15, 0, 0, 0, 0, -1))
    text = journal.day_summary([entry(now - 60, "ran"), entry(now - 70, "failed", False)], lambda t: "", now)
    assert text == "Today I did 1 thing and failed 1 time. The details are in the Activity log."


@pytest.mark.parametrize("n, word", [(1, "вещь"), (2, "вещи"), (5, "вещей"), (11, "вещей"), (21, "вещь"), (24, "вещи"),
                                     (112, "вещей")])
def test_plural(n, word):
    assert journal.plural(n, "вещь", "вещи", "вещей") == word


def test_what_did_you_do_today_opens_the_activity_page(w):
    w.bundle.memory.save("preference", "редактор", "VS Code")
    say(w, "uzi", "поставь таймер на 5 минут")
    say(w, "uzi", "никогда не удаляй файлы")
    said = say(w, "uzi", "что ты сегодня сделала")
    assert said.startswith("Сегодня я выполнила") or "Сегодня я выполнила" in said
    assert "Подробности — в журнале." in said and w.opened == ["activity"]


@pytest.mark.parametrize("phrase", ["что ты сегодня сделала", "что ты делала сегодня", "что ты сегодня сделал",
                                    "журнал действий", "покажи журнал"])
def test_journal_phrases(w, phrase):
    say(w, "uzi", phrase)
    assert w.opened == ["activity"]


@pytest.mark.parametrize("phrase", ["what did you do today", "what have you done today", "show your activity log",
                                    "open the journal"])
def test_journal_phrases_in_english(phrase):
    assert english.to_russian(phrase) == "что ты сегодня сделала"


def test_the_users_own_day_is_still_theirs(w):
    """"Что я сегодня сделал" stays the user's day summary, not her journal."""
    say(w, "uzi", "что я сегодня сделал")
    assert w.opened == []
