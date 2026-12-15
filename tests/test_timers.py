"""Timers, reminders and alarms: the list, the phrases, the tools, and the announcement.

MOCKED: the speaker, the microphone and Windows. The clock is a fake one, so a minute passes in a moment.
"""

import datetime as dt
import json
import dataclasses
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.assistant import Assistant, State  # noqa: E402
from dronedesk.commands.engine import Ask, Call, Compound, Engine, Reply  # noqa: E402
from dronedesk.commands.parsers import clock_time, format_number, seconds_until, split_duration  # noqa: E402
from dronedesk.config import Settings  # noqa: E402
from dronedesk.timers import LATE_AFTER, MAX_TIMERS, TimerBook, clock_text, spell_seconds  # noqa: E402
from dronedesk.tools import build_registry  # noqa: E402

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402


# ------------------------------------------------------------------ the list

def test_a_timer_falls_due_when_its_time_comes(tmp_path):
    clock = Clock()
    book = TimerBook(tmp_path / "t.json", clock)
    book.add(300)
    assert book.pop_due() == []
    clock.now += 299
    assert book.pop_due() == []
    clock.now += 2
    (timer, late), = book.pop_due()
    assert timer.seconds == 300 and 0 < late < 3
    assert book.items == [] and book.pop_due() == []


def test_the_nearest_comes_first_whatever_the_order_set(tmp_path):
    clock = Clock()
    book = TimerBook(None, clock)
    book.add(600, "потом", "reminder")
    book.add(60)
    assert book.next().seconds == 60
    assert book.remaining(book.next()) == 60


def test_lengths_outside_a_timer_are_refused(tmp_path):
    book = TimerBook(None, Clock())
    for seconds in (0, -5, 48 * 3600 + 1):
        with pytest.raises(ValueError):
            book.add(seconds)
    for _ in range(MAX_TIMERS):
        book.add(10)
    with pytest.raises(ValueError, match="full"):
        book.add(10)


def test_timers_survive_a_restart(tmp_path):
    clock = Clock()
    path = tmp_path / "t.json"
    book = TimerBook(path, clock)
    book.add(900, "позвонить маме", "reminder")
    again = TimerBook(path, clock)
    assert [(t.seconds, t.label, t.kind) for t in again.items] == [(900, "позвонить маме", "reminder")]
    assert again.items[0].due == book.items[0].due


def test_a_timer_that_fell_due_while_she_was_off_is_announced_as_missed(tmp_path):
    clock = Clock()
    book = TimerBook(tmp_path / "t.json", clock)
    book.add(60, "выпить воды", "reminder")
    clock.now += 60 + LATE_AFTER + 5  # the program was not running
    (timer, late), = TimerBook(tmp_path / "t.json", clock).pop_due()
    assert timer.announcement(late).startswith("Пока меня не было")
    assert "выпить воды" in timer.announcement(late)
    assert not timer.announcement(5).startswith("Пока меня не было")


def test_an_unreadable_file_is_kept_not_thrown_away(tmp_path):
    path = tmp_path / "t.json"
    path.write_text("{not json", encoding="utf-8")
    assert TimerBook(path, Clock()).items == []
    assert any(p.name.startswith("t.broken-") for p in tmp_path.iterdir())


def test_a_hand_edited_file_with_a_wrong_kind_is_still_a_timer(tmp_path):
    path = tmp_path / "t.json"
    path.write_text(json.dumps([{"due": 2000.0, "seconds": 5, "label": "", "kind": "nonsense"}]), encoding="utf-8")
    assert TimerBook(path, Clock()).items[0].kind == "timer"


def test_cancel_nearest_by_words_or_all(tmp_path):
    book = TimerBook(None, Clock())
    book.add(60)
    book.add(120, "позвонить маме", "reminder")
    book.add(180, "", "alarm")
    assert [t.kind for t in book.cancel("про маму")] == ["reminder"]  # "маму" finds "маме"
    assert [t.kind for t in book.cancel("будильник")] == ["alarm"]
    assert [t.seconds for t in book.cancel()] == [60]
    assert book.cancel() == []
    book.add(5)
    book.add(6)
    assert len(book.cancel(everything=True)) == 2 and book.items == []


def test_a_timer_set_while_the_list_is_being_checked_waits_for_the_check(tmp_path):
    """The command thread adds, the interface thread pops what is due. Without the lock, an add that lands between the
    check reading the list and writing it back is lost. The window is far too narrow to hit by chance (tried: not once
    in 45000 adds), so the check is held open here and the add must be seen to wait."""
    import threading

    clock = Clock()
    book = TimerBook(None, clock)
    book.add(1)
    clock.now += 5  # one is due
    inside, release = threading.Event(), threading.Event()
    checker_thread = []

    def slow_clock():
        if threading.current_thread() is checker_thread[0]:  # the check, with the lock held
            inside.set()
            release.wait(5)
        return clock()

    book.clock = slow_clock
    popped = []
    checker = threading.Thread(target=lambda: popped.extend(book.pop_due()))
    checker_thread.append(checker)
    checker.start()
    assert inside.wait(5)
    adder = threading.Thread(target=lambda: book.add(60, "новый", "reminder"))
    adder.start()
    adder.join(0.3)
    assert adder.is_alive(), "the add did not wait for the check in progress"
    release.set()
    checker.join(5)
    adder.join(5)
    assert len(popped) == 1 and [t.label for t in book.items] == ["новый"]  # the new one survived the check


def test_the_words_for_lengths_and_the_countdown():
    assert spell_seconds(300) == "5 минут"
    assert spell_seconds(60) == "1 минута"
    assert spell_seconds(150) == "2 минуты 30 секунд"
    assert spell_seconds(5400) == "1 час 30 минут"
    assert spell_seconds(45) == "45 секунд"
    assert clock_text(252) == "4:12" and clock_text(3730) == "1:02:10" and clock_text(0) == "0:00"
    assert clock_text(251.2) == "4:12"  # rounds up: never "0:00" while there is still time


# ------------------------------------------------------------------- parsers

@pytest.mark.parametrize("text,seconds,rest", [
    ("через 10 минут позвонить маме", 600, "позвонить маме"),
    ("позвонить маме через десять минут", 600, "позвонить маме"),
    ("на пять минут", 300, ""),
    ("на час", 3600, ""),
    ("через полчаса выключить плиту", 1800, "выключить плиту"),
    ("1 час 30 минут", 5400, ""),
    ("на час и тридцать минут", 5400, ""),
    ("на две минуты тридцать секунд", 150, ""),
    ("через полтора часа", 5400, ""),
    ("через двадцать пять минут чай", 1500, "чай"),
    ("про час пик", None, "про час пик"),  # a bare "час" without через/на/за is a word, not a length
])
def test_split_duration(text, seconds, rest):
    assert split_duration(text) == (seconds, rest)


@pytest.mark.parametrize("text,at", [
    ("в 18:30 купить хлеб", (18, 30, "купить хлеб")),
    ("на 7:05", (7, 5, "")),
    ("в шесть вечера про зарядку", (18, 0, "про зарядку")),
    ("на семь утра", (7, 0, "")),
    ("в шесть тридцать вечера", (18, 30, "")),
    ("в двенадцать ночи", (0, 0, "")),
    ("в двенадцать дня", (12, 0, "")),
])
def test_clock_time(text, at):
    assert clock_time(text) == at


@pytest.mark.parametrize("text", ["в 5 раз больше", "через 5 минут", "в 25:00", "в 12:75", "семь утра"])
def test_things_that_are_not_a_time_of_day(text):
    assert clock_time(text) is None


def test_seconds_until_wraps_to_tomorrow():
    noon = dt.datetime(2026, 11, 3, 12, 0, 0).timestamp()
    assert seconds_until(13, 0, noon) == 3600
    assert seconds_until(12, 0, noon) == 24 * 3600  # right now is "tomorrow", not "in 0 seconds"
    assert seconds_until(11, 30, noon) == 23 * 3600 + 1800


@pytest.mark.parametrize("value,said", [
    (4, "4"), (-3, "минус 3"), (3.5, "3 целых 5 десятых"), (0.25, "0 целых 25 сотых"), (1.01, "1 целая 1 сотая"),
    (2.999, "3"), (1e13, "слишком большое число"), (21.5, "21 целая 5 десятых"),
])
def test_numbers_are_said_so_a_voice_reads_them(value, said):
    assert format_number(value) == said


# ------------------------------------------------------------------- phrases

NOON = dt.datetime(2026, 11, 3, 15, 0, 0).timestamp()


@pytest.fixture
def engine():
    return Engine(Resolver(), clock=lambda: NOON)


def timer_call(outcome, seconds, kind="timer", label=None):
    if kind == "reminder":  # every reminder lives in the reminder book now (productivity/reminders.py), same reading
        assert isinstance(outcome, Call) and outcome.tool == "reminder.add", outcome
        assert outcome.params == {"due": int(NOON + seconds), "text": label}
        return
    assert isinstance(outcome, Call) and outcome.tool == "timer.set", outcome
    expected = {"seconds": seconds, "kind": kind, **({"label": label} if label else {})}
    assert outcome.params == expected


@pytest.mark.parametrize("phrase,seconds,kind,label", [
    ("Нори, поставь таймер на 5 минут", 300, "timer", None),
    ("таймер на пять минут", 300, "timer", None),
    ("поставь таймер на час", 3600, "timer", None),
    ("поставь таймер на полчаса", 1800, "timer", None),
    ("засеки 10 минут", 600, "timer", None),
    ("поставь таймер на две минуты тридцать секунд", 150, "timer", None),
    ("напомни через 10 минут позвонить маме", 600, "reminder", "позвонить маме"),
    ("напомни мне через час про встречу", 3600, "reminder", "про встречу"),
    ("через пять минут напомни выключить плиту", 300, "reminder", "выключить плиту"),
    ("напомни позвонить маме через 10 минут", 600, "reminder", "позвонить маме"),
    ("напомни через пять минут что чайник вскипел", 300, "reminder", "чайник вскипел"),
    ("напомни в 18:30 купить хлеб", 3 * 3600 + 1800, "reminder", "купить хлеб"),
    ("напомни в шесть вечера про зарядку", 3 * 3600, "reminder", "про зарядку"),
    ("поставь будильник на 7:30", 16 * 3600 + 1800, "alarm", None),
    ("будильник на семь утра", 16 * 3600, "alarm", None),
    ("будильник на семь тридцать", 16 * 3600 + 1800, "alarm", None),
    ("разбуди меня в 6:45", 15 * 3600 + 45 * 60, "alarm", None),
    # how the recogniser really wrote them (synthetic voice through Qwen3-ASR)
    ("Напомню в шесть вечера про тренировку", 3 * 3600, "reminder", "про тренировку"),
    ("Напомни, через десять минут позвонить маме.", 600, "reminder", "позвонить маме"),
    ("Поставь таймер на 10 минут.", 600, "timer", None),
    ("разбуди меня через двадцать минут", 1200, "alarm", None),
    ("разбуди меня в семь тридцать", 16 * 3600 + 1800, "alarm", None),
    ("разбуди меня в семь утра", 16 * 3600, "alarm", None),
])
def test_setting_phrases(engine, phrase, seconds, kind, label):
    timer_call(engine.match(phrase), seconds, kind, label)


def test_a_missing_length_is_asked_for_and_the_answer_finishes_the_job(engine):
    ask = engine.match("поставь таймер")
    assert isinstance(ask, Ask) and "сколько" in ask.question.lower()
    timer_call(ask.resume("на десять минут"), 600)
    assert isinstance(ask.resume("не знаю"), Reply)


def test_a_reminder_without_words_or_without_time_asks_for_the_missing_half(engine):
    ask = engine.match("напомни через 5 минут")
    assert isinstance(ask, Ask) and "О чём" in ask.question
    timer_call(ask.resume("полить цветы"), 300, "reminder", "полить цветы")
    ask = engine.match("напомни позвонить маме")
    assert isinstance(ask, Ask) and "позвонить маме" in ask.question
    timer_call(ask.resume("через час"), 3600, "reminder", "позвонить маме")


def test_too_long_is_refused_in_words_not_set_wrong(engine):
    outcome = engine.match("поставь таймер на 3 дня")
    assert isinstance(outcome, Reply) and not outcome.ok and "двое суток" in outcome.text


@pytest.mark.parametrize("phrase,params", [
    ("отмени таймер", {}), ("останови таймер", {}), ("отмени все таймеры", {"everything": True}),
    ("отмени будильник", {"label": "будильник"}),
    ("Админи таймер.", {}), ("отменить таймер", {}),  # "админи" is how the recogniser wrote "отмени"
])
def test_cancel_phrases(engine, phrase, params):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "timer.cancel" and outcome.params == params


@pytest.mark.parametrize("phrase", ["сколько осталось", "сколько осталось на таймере", "сколько времени осталось",
                                    "какие таймеры", "сколько до будильника"])
def test_status_phrases(engine, phrase):
    assert engine.match(phrase).tool == "timer.status"


def test_the_clock_and_timers_do_not_get_mixed_up(engine):
    assert engine.match("сколько времени").tool == "system.time"
    assert engine.match("который час").tool == "system.time"
    assert engine.match("сколько осталось заряда").tool == "system.battery"


def test_a_timer_and_a_second_command_in_one_phrase(engine):
    outcome = engine.match("поставь таймер на пять минут и включи музыку")
    assert isinstance(outcome, Compound) and [c.tool for c in outcome.calls] == ["timer.set", "media.play"]


@pytest.mark.parametrize("phrase", ["сколько заряда", "какой заряд батареи", "сколько процентов заряда", "батарея",
                                    "покажи заряд батареи", "как там батарея"])
def test_battery_phrases(engine, phrase):
    assert engine.match(phrase).tool == "system.battery"


@pytest.mark.parametrize("phrase,said", [
    ("сколько будет два плюс два", "4."),
    ("сколько будет пять умножить на семь", "35."),
    ("посчитай сто разделить на четыре", "25."),
    ("сколько будет 12 плюс 3 умножить на 2", "18."),  # multiplication first
    ("сколько будет 20 минус 5 минус 3", "12."),  # from the left
    ("сколько будет пятнадцать процентов от двух тысяч", "300."),
    ("сколько будет 7 разделить на 2", "3 целых 5 десятых."),
    ("сколько будет пять в квадрате", "25."),
    ("сколько будет два в кубе", "8."),
    ("Сколько будет два плюс два?", "4."),
    ("только будет два плюс два", "4."),  # the recogniser's "сколько"
    ("Посчитаем пятнадцать процентов от двух тысяч.", "300."),
    ("посчитать пять умножить на пять", "25."),
])
def test_sums(engine, phrase, said):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Reply) and outcome.ok and outcome.text == said


def test_division_by_zero_is_said_not_crashed(engine):
    outcome = engine.match("сколько будет десять разделить на ноль")
    assert isinstance(outcome, Reply) and not outcome.ok and "ноль" in outcome.text


@pytest.mark.parametrize("phrase", ["сколько будет два три", "сколько стоит айфон", "посчитай", "сколько будет плюс два",
                                    "сколько будет два плюс", "сколько будет привет плюс два"])
def test_what_is_not_a_sum_is_left_alone(engine, phrase):
    assert type(engine.match(phrase)).__name__ == "NoMatch"


@pytest.mark.parametrize("phrase", ["повтори", "повтори еще раз", "что ты сказала", "как ты сказала", "повторить"])
def test_repeat_phrases(engine, phrase):
    assert engine.match(phrase).tool == "assistant.repeat"


@pytest.mark.parametrize("phrase,tool", [
    ("выключи компьютер", "system.shutdown"), ("выруби комп", "system.shutdown"), ("завершить работу", "system.shutdown"),
    ("перезагрузи компьютер", "system.restart"), ("отмени выключение", "system.power_cancel"),
    ("не выключай компьютер", "system.power_cancel"),
])
def test_power_phrases(engine, phrase, tool):
    assert engine.match(phrase).tool == tool


def test_the_old_meanings_of_the_same_verbs_survive(engine):
    assert engine.match("выключи звук").tool == "volume.mute"
    assert engine.match("перезагрузи страницу").tool == "keys.press"
    assert engine.match("выключи музыку").tool == "media.pause"


def test_power_commands_never_run_inside_a_compound(engine):
    assert not isinstance(engine.match("выключи компьютер и открой ютуб"), Compound)


# --------------------------------------------------------------------- tools

@pytest.fixture
def world(tmp_path):
    clock = Clock()
    book = TimerBook(tmp_path / "timers.json", clock)
    registry = build_registry(aliases=None, screenshot_dir=tmp_path, timers=book)
    speaker, listener, ui = FakeSpeaker(), FakeListener(), FakeUi()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, listener, ui, ai=FakeAI(),
                          clock=clock, threaded=False, timers=book)
    assistant.set_character(dataclasses.replace(assistant.character, lines={}))  # plain wording: the facts are tested here
    assistant.start()
    return assistant, book, speaker, listener, ui, clock


def say(assistant, text):
    assistant.on_final(f"нори {text}")


def test_setting_a_timer_by_voice_and_hearing_it_go_off(world):
    assistant, book, speaker, _l, ui, clock = world
    say(assistant, "поставь таймер на 5 минут")
    assert speaker.said[-1] == "Таймер на 5 минут запущен."
    assert book.next().seconds == 300
    assistant.speech_finished()
    speaker.said.clear()
    clock.now += 301
    assistant.tick()
    assert speaker.said == ["Таймер на 5 минут сработал."]
    assert ("success", "Таймер на 5 минут сработал.") in ui.bubbles
    assert book.items == []


def test_a_reminder_says_what_it_is_about(world):
    assistant, book, speaker, *_rest, clock = world
    say(assistant, "напомни через 10 минут позвонить маме")
    assert speaker.said[-1] == "Хорошо, напомню через 10 минут: позвонить маме."
    assistant.speech_finished()
    clock.now += 601
    assistant.tick()
    assert speaker.said[-1] == "Напоминаю: позвонить маме."


def test_status_and_cancel_by_voice(world):
    assistant, book, speaker, *_rest, clock = world
    say(assistant, "сколько осталось")
    assert speaker.said[-1] == "Таймеров нет."
    assistant.speech_finished()
    say(assistant, "поставь таймер на 10 минут")
    assistant.speech_finished()
    clock.now += 100
    say(assistant, "сколько осталось")
    assert speaker.said[-1] == "Осталось 8 минут 20 секунд."
    assistant.speech_finished()
    say(assistant, "отмени таймер")
    assert speaker.said[-1] == "Таймер отменён." and book.items == []


def test_an_alarm_is_set_for_the_next_time_the_clock_shows_that(world):
    assistant, book, speaker, *_rest = world
    say(assistant, "поставь будильник на 7:30")
    assert speaker.said[-1].startswith("Будильник") and "7:30" in speaker.said[-1]
    assert book.next().kind == "alarm"


def test_asleep_she_says_it_and_goes_back_to_sleep_with_the_microphone_shut(world):
    assistant, book, speaker, listener, ui, clock = world
    book.add(30)
    assistant.sleep()
    assert assistant.state is State.SLEEPING and not listener.open
    clock.now += 31
    assistant.tick()
    assert speaker.said == ["Таймер на 30 секунд сработал."]
    assert assistant.state is State.SPEAKING  # her mouth moves while she says it
    assert not listener.open
    assistant.speech_finished()
    assert assistant.state is State.SLEEPING and not listener.open
    assert not assistant.awake


def test_waiting_she_says_it_and_goes_back_to_waiting(world):
    assistant, book, speaker, listener, ui, clock = world
    book.add(30)
    clock.now += 31
    assistant.tick()
    assert assistant.state is State.SPEAKING and listener.open
    assistant.speech_finished()
    assert assistant.state is State.WAITING


def test_a_word_from_the_user_after_the_announcement_is_not_swallowed(world):
    assistant, book, speaker, listener, ui, clock = world
    assistant.sleep()
    book.add(30)
    clock.now += 31
    assistant.tick()
    assistant.activate()  # a click while she is talking: she listens now, and the way back to sleep no longer applies
    assistant.speech_finished()
    assert assistant.state is not State.SLEEPING


def test_while_she_is_busy_the_announcement_waits_its_turn(world):
    assistant, book, speaker, listener, ui, clock = world
    speaker.speaking = True
    book.add(30)
    clock.now += 31
    assistant.tick()
    assert speaker.said == ["Таймер на 30 секунд сработал."]  # queued (append=True): it does not cut her off
    assert assistant.state is not State.SPEAKING or assistant.state is State.WAITING


def test_no_announcement_while_the_name_is_being_calibrated(world):
    assistant, book, speaker, listener, ui, clock = world
    assistant.start_name_calibration()
    book.add(30)
    clock.now += 31
    assistant.tick()
    assert speaker.said == [] and len(book.items) == 1
    assistant.end_name_calibration()
    assistant.tick()
    assert speaker.said == ["Таймер на 30 секунд сработал."]


def test_a_timer_missed_while_off_is_announced_once_at_the_start(world, tmp_path):
    assistant, book, speaker, listener, ui, clock = world
    book.add(60, "выпить воды", "reminder")
    clock.now += 60 + 3600
    assistant.tick()
    assistant.tick()
    assert speaker.said == ["Пока меня не было, сработало. Напоминаю: выпить воды."]


def test_right_after_the_start_a_due_timer_waits_for_the_voice(world):
    from dronedesk.assistant import VOICE_WAIT_S

    assistant, book, speaker, listener, ui, clock = world
    speaker.ready = False  # the voice is still loading
    book.add(1, "выпить воды", "reminder")
    clock.now += 5
    assistant.tick()
    assert speaker.said == [] and len(book.items) == 1  # kept, not announced into the void
    speaker.ready = True
    assistant.tick()
    assert speaker.said == ["Напоминаю: выпить воды."]


def test_a_voice_that_never_loads_does_not_hold_a_timer_for_ever(world):
    from dronedesk.assistant import VOICE_WAIT_S

    assistant, book, speaker, listener, ui, clock = world
    speaker.ready = False
    book.add(1, "выпить воды", "reminder")
    clock.now += VOICE_WAIT_S + 5
    assistant.tick()
    assert len(book.items) == 0 and ("success", "Пока меня не было, сработало. Напоминаю: выпить воды.") in ui.bubbles
    assert assistant.state is not State.SPEAKING  # nothing to say it with: the bubble is all there is


def test_without_a_timer_book_the_phrases_say_so_instead_of_failing_silently(tmp_path):
    registry = build_registry(aliases=None, screenshot_dir=tmp_path)
    speaker, ui = FakeSpeaker(), FakeUi()
    clock = Clock()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), ui, ai=FakeAI(),
                          clock=clock, threaded=False)
    assistant.start()
    say(assistant, "поставь таймер на 5 минут")
    assert speaker.said[-1] == "Эта команда пока не поддерживается."
    assistant.tick()  # and a tick without a book is fine


def test_repeat_says_the_last_thing_again(world):
    assistant, book, speaker, *_rest = world
    say(assistant, "повтори")
    assert speaker.said[-1] == "Мне пока нечего повторить."
    assistant.speech_finished()
    say(assistant, "который час")
    first = speaker.said[-1]
    assistant.speech_finished()
    say(assistant, "повтори")
    assert speaker.said[-1] == first


def test_help_mentions_the_new_things():
    from dronedesk.assistant import HELP_TEXT

    for word in ("таймеры", "напоминания", "заряд"):
        assert word in HELP_TEXT


# ------------------------------------------------------------- battery, power

def test_battery_is_read_and_said(world, monkeypatch):
    from dronedesk import power

    assistant, _book, speaker, _l, _ui, clock = world
    monkeypatch.setattr(power, "read_power", lambda: power.Power(64, True))
    say(assistant, "сколько заряда")
    assert speaker.said[-1] == "Заряд 64 процента, работаю от батареи."
    assistant.speech_finished()
    clock.now += 10  # the same phrase twice in a row would be one command
    monkeypatch.setattr(power, "read_power", lambda: power.Power(21, False))
    say(assistant, "сколько заряда")
    assert speaker.said[-1] == "Заряд 21 процент, компьютер на зарядке."
    assistant.speech_finished()
    clock.now += 10
    monkeypatch.setattr(power, "read_power", lambda: power.Power(None, False))
    say(assistant, "сколько заряда")
    assert speaker.said[-1] == "Не вижу батареи: похоже, это стационарный компьютер."


class _Done:
    def __init__(self, code=0):
        self.returncode, self.stderr = code, "ошибка".encode("cp866")


@pytest.fixture
def shutdown_calls(monkeypatch):
    from dronedesk.tools import system

    calls = []
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: (calls.append(args), _Done())[1])
    return calls


def test_shutting_down_needs_a_yes(world, shutdown_calls):
    assistant, _book, speaker, *_rest = world
    say(assistant, "выключи компьютер")
    assert "Выключить компьютер?" in speaker.said[-1] and shutdown_calls == []
    assistant.on_final("да")
    assert shutdown_calls == [["shutdown", "/s", "/t", "30"]]
    assert "отмени выключение" in speaker.said[-1]


def test_a_no_or_a_misheard_word_does_not_shut_anything_down(world, shutdown_calls):
    assistant, _book, speaker, *_rest = world
    say(assistant, "перезагрузи компьютер")
    assert "Перезагрузить компьютер?" in speaker.said[-1]
    assistant.on_final("нет")
    assert shutdown_calls == []
    say(assistant, "выключи компьютер")
    assistant.on_final("открой ютуб")
    assert shutdown_calls == []


def test_the_restart_and_the_cancel_use_the_right_switches(world, shutdown_calls):
    assistant, _book, speaker, *_rest = world
    say(assistant, "перезагрузи компьютер")
    assistant.on_final("да")
    assistant.speech_finished()
    say(assistant, "отмени перезагрузку")
    assert shutdown_calls == [["shutdown", "/r", "/t", "30"], ["shutdown", "/a"]]


def test_windows_refusing_is_said_honestly(world, monkeypatch):
    from dronedesk.tools import system

    assistant, _book, speaker, *_rest = world
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: _Done(1116))
    say(assistant, "отмени выключение")
    assert speaker.said[-1] == "Ничего не было назначено."
