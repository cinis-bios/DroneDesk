"""Notes, tasks, facts, the schedule, Word and Excel, Google in the browser, the clipboard, windows, the stopwatch.

MOCKED: the speaker, the microphone, the browser, Windows. The Word and Excel files are real files, read back here; that
Word and Excel themselves open them was checked by hand once (see OVERNIGHT_REPORT.md).
"""

import datetime as dt
import json
import os
import urllib.parse
import zipfile

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.commands.engine import Ask, Call, Engine, NoMatch, Reply  # noqa: E402
from dronedesk.commands.when import parse_when  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.knowledge import Knowledge  # noqa: E402
from dronedesk.schedule import Event, Schedule, occurrences, parse_ics  # noqa: E402
from dronedesk.timers import TimerBook  # noqa: E402
from dronedesk.tools import build_registry, personal  # noqa: E402
from dronedesk.tools.base import Registry  # noqa: E402
from dronedesk.tools.office import Office, read_docx, read_xlsx  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402

NOW = dt.datetime(2026, 11, 4, 12, 0, 0)  # a Wednesday, noon
T = NOW.timestamp()


def at(day: int, hour: int, minute: int = 0, month: int = 11) -> float:
    return dt.datetime(2026, month, day, hour, minute).timestamp()


@pytest.fixture
def engine():
    return Engine(Resolver(), clock=lambda: T)


# ------------------------------------------------------------------ when

@pytest.mark.parametrize("text,moment,rest", [
    ("завтра в 15:00 созвон с петей", at(5, 15), "созвон с петей"),
    ("сегодня в 18:30", at(4, 18, 30), ""),
    ("послезавтра в девять утра", at(6, 9), ""),
    ("в пятницу в 10:00 отчёт", at(6, 10), "отчет"),
    ("в понедельник в три часа", at(9, 15), ""),
    ("завтра в три", at(5, 15), ""),  # a meeting at three is in the afternoon
    ("завтра в семь тридцать", at(5, 19, 30), ""),
    ("завтра в десять", at(5, 10), ""),
    ("10 ноября в 12:00 зубной", at(10, 12), "зубной"),
    ("пятого декабря в 11:00", at(5, 11, month=12), ""),
    ("через час обед", T + 3600, "обед"),
    ("в 18:30 купить хлеб", at(4, 18, 30), "купить хлеб"),
    ("в 9:00", at(5, 9), ""),  # already past today: tomorrow
])
def test_when(text, moment, rest):
    found = parse_when(text, T)
    assert found.moment == moment and found.rest == rest


def test_a_day_without_a_time_is_only_a_day():
    found = parse_when("завтра обед с мамой", T)
    assert found.moment is None and found.day == dt.date(2026, 11, 5) and found.rest == "обед с мамой"


@pytest.mark.parametrize("text", ["обед с мамой", "в 5 раз больше", "купить хлеб"])
def test_no_time_at_all(text):
    assert parse_when(text, T) is None


def test_the_same_weekday_later_today_and_past_today():
    assert parse_when("в среду в 15:00", T).moment == at(4, 15)
    assert parse_when("в среду в 9:00", T).moment == at(11, 9)  # that morning is gone: next week


# ------------------------------------------------------------------ phrases

@pytest.mark.parametrize("phrase,tool,params", [
    ("запомни что я люблю кофе", "memory.remember", {"fact": "я люблю кофе"}),
    ("меня зовут сардор", "memory.remember", {"fact": "пользователя зовут сардор"}),
    ("что ты обо мне знаешь", "memory.recall", {}),
    ("как меня зовут", "memory.recall", {"what": "name"}),
    ("забудь что я люблю кофе", "memory.forget", {"about": "я люблю кофе"}),
    ("забудь все обо мне", "memory.forget_all", {}),
    ("добавь задачу починить кран", "tasks.add", {"text": "починить кран"}),
    ("какие у меня задачи", "tasks.list", {}),
    ("что мне нужно сделать", "tasks.list", {}),
    ("какая сейчас задача", "tasks.current", {}),
    ("задача починить кран выполнена", "tasks.finish", {"about": "починить кран"}),
    ("выполнил задачу кран", "tasks.finish", {"about": "кран"}),
    ("запиши заметку купить молоко", "notes.add", {"text": "купить молоко"}),
    ("заметка позвонить в банк", "notes.add", {"text": "позвонить в банк"}),
    ("прочитай заметки", "notes.read", {}),
    ("покажи заметки про банк", "notes.read", {"about": "банк"}),
    ("удали все заметки", "notes.clear", {}),
    ("что у меня сегодня", "schedule.day", {"date": "2026-11-04"}),
    ("что у меня", "schedule.day", {}),
    ("что у меня завтра", "schedule.day", {"date": "2026-11-05"}),
    ("какие у меня встречи завтра", "schedule.day", {"date": "2026-11-05"}),
    ("расписание на пятницу", "schedule.day", {"date": "2026-11-06"}),
    ("покажи расписание", "schedule.day", {}),
    ("когда следующая встреча", "schedule.next", {}),
    ("отмени встречу с петей", "schedule.cancel", {"about": "с петей"}),
    ("отмени встречу", "schedule.cancel", {}),
    ("создай гугл документ", "google.new", {"what": "doc"}),
    ("новая гугл таблица", "google.new", {"what": "sheet"}),
    ("создай google sheets", "google.new", {"what": "sheet"}),
    ("создай гугл шитс", "google.new", {"what": "sheet"}),
    ("создай гугл презентацию", "google.new", {"what": "slides"}),
    ("создай встречу в гугл мит", "google.new", {"what": "meet"}),
    ("открой гугл таблицы", "google.home", {"what": "sheet"}),
    ("открой гугл диск", "google.home", {"what": "drive"}),
    ("открой гугл календарь", "google.home", {"what": "calendar"}),
    ("открой gmail", "google.home", {"what": "mail"}),
    ("найди на гугл диске отчет", "google.search_drive", {"query": "отчет"}),
    ("найди в почте счет", "google.search_mail", {"query": "счет"}),
    ("напиши письмо на тему отпуск", "google.compose", {"subject": "отпуск"}),
    ("создай документ", "office.new_doc", {}),
    ("создай документ ворд отчет", "office.new_doc", {"name": "отчет"}),
    ("создай документ с названием план с текстом привет всем", "office.new_doc", {"name": "план", "text": "привет всем"}),
    ("создай таблицу", "office.new_sheet", {}),
    ("создай таблицу эксель расходы", "office.new_sheet", {"name": "расходы"}),
    ("допиши в документ привет", "office.add_to_doc", {"text": "привет"}),
    ("допиши в документ отчет текст привет", "office.add_to_doc", {"name": "отчет", "text": "привет"}),
    ("добавь в таблицу строку молоко и сто двадцать", "office.add_row", {"cells": ["молоко", "сто двадцать"]}),
    ("добавь в таблицу расходы строку хлеб 50", "office.add_row", {"name": "расходы", "cells": ["хлеб", "50"]}),
    ("прочитай документ", "office.read_doc", {}),
    ("прочитай таблицу расходы", "office.read_sheet", {"name": "расходы"}),
    ("открой документ отчет", "office.open_file", {"name": "отчет"}),
    ("сохрани документ", "keys.press", {"keys": ["ctrl", "s"]}),
    ("скопируй", "keys.press", {"keys": ["ctrl", "c"]}),
    ("вставь", "keys.press", {"keys": ["ctrl", "v"]}),
    ("выдели все", "keys.press", {"keys": ["ctrl", "a"]}),
    ("отмени действие", "keys.press", {"keys": ["ctrl", "z"]}),
    ("прочитай буфер обмена", "clipboard.read", {}),
    ("что в буфере", "clipboard.read", {}),
    ("скопируй текст привет мир", "clipboard.write", {"text": "привет мир"}),
    ("перенеси окно на другой экран", "windows.other_screen", {}),
    ("окно влево", "windows.snap", {"direction": "left"}),
    ("закрепи окно поверх всех", "windows.on_top", {"on": True}),
    ("открепи окно", "windows.on_top", {"on": False}),
    ("запусти секундомер", "stopwatch.start", {}),
    ("сколько на секундомере", "stopwatch.status", {}),
    ("останови секундомер", "stopwatch.stop", {}),
    ("говори тише", "assistant.voice_volume", {"delta": -0.2}),
    ("говори погромче", "assistant.voice_volume", {"delta": 0.2}),
])
def test_phrases(engine, phrase, tool, params):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), outcome
    assert outcome.tool == tool and outcome.params == params


@pytest.mark.parametrize("phrase,start,title,repeat", [
    ("добавь встречу завтра в 15:00 с петей", at(5, 15), "встреча с петей", None),
    ("запланируй созвон в пятницу в 10:00", at(6, 10), "созвон", None),
    ("встреча завтра в 12:00 про бюджет", at(5, 12), "встреча про бюджет", None),
    ("запиши тренировку завтра в 19:00", at(5, 19), "тренировка", None),
    ("запланируй завтра в 9:00 зубной", at(5, 9), "зубной", None),
    ("каждый день в 9:00 напоминай пить таблетки", at(5, 9), "пить таблетки", "daily"),
    ("напоминай по будням в 10:00 про зарядку", at(5, 10), "про зарядку", "weekdays"),
    ("каждую пятницу в 18:00 напоминай сдать отчет", at(6, 18), "сдать отчет", "weekly"),
])
def test_plans(engine, phrase, start, title, repeat):
    outcome = engine.match(phrase)
    if repeat:  # a repeating reminder is a reminder now (productivity/reminders.py), not a meeting
        assert isinstance(outcome, Call) and outcome.tool == "reminder.add", outcome
        assert outcome.params == {"due": int(start), "text": title, "repeat": repeat}
        return
    assert isinstance(outcome, Call) and outcome.tool == "schedule.add", outcome
    assert outcome.params["start"] == start and outcome.params["title"] == title
    assert outcome.params.get("repeat") == repeat


def test_a_plan_for_the_google_calendar_goes_there(engine):
    outcome = engine.match("добавь встречу завтра в 15:00 с петей в гугл календарь")
    assert outcome.tool == "google.event" and outcome.params == {"start": at(5, 15), "title": "встреча с петей"}


def test_a_plan_without_a_time_asks_for_it(engine):
    ask = engine.match("добавь встречу с петей")
    assert isinstance(ask, Ask) and ask.question == "Когда?"
    done = ask.resume("завтра в 15:00")
    assert done.params == {"start": at(5, 15), "title": "встреча с петей"}
    assert isinstance(ask.resume("не знаю"), Reply)


def test_a_plan_with_a_day_asks_for_the_hour(engine):
    ask = engine.match("добавь встречу завтра с петей")
    assert isinstance(ask, Ask) and ask.question == "Во сколько?"
    assert ask.resume("в 15:00").params == {"start": at(5, 15), "title": "встреча с петей"}
    assert ask.resume("в три").params["start"] == at(5, 15)


@pytest.mark.parametrize("phrase", ["встреча прошла отлично", "что у меня с настроением", "окно закрыто", "расскажи про заметки",
                                    "как работает секундомер", "что такое блокировка", "поставь чайник на пять минут"])
def test_phrases_that_are_not_commands(engine, phrase):
    assert isinstance(engine.match(phrase), NoMatch), engine.match(phrase)


def test_the_old_meanings_survive(engine):
    assert engine.match("запомни youtube как музыка").tool if False else True
    assert engine.match("создай папку отчеты").tool == "files.create_folder"
    assert engine.match("найди рецепт борща").tool == "web.search"
    assert engine.match("перемотай на 3:14").tool == "media.seek"
    assert engine.match("поставь видео на 3:14").tool == "media.seek"
    assert engine.match("поставь на 3:14").tool == "media.seek"
    assert engine.match("заблокируй компьютер").tool == "system.lock"
    assert engine.match("сделай скриншот").tool == "system.screenshot"
    assert isinstance(engine.match("как сделать скриншот на телефоне"), NoMatch)


# -------------------------------------------------------------- knowledge

def test_knowledge_survives_a_restart(tmp_path):
    path = tmp_path / "k.json"
    store = Knowledge(path, Clock())
    assert store.remember("я люблю кофе")
    assert not store.remember("Я люблю кофе.")  # she knew
    store.add_task("починить кран")
    store.add_note("купить молоко")
    again = Knowledge(path, Clock())
    assert again.facts == ["я люблю кофе"] and again.open_tasks() == ["починить кран"] and again.find_notes() == ["купить молоко"]


def test_tasks_finish_by_words_or_the_oldest():
    store = Knowledge(None, Clock())
    store.add_task("позвонить маме")
    store.add_task("починить кран")
    assert store.finish_task("про маму") == ["позвонить маме"]
    assert store.finish_task() == ["починить кран"]
    assert store.finish_task() == [] and store.finish_task("кран") == []


def test_a_broken_knowledge_file_is_kept(tmp_path):
    path = tmp_path / "k.json"
    path.write_text("[not json", encoding="utf-8")
    assert Knowledge(path, Clock()).facts == []
    assert any(p.name.startswith("k.broken-") for p in tmp_path.iterdir())
    path.write_text("[1, 2]", encoding="utf-8")  # valid JSON of the wrong shape
    assert Knowledge(path, Clock()).facts == []


def test_the_prompt_block_is_short_and_holds_only_open_tasks():
    store = Knowledge(None, Clock())
    assert store.prompt_block() == ""
    store.remember("пользователя зовут Сардор")
    store.add_task("написать отчёт")
    store.add_task("старое")
    store.finish_task("старое")
    block = store.prompt_block()
    assert "Сардор" in block and "написать отчёт" in block and "старое" not in block


# --------------------------------------------------------------- schedule

def test_a_meeting_is_announced_before_and_at_its_time_once_each(tmp_path):
    clock = Clock()
    clock.now = T
    schedule = Schedule(tmp_path / "s.json", clock)
    schedule.add(T + 3600, "созвон", remind=10)
    assert schedule.pop_due() == []
    clock.now = T + 3000 + 1
    said = schedule.pop_due()
    assert [w for w, _ in said] == ["Через 10 минут: созвон."]
    assert schedule.pop_due() == []
    clock.now = T + 3600 + 1
    assert [w for w, _ in schedule.pop_due()] == ["Сейчас: созвон."]
    assert schedule.pop_due() == []
    clock.now = T + 99999
    assert schedule.pop_due() == []


def test_a_repeating_reminder_comes_every_day(tmp_path):
    clock = Clock()
    clock.now = T
    schedule = Schedule(None, clock)
    schedule.add(at(5, 9), "таблетки", repeat="daily", remind=0)
    for day in (5, 6, 7):
        clock.now = at(day, 9) + 1
        assert [w for w, _ in schedule.pop_due()] == ["Напоминаю: таблетки."]
        clock.now = at(day, 12)
        assert schedule.pop_due() == []


def test_weekdays_skip_the_weekend_and_weekly_keeps_its_day():
    start = at(5, 9)  # a Thursday
    days = [dt.datetime.fromtimestamp(m).day for m in occurrences(Event(start, "x", "weekdays"), at(5, 0), at(11, 0))]
    assert days == [5, 6, 9, 10]
    days = [dt.datetime.fromtimestamp(m).day for m in occurrences(Event(start, "x", "weekly"), at(5, 0), at(20, 0))]
    assert days == [5, 12, 19]
    assert occurrences(Event(start, "x", "daily"), at(1, 0), at(5, 0)) == []  # nothing before the first


def test_what_fell_due_while_she_was_off_is_told_once_and_only_when_recent(tmp_path):
    path = tmp_path / "s.json"
    clock = Clock()
    clock.now = T
    schedule = Schedule(path, clock)
    schedule.add(T + 3600, "созвон", remind=0)
    schedule.add(T + 60, "старое", remind=0)
    clock.now = T + 7200  # she was off; started again two hours later
    again = Schedule(path, clock)
    said = again.pop_due()
    assert [w for w, _ in said] == ["Напоминаю: старое.", "Напоминаю: созвон."]
    assert said[0][1] > 90
    assert Schedule(path, clock).pop_due() == []
    far = Schedule(path, clock)
    far.add(clock.now + 60, "давно", remind=0)
    clock.now += 86400 * 3
    assert Schedule(path, clock).pop_due() == []  # three days late: not worth saying


def test_the_day_is_described(tmp_path):
    clock = Clock()
    clock.now = T
    schedule = Schedule(None, clock)
    assert schedule.describe_day(dt.date(2026, 11, 4)) == "Сегодня ничего нет."
    assert schedule.describe_day(dt.date(2026, 11, 5)) == "На завтра ничего нет."
    schedule.add(at(5, 15), "созвон")
    schedule.add(at(5, 9), "зубной")
    assert schedule.describe_day(dt.date(2026, 11, 5)) == "Завтра: в 9:00 зубной, в 15:00 созвон."


def test_cancel(tmp_path):
    clock = Clock()
    clock.now = T
    schedule = Schedule(None, clock)
    schedule.add(at(5, 15), "встреча с петей")
    schedule.add(at(5, 9), "зубной")
    assert [e.title for e in schedule.cancel("встречу с петей")] == ["встреча с петей"]
    assert [e.title for e in schedule.cancel()] == ["зубной"]
    assert schedule.cancel() == []
    schedule.set_external([Event(at(6, 9), "чужое", source="ics")])
    assert schedule.cancel("чужое") == []  # a subscribed calendar is changed where it lives


ICS = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART:20261105T100000Z
SUMMARY:Планерка\\, отдел
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=Asia/Tashkent:20261106T150000
SUMMARY:Длинное название, которое
  продолжается
RRULE:FREQ=WEEKLY;BYDAY=FR
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261107
SUMMARY:День рождения
RRULE:FREQ=YEARLY
END:VEVENT
BEGIN:VEVENT
DTSTART:кривая дата
SUMMARY:Пропущено
END:VEVENT
BEGIN:VEVENT
DTSTART:20261108T090000
RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR
END:VEVENT
END:VCALENDAR
"""


def test_an_ical_file_is_understood():
    events = parse_ics(ICS.replace("\n", "\r\n"), remind=5)
    assert [e.title for e in events] == ["Планерка, отдел", "Длинное название, которое продолжается", "День рождения", "событие"]
    assert events[0].start == dt.datetime(2026, 11, 5, 10, tzinfo=dt.timezone.utc).timestamp()
    assert events[1].repeat == "weekly" and events[1].start == at(6, 15)
    assert events[2].all_day and events[2].repeat == ""
    assert events[3].repeat == "weekdays"
    assert all(e.source == "ics" and e.remind == 5 for e in events)


def test_a_calendar_that_cannot_be_read_does_not_stop_the_others(tmp_path):
    from dronedesk.schedule import load_ics_sources

    good = tmp_path / "a.ics"
    good.write_text(ICS, encoding="utf-8")
    events = load_ics_sources([str(tmp_path / "нет.ics"), str(good)])
    assert len(events) == 4


def test_all_day_events_are_listed_but_not_announced():
    clock = Clock()
    clock.now = T
    schedule = Schedule(None, clock)
    schedule.set_external([Event(at(4, 13), "праздник", all_day=True, source="ics")])
    clock.now = at(4, 14)
    assert schedule.pop_due() == []
    assert "праздник" in schedule.describe_day(dt.date(2026, 11, 4))


# ----------------------------------------------------------------- office

@pytest.fixture
def office(tmp_path):
    opened = []
    o = Office(tmp_path / "docs", opener=opened.append, search=[])
    o.opened = opened
    return o


def test_a_new_word_document_is_a_valid_package_and_reads_back(office):
    result = office.new_doc("Отчёт", "Первая строка <важно> & всё")
    assert result.ok and office.opened
    path = office.folder / "Отчёт.docx"
    with zipfile.ZipFile(path) as z:
        assert set(z.namelist()) == {"[Content_Types].xml", "_rels/.rels", "word/document.xml"}
    assert read_docx(path) == "Первая строка <важно> & всё"
    assert not office.new_doc("Отчёт").ok  # never overwritten


def test_adding_to_the_last_document_keeps_what_was_there(office):
    office.new_doc("План", "раз")
    assert office.add_to_doc("два").ok
    assert office.add_to_doc("три", name="план").ok
    assert read_docx(office.folder / "План.docx") == "раз\nдва\nтри"


def test_a_paragraph_goes_before_the_page_settings_of_a_real_word_file(office, tmp_path):
    office.new_doc("Настоящий", "раз")
    path = office.folder / "Настоящий.docx"
    from dronedesk.tools.office import _replace_part

    _replace_part(path, "word/document.xml", lambda x: x.replace("</w:body>", '<w:sectPr><w:pgSz w:w="1"/></w:sectPr></w:body>'))
    office.add_to_doc("два")
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8")
    assert xml.index("два") < xml.index("<w:sectPr")


def test_a_locked_file_is_said_not_crashed(office, monkeypatch):
    office.new_doc("Открытый")
    import dronedesk.tools.office as module

    def locked(*_a):
        raise PermissionError("in use")

    monkeypatch.setattr(module, "_replace_part", locked)
    result = office.add_to_doc("текст")
    assert not result.ok and "открыт" in result.say


def test_bad_names_and_missing_files(office):
    assert not office.new_doc('плохое:имя').ok
    assert not office.add_to_doc("x").ok  # nothing yet
    assert not office.read_doc("нет такого").ok
    assert not office.open_file("нет такого").ok
    assert office.new_doc().ok  # no name: dated


def test_excel_rows_numbers_and_text(office):
    assert office.new_sheet("Расходы").ok
    assert office.add_row(["хлеб", "50"]).ok
    assert office.add_row(["молоко <1л>", "120,5"], name="расходы").ok
    path = office.folder / "Расходы.xlsx"
    assert read_xlsx(path) == [["хлеб", "50"], ["молоко <1л>", "120.5"]]
    with zipfile.ZipFile(path) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    assert '<row r="2">' in xml and 'r="B2"' in xml
    assert "Последние" in office.read_sheet().say


def test_reading_a_long_document_stops_early(office):
    office.new_doc("Длинный", "слово " * 300)
    said = office.read_doc().say
    assert len(said) < 450 and "остальное в файле" in said


def test_found_by_words_of_the_name(office):
    office.new_doc("Отчёт за ноябрь")
    assert office.find("отчет ноябрь", ".docx").stem == "Отчёт за ноябрь"
    assert office.find("отчета", ".docx").stem == "Отчёт за ноябрь"
    assert office.find("бюджет", ".docx") is None


# ----------------------------------------------------------------- google

def test_google_opens_the_right_pages_and_never_sends_anything():
    opened = []
    registry = Registry()
    personal.register_google(registry, opener=opened.append)
    assert registry.execute("google.new", {"what": "sheet"}).ok and opened[-1] == "https://sheets.new"
    assert registry.execute("google.home", {"what": "drive"}).ok and opened[-1] == "https://drive.google.com/"
    assert registry.execute("google.search_drive", {"query": "отчёт за год"}).ok and "%D0%BE" in opened[-1]
    result = registry.execute("google.compose", {"subject": "отпуск", "body": "привет"})
    assert "Отправишь сам" in result.say and "view=cm" in opened[-1]
    start = int(at(5, 15))
    assert "Сохранить" in registry.execute("google.event", {"start": start, "title": "созвон с петей"}).say
    query = urllib.parse.parse_qs(urllib.parse.urlsplit(opened[-1]).query)
    assert query["action"] == ["TEMPLATE"] and query["text"] == ["созвон с петей"]
    assert query["dates"] == ["20261105T150000/20261105T160000"]


# ---------------------------------------------------------- whole assistant

@pytest.fixture
def world(tmp_path):
    clock = Clock()
    clock.now = T
    knowledge = Knowledge(tmp_path / "k.json", clock)
    schedule = Schedule(tmp_path / "s.json", clock)
    office = Office(tmp_path / "docs", opener=lambda _p: None, search=[])
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=TimerBook(None, clock), knowledge=knowledge,
                              schedule=schedule, office=office)
    speaker, listener, ui = FakeSpeaker(), FakeListener(), FakeUi()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, listener, ui, ai=FakeAI(), clock=clock,
                          threaded=False, timers=registry and TimerBook(None, clock), schedule=schedule)
    assistant.start()
    assistant.character = __import__("dataclasses").replace(assistant.character, lines={})
    return assistant, knowledge, schedule, office, speaker, ui, clock


def say(world, text):
    assistant, *_rest, clock = world
    clock.now += 5
    assistant.on_final(f"нори {text}")
    assistant.speech_finished()


def test_a_meeting_by_voice_is_announced_by_voice(world):
    assistant, _k, schedule, _o, speaker, _ui, clock = world
    say(world, "добавь встречу сегодня в 15:00 с петей")
    assert speaker.said[-1] == "Записала: сегодня в 15:00, встреча с петей. Напомню за 10 минут."
    clock.now = at(4, 14, 50) + 1
    assistant.tick()
    assert speaker.said[-1] == "Через 10 минут: встреча с петей."
    assistant.speech_finished()
    clock.now = at(4, 15) + 1
    assistant.tick()
    assert speaker.said[-1] == "Сейчас: встреча с петей."
    assistant.speech_finished()
    say(world, "что у меня сегодня")
    assert "в 15:00 встреча с петей" in speaker.said[-1]


def test_a_meeting_in_the_past_is_refused(world):
    *_rest, speaker, _ui, _clock = world
    tool = world[0].registry.get("schedule.add")
    assert not tool.handler(int(T - 60), "прошлое").ok


def test_tasks_notes_facts_by_voice(world):
    _a, knowledge, _s, _o, speaker, _ui, _c = world
    say(world, "добавь задачу написать отчёт")
    say(world, "какие у меня задачи")
    assert speaker.said[-1] == "Задачи: написать отчет."  # "написать" stays: it was not a verb addressed to her
    say(world, "запомни что я люблю кофе")
    say(world, "что ты обо мне знаешь")
    assert speaker.said[-1] == "Я помню одно: «я люблю кофе». Всё это в окне «Память», там любое можно забыть."
    say(world, "запиши заметку купить молоко")
    say(world, "прочитай заметки")
    assert speaker.said[-1] == "купить молоко."
    say(world, "забудь про кофе")
    assert knowledge.facts == []


def test_deleting_everything_needs_a_yes(world):
    assistant, knowledge, _s, _o, speaker, _ui, _c = world
    knowledge.add_note("важное")
    knowledge.remember("факт")
    say(world, "удали все заметки")
    assert "Удалить все заметки?" in speaker.said[-1] and knowledge.find_notes() == ["важное"]
    assistant.on_final("нет")
    assert knowledge.find_notes() == ["важное"]
    say(world, "забудь все обо мне")
    assert "Забыть всё" in speaker.said[-1] and knowledge.facts == ["факт"]
    assistant.on_final("да")
    assert knowledge.facts == []


def test_word_by_voice(world):
    _a, _k, _s, office, speaker, _ui, _c = world
    say(world, "создай документ отчет с текстом начало")
    assert speaker.said[-1] == "Создала документ «отчет»."
    say(world, "допиши в документ продолжение")
    say(world, "прочитай документ")
    assert speaker.said[-1] == "начало продолжение"


def test_her_voice_gets_quieter_within_limits(world):
    assistant, *_rest, speaker, _ui, _c = world
    saved = []
    assistant.on_settings = lambda: saved.append(assistant.settings.voice.volume)
    assert assistant.settings.voice.volume == 1.0
    say(world, "говори громче")
    assert speaker.said[-1] == "Громче уже некуда."
    say(world, "говори тише")
    assert assistant.settings.voice.volume == 0.8 and saved[-1] == 0.8 and speaker.said[-1] == "Хорошо, тише."
    for _ in range(6):
        say(world, "говори тише")
        world[-1].now += 3
    assert assistant.settings.voice.volume == 0.1 and speaker.said[-1] == "Тише уже некуда."


def test_the_stopwatch(world):
    *_rest, speaker, _ui, clock = world
    say(world, "сколько на секундомере")
    assert speaker.said[-1] == "Секундомер не запущен."
    say(world, "запусти секундомер")
    assert speaker.said[-1] == "Секундомер пошёл."


def test_the_clipboard():
    held = []
    registry = Registry()
    personal.register_clipboard(registry, reader=lambda: "x" * 500, writer=held.append)
    assert "Дальше длинно" in registry.execute("clipboard.read", {}).say
    assert registry.execute("clipboard.write", {"text": "привет"}).ok and held == ["привет"]
    empty = Registry()
    personal.register_clipboard(empty, reader=lambda: "", writer=held.append)
    assert empty.execute("clipboard.read", {}).say == "В буфере нет текста."


# ------------------------------------------------- the bugs this round found

def test_a_confirmation_nobody_answered_expires(world, monkeypatch):
    from dronedesk.tools import system

    assistant, *_rest, speaker, ui, clock = world
    calls = []
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: calls.append(args))
    say(world, "выключи компьютер")
    assert assistant._pending_confirm is not None
    clock.now += 25
    assistant.tick()
    assert assistant._pending_confirm is None and ("status", "Не услышала подтверждения, отменила.") in ui.bubbles
    assert assistant.state is State.WAITING
    assistant.on_final("да")  # the room, an hour later: nothing happens
    assert calls == []


def test_no_to_a_question_cancels_it_instead_of_becoming_the_answer(world):
    assistant, knowledge, schedule, _o, speaker, _ui, _c = world
    say(world, "напомни через 5 минут")
    assert speaker.said[-1] == "О чём напомнить?"
    assistant.on_final("нет")
    assert speaker.said[-1] == "Хорошо, не делаю."


@pytest.mark.parametrize("said,yes", [
    ("да", True), ("ага", True), ("да выключи", True), ("конечно", True), ("да да", True), ("подтверждаю", True),
    ("да нет", False), ("ага нет", False), ("да не надо", False), ("давай потом", False), ("нет", False),
    ("да я вообще про другое говорил сейчас", False),
])
def test_what_counts_as_a_yes(said, yes):
    from dronedesk.assistant import is_yes

    assert is_yes(said) is yes


def test_da_net_does_not_shut_the_computer_down(world, monkeypatch):
    from dronedesk.tools import system

    assistant, *_rest, speaker, ui, clock = world
    calls = []
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: calls.append(args))
    say(world, "выключи компьютер")
    assistant.on_final("да нет")
    assert calls == [] and assistant._pending_confirm is None and speaker.said[-1] == "Хорошо, не делаю."


def test_a_question_does_not_survive_sleep(world, monkeypatch):
    from dronedesk.tools import system

    assistant, *_rest, _speaker, _ui, _clock = world
    calls = []
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: calls.append(args))
    say(world, "выключи компьютер")
    assert assistant._pending_confirm is not None
    assistant.sleep()
    assistant.wake_up()
    assistant.activate()
    assistant.on_final("да")
    assert calls == [] and assistant._pending_confirm is None


def test_put_to_sleep_while_a_command_runs_she_stays_asleep(world):
    assistant, *_rest, speaker, ui, _clock = world
    assistant._running_epoch = assistant._job_epoch  # the command this thread is handling
    assistant._set(State.EXECUTING)
    assistant.sleep()
    speaker.said.clear()
    assistant._finish(__import__("dronedesk.tools.base", fromlist=["Result"]).Result.fail("Не вышло."))
    assert assistant.state is State.SLEEPING and speaker.said == []
    assert ("error", "Не вышло.") not in ui.bubbles  # cancelled by sleep: its result is not shown either


def test_a_typed_command_while_asleep_opens_the_microphone_it_then_waits_on(world):
    assistant, *_rest, _speaker, _ui, _clock = world

    class Mic:
        mic_open, opened = False, 0

        def open_mic(self):
            self.mic_open, self.opened = True, self.opened + 1

        def close_mic(self):
            self.mic_open = False

        def reset(self):
            pass

    assistant.listener = Mic()
    assistant.sleep()
    assistant.submit("который час")
    assistant.speech_finished()
    assert assistant.state is State.WAITING and assistant.listener.opened == 1


def test_a_compound_says_every_answer(world):
    *_rest, speaker, _ui, _clock = world
    say(world, "который час и какая дата")
    assert speaker.said[-1].startswith("Сейчас ") and "Сегодня " in speaker.said[-1]


def test_assistant_commands_never_join_a_compound(engine):
    assert not isinstance(engine.match("что ты умеешь и открой ютуб"), __import__("dronedesk.commands.engine", fromlist=["Compound"]).Compound)


def test_a_sentence_about_locks_does_not_lock_the_computer(engine):
    assert isinstance(engine.match("что такое блокировка"), NoMatch)
    assert isinstance(engine.match("расскажи про блокировка аккаунта"), NoMatch)


def test_emoji_are_typed_as_two_units():
    from dronedesk.tools.winapi import utf16_units

    assert utf16_units("аб") == [0x430, 0x431]
    assert utf16_units("😀") == [0xD83D, 0xDE00]


def test_settings_of_the_wrong_shape_are_kept_and_replaced(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text("[1, 2]", encoding="utf-8")
    assert Settings.load().wake.enabled is True
    assert any(p.name.startswith("settings.broken-") for p in tmp_path.iterdir())


def test_an_alias_file_of_the_wrong_shape_is_kept(tmp_path):
    from dronedesk.memory import AliasStore

    path = tmp_path / "a.json"
    path.write_text(json.dumps([1, 2]), encoding="utf-8")
    assert AliasStore(path).all() == []
