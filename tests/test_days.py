"""docs/IDEAS_PLAN.md item 8, remembers your day: dated notes from conversation, brought up rarely, forgettable."""

from __future__ import annotations

import datetime as dt

import pytest

from dronedesk import days
from dronedesk.commands.engine import Call, Engine
from dronedesk.knowledge import Knowledge
from test_assistant import Resolver
from test_productivity_acceptance import say, world  # noqa: F401 - the fixture

THURSDAY = dt.date(2026, 12, 24)


@pytest.mark.parametrize("said, what, date", [
    ("у меня в пятницу экзамен", "экзамен", "2026-12-25"),
    ("завтра у меня собеседование", "собеседование", "2026-12-25"),
    ("я в понедельник иду к врачу", "визит к врачу", "2026-12-28"),
    ("послезавтра мой день рождения", "день рождения", "2026-12-26"),
    ("у меня 10 января защита диплома", "защита", "2027-01-10"),
    ("I have an exam on Friday", "экзамен", "2026-12-25"),
    ("my interview is tomorrow", "собеседование", "2026-12-25"),
    ("у меня в четверг контрольная", "контрольная", "2026-12-31"),  # said on a Thursday: the next one
    ("I have a meeting with my boss on Monday", "встреча", "2026-12-28"),  # someone else in the user's own day
    ("my exam is on Monday", "экзамен", "2026-12-28"),
    ("у меня в пятницу встреча с моим братом", "встреча", "2026-12-25"),
])
def test_a_day_is_noted(said, what, date):
    note = days.note_from(said, THURSDAY, 0.0)
    assert note is not None and (note.what, note.date) == (what, date)


@pytest.mark.parametrize("said", [
    "в субботу у мамы день рождения",  # someone else's day
    "у моей мамы в субботу день рождения",
    "мой брат завтра сдаёт экзамен",
    "в пятницу экзамен моей сестры",
    "my mom has an exam on Friday",  # someone else's day, in English (found 2026-12-25)
    "my brother's interview is tomorrow",
    "I think my sister is flying on Friday",
    "my best friend's wedding is on Saturday",
    "I'm going to my mom's birthday on Saturday",
    "she has a test tomorrow and I'm worried",
    "когда у меня экзамен",  # a question
    "в пятницу будет экзамен",  # not said to be the user's
    "у меня 15 марта защита диплома",  # too far ahead to be a day of this kind
    "у меня завтра хорошее настроение",  # no event from the list
    "привет как дела",
])
def test_nothing_else_is_noted(said):
    assert days.note_from(said, THURSDAY, 0.0) is None


def test_remarks_the_day_after_and_on_the_day():
    made = dt.datetime(2026, 12, 22, 12).timestamp()
    exam = days.DayNote("экзамен", "the exam", "m", "2026-12-24", made)
    meeting = days.DayNote("встреча", "the meeting", "f", "2026-12-23", made)
    note, flag, ru, en = days.remark([exam, meeting], dt.datetime(2026, 12, 24, 10))
    assert (note, flag, ru, en) == (meeting, "asked", "Как прошла встреча?", "How did the meeting go?")
    meeting.asked = True
    note, flag, ru, en = days.remark([exam, meeting], dt.datetime(2026, 12, 24, 10))
    assert (flag, ru, en) == ("wished", "Сегодня экзамен. Удачи!", "The exam is today. Good luck!")
    exam.wished = True
    assert days.remark([exam, meeting], dt.datetime(2026, 12, 24, 10)) is None


def test_no_good_luck_late_or_for_a_note_made_today():
    exam = days.DayNote("экзамены", "the exams", "p", "2026-12-24", dt.datetime(2026, 12, 24, 9).timestamp())
    assert days.remark([exam], dt.datetime(2026, 12, 24, 12)) is None  # she was told today
    exam.created = dt.datetime(2026, 12, 20).timestamp()
    assert days.remark([exam], dt.datetime(2026, 12, 24, 21)) is None  # too late in the evening
    assert days.remark([exam], dt.datetime(2026, 12, 24, 9))[3] == "The exams are today. Good luck!"
    assert days.remark([exam], dt.datetime(2026, 12, 25, 9))[2] == "Как прошли экзамены?"


def test_the_store_keeps_forgets_and_lets_old_notes_go(tmp_path):
    now = [dt.datetime(2026, 12, 24, 10).timestamp()]
    store = Knowledge(tmp_path / "knowledge.json", clock=lambda: now[0])
    exam = days.note_from("у меня в пятницу экзамен", THURSDAY, now[0])
    assert store.add_day(exam) and not store.add_day(days.note_from("у меня в пятницу экзамен", THURSDAY, now[0]))
    again = Knowledge(tmp_path / "knowledge.json", clock=lambda: now[0])
    assert [d.what for d in again.day_notes()] == ["экзамен"]
    assert "Скоро у него: экзамен 25.12." in again.prompt_block()
    assert again.forget("экзамен") == ["экзамен"] and again.day_notes() == []
    again.add_day(exam)
    now[0] += 5 * 86400  # three days after the exam
    assert again.day_notes() == [] and Knowledge(tmp_path / "knowledge.json").days == []


def test_forget_that_wipes_only_a_fresh_note(tmp_path):
    now = [1_000_000.0]
    store = Knowledge(None, clock=lambda: now[0])
    store.add_day(days.DayNote("экзамен", "the exam", "m", "2026-12-25", now[0]))
    now[0] += 7200
    assert store.forget_last_day() is None  # two hours later "забудь это" means something else
    store.add_day(days.DayNote("встреча", "the meeting", "f", "2026-12-26", now[0]))
    assert store.forget_last_day().what == "встреча" and [d.what for d in store.days] == ["экзамен"]


def test_forget_commands():
    from dronedesk.commands import english

    e = Engine(Resolver())
    for phrase in ("забудь это", "забудь об этом", "не запоминай"):
        outcome = e.match(phrase)
        assert isinstance(outcome, Call) and outcome.tool == "memory.forget_day"
    assert e.match("забудь про экзамен").tool == "memory.forget"
    assert english.to_russian("forget that") == "забудь это"
    assert english.to_russian("forget about the exam") == "забудь про the exam"


def _conversation(w):
    w.settings.ai.enabled = True
    w.ai.answer = "Удачи! Ты справишься."
    chats = []
    w.ui.chat = chats.append
    return chats


def test_said_in_conversation_noted_and_told(world):
    w = world
    chats = _conversation(w)
    say(w, "uzi", "у меня в понедельник экзамен")
    assert w.ai.calls  # the model still answers as usual
    notes = w.knowledge.day_notes()
    assert [(d.what, d.date) for d in notes] == [("экзамен", "2026-11-09")]
    told = [c["text"] for c in chats if c.get("kind") == "status"]
    assert told == ["Запомнила на понедельник: экзамен. «Забудь это» — сотру."]
    say(w, "uzi", "забудь это")
    assert w.knowledge.day_notes() == []


def test_n_notes_it_as_a_he(world):
    w = world
    chats = _conversation(w)
    say(w, "n", "у меня завтра собеседование")
    assert [c["text"] for c in chats if c.get("kind") == "status"][0].startswith("Запомнил на завтра")


def test_nothing_is_noted_with_memory_off(world):
    w = world
    _conversation(w)
    w.settings.memory_enabled = False
    say(w, "uzi", "у меня в понедельник экзамен")
    assert w.knowledge.days == []


def test_she_asks_how_it_went_in_a_quiet_moment_once_a_day(world, monkeypatch):
    w = world
    a = w.assistant
    made = w.clock.now - 3 * 86400
    yesterday = (dt.date.fromtimestamp(w.clock.now) - dt.timedelta(days=1)).isoformat()
    today = dt.date.fromtimestamp(w.clock.now).isoformat()
    w.knowledge.add_day(days.DayNote("экзамен", "the exam", "m", yesterday, made))
    w.knowledge.add_day(days.DayNote("встреча", "the meeting", "f", today, made))
    w.settings.ui.idle_remarks = True
    monkeypatch.setattr(a, "_presence", lambda: (0.0, False))
    monkeypatch.setattr(a, "_personality", lambda: 1.0)
    a._next_idle, a._last_activity = 0.0, 0.0
    a._maybe_idle_remark(w.clock.now)
    assert w.ui.bubbles[-1] == ("reply", "Как прошёл экзамен?")
    assert a.last_said == "Как прошёл экзамен?"  # the model knows what the answer is about
    a._next_idle = 0.0
    a._maybe_idle_remark(w.clock.now + 3600)
    assert w.ui.bubbles[-1][1] != "Сегодня встреча. Удачи!"  # one a day: the second waits
    assert [d for d in w.knowledge.days if d.what == "экзамен"][0].asked


def test_a_day_remark_needs_memory_on(world, monkeypatch):
    w = world
    a = w.assistant
    yesterday = (dt.date.fromtimestamp(w.clock.now) - dt.timedelta(days=1)).isoformat()
    w.knowledge.add_day(days.DayNote("экзамен", "the exam", "m", yesterday, w.clock.now - 3 * 86400))
    w.settings.memory_enabled = False
    assert a._day_remark(w.clock.now) == ""
