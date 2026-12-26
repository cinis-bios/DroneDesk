"""IDEAS_PLAN item 2: the morning brief by voice ("доброе утро" / "good morning") and the automatic one at her first call
of the morning. Real: engine, assistant, registry, productivity tools, SQLite in memory. MOCKED: as in
test_productivity_acceptance (clock Friday 2026-11-06 10:00, Google behind a fake HTTP backend, speaker, microphone)."""

import datetime as dt
import re

import pytest

from dronedesk import i18n
from dronedesk.assistant import State
from dronedesk.commands.engine import Engine
from dronedesk.commands.outcomes import Call

from test_productivity_acceptance import NOW, TODAY, say, tools, world  # noqa: F401 - world is the fixture
from test_english import Resolver as EnglishResolver


def brief(w):
    result = w.registry.execute("briefing.morning", {})
    assert result.ok
    return result


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def add_day(w):
    at = lambda h, m=0: dt.datetime.combine(TODAY, dt.time(h, m)).timestamp()  # noqa: E731
    w.schedule.add(at(9), "планёрка")  # already over at 10:00: not in the brief
    w.schedule.add(at(12, 30), "встреча с Пете")
    w.bundle.reminders.add(at(18), "позвонить маме")
    w.knowledge.add_task("написать отчёт")
    w.knowledge.add_task("купить хлеб")


def test_good_morning_runs_the_brief(world):
    add_day(world)
    reply = say(world, "n", "доброе утро")
    assert tools(world) == ["briefing.morning"]
    assert "в 12:30 встреча с Пете" in reply and "в 18:00 позвонить маме" in reply


def test_the_brief_is_four_sentences_at_most_and_only_what_is_stored(world):
    add_day(world)
    for n in range(4):  # more plans than it names
        world.bundle.reminders.add(NOW + 3600 * (n + 1) + 60, f"дело {n}")
    result = brief(world)
    said = sentences(result.say)
    assert len(said) <= 4
    assert said[0] == "Доброе утро."
    assert "планёрка" not in result.say  # over before the brief
    assert "и ещё" in result.say
    assert "Открытых задач: 2, первая — написать отчёт." in said
    assert not re.search(r"погод|градус|дожд|солн", result.say)  # no weather: there is no local source of it


def test_an_empty_day_is_said_plainly(world):
    world.services.calendar_day = None  # no Google either
    result = brief(world)
    assert result.say == "Доброе утро. Сегодня ничего не запланировано, открытых задач нет."


def test_overdue_reminders_are_counted(world):
    world.services.calendar_day = None
    world.bundle.reminders.add(NOW + 60, "старое")
    world.clock.now += 600
    result = brief(world)
    assert "Просрочено напоминаний: 1." in result.say


def test_a_greeting_with_more_after_it_is_still_a_greeting(world):
    say(world, "n", "доброе утро, как дела")
    assert "briefing.morning" not in tools(world)


@pytest.mark.parametrize("phrase", ["утренняя сводка", "дай мне утреннюю сводку", "с добрым утром"])
def test_other_russian_ways_to_ask(world, phrase):
    say(world, "n", phrase)
    assert tools(world) == ["briefing.morning"]


@pytest.mark.parametrize("phrase", ["good morning", "morning brief", "give me my morning briefing"])
def test_english_phrases(phrase):
    i18n.set_language("en", "auto")
    outcome = Engine(EnglishResolver(), clock=lambda: NOW).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "briefing.morning", (phrase, outcome)


def test_the_brief_is_all_english_in_english(world):
    add_day(world)
    world.bundle.reminders.add(NOW + 60, "old one")
    world.clock.now += 600
    text = brief(world).say
    i18n.set_language("en", "auto")
    english = i18n.localize(text)
    assert english.startswith("Good morning. Today's plan: ")
    assert "Open tasks: 2, the first is написать отчёт." in english  # the user's own words stay as said
    assert "Overdue reminders: 1." in english
    assert "can't say that" not in english
    one = i18n.localize("Одна открытая задача: buy bread.")
    assert one == "One open task: buy bread."


# ---------------------------------------------------------------- the automatic brief

def bare_call(w):
    w.ran.clear()
    w.assistant.on_final("Эн")


def morning(w, hour=10, on=True, path=None):
    w.settings.calendar.morning_brief = on
    w.assistant.wall = lambda: dt.datetime.combine(TODAY, dt.time(hour, 5)).timestamp()
    w.assistant.brief_path = path
    if w.assistant.character.id != "n":
        from dronedesk.characters import BY_ID
        w.assistant.set_character(BY_ID["n"])


def test_her_first_call_of_the_morning_gives_the_brief_once(world, tmp_path):
    morning(world, path=tmp_path / "brief.txt")
    bare_call(world)
    assert tools(world) == ["briefing.morning"]
    assert (tmp_path / "brief.txt").read_text(encoding="utf-8") == TODAY.isoformat()
    world.assistant.speech_finished()
    world.assistant.sleep()
    world.assistant.activate()
    world.assistant._set(State.WAITING)
    bare_call(world)
    assert tools(world) == []  # once a day
    assert world.assistant.state is State.LISTENING


def test_the_day_is_kept_across_a_restart(world, tmp_path):
    (tmp_path / "brief.txt").write_text(TODAY.isoformat(), encoding="utf-8")
    morning(world, path=tmp_path / "brief.txt")
    bare_call(world)
    assert tools(world) == []


@pytest.mark.parametrize("hour,on", [(4, True), (13, True), (10, False)])
def test_no_automatic_brief_outside_the_morning_or_when_off(world, hour, on):
    morning(world, hour=hour, on=on)
    bare_call(world)
    assert tools(world) == []
    assert world.assistant.state is State.LISTENING


def test_asking_for_it_counts_as_the_days_brief(world):
    morning(world)
    say(world, "n", "доброе утро")
    world.assistant._set(State.WAITING)
    bare_call(world)
    assert tools(world) == []
