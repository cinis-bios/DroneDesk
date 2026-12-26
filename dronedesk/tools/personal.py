"""The tools behind notes, tasks, what she remembers, the schedule, Google in the browser, the clipboard, window moves
and the stopwatch."""

from __future__ import annotations

import datetime as dt
import logging
import time
import urllib.parse
import webbrowser
from typing import Callable

from ..knowledge import Knowledge
from ..schedule import REPEATS, Schedule, clock_of, day_name
from ..timers import spell_seconds
from . import winapi
from ..i18n import T
from .base import Param, Registry, Result, Risk, Tool

log = logging.getLogger("dronedesk.personal")


# ---------------------------------------------------------------- knowledge

def register_knowledge(registry: Registry, store: Knowledge) -> None:
    def remember(fact: str) -> Result:
        return Result.done("Запомнила." if store.remember(fact) else "Я это уже знаю.")

    def recall(what: str = "") -> Result:
        """One sentence (docs/V3_PLAN.md F5), never the raw list: how many, the newest, and the Memory window opens with
        all of them. The facts themselves go to the model as data. "как меня зовут": the name alone."""
        from ..journal import memory_review, name_answer

        facts = list(store.facts)
        if what == "name":
            return Result.done(name_answer(facts), data={"facts": facts[-8:]})
        if not facts:
            return Result.done(memory_review([]))
        return Result.done(memory_review(facts), data={"count": len(facts), "facts": facts[-8:], "open": "memory"})

    def forget(about: str) -> Result:
        gone = store.forget(about)
        return Result.done(f"Забыла: {gone[0]}." if len(gone) == 1 else f"Забыла: {len(gone)}.") if gone else Result.fail("Такого я не помню.")

    def forget_all() -> Result:
        return Result.done(f"Забыла всё, что знала: {store.forget_everything()}.")

    def forget_day() -> Result:
        """"Забудь это": the day she noted last (docs/IDEAS_PLAN.md item 8)."""
        gone = store.forget_last_day()
        if gone is None:
            return Result.fail("Я ничего не записывала только что.")
        return Result.done(T(f"Забыла: {gone.what}.", f"Forgot {gone.en}."))

    def add_task(text: str) -> Result:
        store.add_task(text)
        return Result.done(f"Добавила задачу: {text}.")

    def list_tasks() -> Result:
        tasks = store.open_tasks()
        if not tasks:
            return Result.done("Задач нет.")
        more = f" И ещё {len(tasks) - 5}." if len(tasks) > 5 else ""
        return Result.done("Задачи: " + "; ".join(tasks[:5]) + "." + more)

    def current_task() -> Result:
        tasks = store.open_tasks()
        return Result.done(f"Сейчас: {tasks[0]}.") if tasks else Result.done("Задач нет.")

    def finish_task(about: str = "") -> Result:
        done = store.finish_task(about)
        if not done:
            return Result.fail("Не нашла такой задачи." if about else "Задач нет.")
        return Result.done(f"Готово: {done[0]}." if len(done) == 1 else f"Отметила: {len(done)}.")

    def add_note(text: str) -> Result:
        store.add_note(text)
        return Result.done("Записала.")

    def read_notes(about: str = "") -> Result:
        notes = store.find_notes(about)
        if not notes:
            return Result.done("Заметок нет." if not about else f"Заметок про «{about}» нет.")
        more = f" Всего {len(notes)}." if len(notes) > 5 else ""
        return Result.done("; ".join(notes[-5:]) + "." + more)

    def clear_notes() -> Result:
        return Result.done(f"Удалила заметки: {store.clear_notes()}.")

    registry.register(Tool("memory.remember", "Запомнить факт о пользователе", remember, {"fact": Param(str)}))
    registry.register(Tool("memory.recall", "Сказать, что известно о пользователе", recall,
                           {"what": Param(str, required=False, choices=("", "name"))}))
    registry.register(Tool("memory.forget", "Забыть факт", forget, {"about": Param(str)}))
    registry.register(Tool("memory.forget_day", "Забыть только что записанное событие дня", forget_day))
    registry.register(Tool("memory.forget_all", "Забыть все факты", forget_all, risk=Risk.HIGH,
                           confirm_text=lambda _p: "Забыть всё, что я о тебе знаю?"))
    registry.register(Tool("tasks.add", "Добавить задачу", add_task, {"text": Param(str)}))
    registry.register(Tool("tasks.list", "Сказать список задач", list_tasks))
    registry.register(Tool("tasks.current", "Сказать текущую задачу", current_task))
    registry.register(Tool("tasks.finish", "Отметить задачу выполненной", finish_task, {"about": Param(str, required=False)}))
    registry.register(Tool("notes.add", "Записать заметку", add_note, {"text": Param(str)}))
    registry.register(Tool("notes.read", "Прочитать заметки", read_notes, {"about": Param(str, required=False)}))
    registry.register(Tool("notes.clear", "Удалить все заметки", clear_notes, risk=Risk.HIGH,
                           confirm_text=lambda _p: "Удалить все заметки?"))


# ----------------------------------------------------------------- schedule

def register_schedule(registry: Registry, schedule: Schedule, remind_minutes: int = 10, google_day=None) -> None:
    """`google_day`: (date) -> [(epoch, title)] of the connected Google Calendar, merged into the day's answer; a Google
    failure is said after the local part, never instead of it."""
    def add(start: int, title: str, repeat: str = "") -> Result:
        if start <= schedule.clock() and not repeat:
            return Result.fail("Это время уже прошло.")
        remind = 0 if repeat else remind_minutes
        schedule.add(start, title, repeat, remind)
        when = dt.datetime.fromtimestamp(start)
        today = dt.datetime.fromtimestamp(schedule.clock()).date()
        if repeat:
            how = {"daily": "каждый день", "weekdays": "по будням", "weekly": "каждую неделю"}[repeat]
            return Result.done(f"Хорошо, {how} в {clock_of(start)}: {title}.")
        return Result.done(f"Записала: {day_name(when.date(), today)} в {clock_of(start)}, {title}. Напомню за {remind} минут.")

    def on_day(date: str = "") -> Result:
        day = dt.date.fromisoformat(date) if date else dt.datetime.fromtimestamp(schedule.clock()).date()
        if google_day is None:
            return Result.done(schedule.describe_day(day))
        try:
            extra = google_day(day)
        except Exception as error:  # noqa: BLE001 - offline, revoked: the local schedule is still answered
            return Result.done(f"{schedule.describe_day(day)} Google Календарь сейчас недоступен.", detail=type(error).__name__)
        if not extra:
            return Result.done(schedule.describe_day(day))
        today = dt.datetime.fromtimestamp(schedule.clock()).date()
        own = [(m, e.title if e.all_day else f"в {clock_of(m)} {e.title}") for m, e in schedule.on_day(day)]
        merged = sorted(own + [(m, f"в {clock_of(m)} {title}") for m, title in extra])
        name = day_name(day, today)
        parts = [text for _m, text in merged[:6]]
        more = f" И ещё {len(merged) - 6}." if len(merged) > 6 else ""
        return Result.done(f"{name.capitalize()}: {', '.join(parts)}.{more}")

    def next_event() -> Result:
        found = schedule.next_one()
        if found is None:
            return Result.done("Впереди ничего нет.")
        moment, event = found
        today = dt.datetime.fromtimestamp(schedule.clock()).date()
        return Result.done(f"Дальше: {day_name(dt.datetime.fromtimestamp(moment).date(), today)} в {clock_of(moment)}, {event.title}.")

    def cancel(about: str = "") -> Result:
        gone = schedule.cancel(about)
        if not gone:
            return Result.fail("Не нашла такой встречи." if about else "Встреч впереди нет.")
        return Result.done(f"Отменила: {gone[0].title}." if len(gone) == 1 else f"Отменила: {len(gone)}.")

    registry.register(Tool("schedule.add", "Добавить встречу или повторяющееся напоминание", add,
                           {"start": Param(int, minimum=0), "title": Param(str),
                            "repeat": Param(str, required=False, choices=REPEATS[1:])}))
    registry.register(Tool("schedule.day", "Сказать расписание на день", on_day, {"date": Param(str, required=False)}))
    registry.register(Tool("schedule.next", "Сказать следующую встречу", next_event))
    registry.register(Tool("schedule.cancel", "Отменить встречу", cancel, {"about": Param(str, required=False)}))


# --------------------------------------------------- Google, in the browser

GOOGLE_NEW = {"doc": "https://docs.new", "sheet": "https://sheets.new", "slides": "https://slides.new", "form": "https://forms.new",
              "meet": "https://meet.new"}
GOOGLE_HOME = {"doc": "https://docs.google.com/document/", "sheet": "https://docs.google.com/spreadsheets/",
               "slides": "https://docs.google.com/presentation/", "form": "https://docs.google.com/forms/",
               "drive": "https://drive.google.com/", "calendar": "https://calendar.google.com/",
               "mail": "https://mail.google.com/", "meet": "https://meet.google.com/"}
_LABELS = {"doc": "гугл документ", "sheet": "гугл таблицу", "slides": "гугл презентацию", "form": "гугл форму", "meet": "гугл мит",
           "drive": "гугл диск", "calendar": "гугл календарь", "mail": "почту"}


def google_calendar_url(start: float, title: str, minutes: int = 60) -> str:
    """Google's own "new event" page, filled in. The user checks it and presses Save: nothing is created behind their back."""
    begin = dt.datetime.fromtimestamp(start)
    end = begin + dt.timedelta(minutes=minutes)
    dates = f"{begin:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}"
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(
        {"action": "TEMPLATE", "text": title, "dates": dates})


def register_google(registry: Registry, opener: Callable[[str], object] = webbrowser.open) -> None:
    """Google in the browser: what works with no account connected. "Создай встречу в гугл календаре" uses the Calendar
    API instead once Google Calendar is connected (`gcal.create` in the registry and the connector ready)."""
    def new(what: str) -> Result:
        opener(GOOGLE_NEW[what])
        return Result.done("Открываю новую встречу в Google Meet." if what == "meet" else f"Создаю {_LABELS[what]}.")

    def home(what: str) -> Result:
        opener(GOOGLE_HOME[what])
        return Result.done(f"Открываю {_LABELS[what]}.")

    def event(start: int, title: str) -> Result:
        api = registry.get("gcal.create")
        if api is not None and not registry.unavailable(api):
            return registry.execute("gcal.create", {"start": start, "title": title})
        opener(google_calendar_url(start, title))
        return Result.done(f"Открыла новое событие в календаре Google на {clock_of(start)}. Проверь и нажми «Сохранить».")

    def search_drive(query: str) -> Result:
        opener("https://drive.google.com/drive/search?q=" + urllib.parse.quote(query))
        return Result.done("Ищу на диске.")

    def search_mail(query: str) -> Result:
        opener("https://mail.google.com/mail/u/0/#search/" + urllib.parse.quote(query))
        return Result.done("Ищу в почте.")

    def compose(to: str = "", subject: str = "", body: str = "") -> Result:
        parts = {"view": "cm", "fs": "1"}
        if to:
            parts["to"] = to
        if subject:
            parts["su"] = subject
        if body:
            parts["body"] = body
        opener("https://mail.google.com/mail/?" + urllib.parse.urlencode(parts))
        return Result.done("Открыла черновик письма. Отправишь сам.")

    kinds = tuple(GOOGLE_NEW)
    registry.register(Tool("google.new", "Создать новый документ Google", new, {"what": Param(str, choices=kinds)}))
    registry.register(Tool("google.home", "Открыть сервис Google", home, {"what": Param(str, choices=tuple(GOOGLE_HOME))}))
    registry.register(Tool("google.event", "Открыть новое событие в календаре Google", event,
                           {"start": Param(int, minimum=0), "title": Param(str)}))
    registry.register(Tool("google.search_drive", "Найти на Google Диске", search_drive, {"query": Param(str)}))
    registry.register(Tool("google.search_mail", "Найти в Gmail", search_mail, {"query": Param(str)}))
    registry.register(Tool("google.compose", "Открыть черновик письма в Gmail", compose,
                           {"to": Param(str, required=False), "subject": Param(str, required=False), "body": Param(str, required=False)}))


# ---------------------------------------------------------------- clipboard

def register_clipboard(registry: Registry, reader: Callable[[], str] = winapi.get_clipboard,
                       writer: Callable[[str], object] = winapi.set_clipboard) -> None:
    def read() -> Result:
        text = reader().strip()
        if not text:
            return Result.done("В буфере нет текста.")
        return Result.done(text[:300] + (" … Дальше длинно." if len(text) > 300 else ""))

    def write(text: str) -> Result:
        writer(text)
        return Result.done("Скопировала.")

    registry.register(Tool("clipboard.read", "Прочитать текст из буфера обмена", read))
    registry.register(Tool("clipboard.write", "Положить текст в буфер обмена", write, {"text": Param(str)}))


# ------------------------------------------------------------------ windows

def register_windows(registry: Registry) -> None:
    def to_other_screen(direction: str = "right") -> Result:
        winapi.press(["win", "shift", direction])
        return Result.done("Переношу окно.")

    def snap(direction: str) -> Result:
        winapi.press(["win", direction])
        return Result.done("Двигаю окно.")

    def on_top(on: bool = True) -> Result:
        hwnd = winapi.foreground()
        if not hwnd or not winapi.title(hwnd):
            return Result.fail("Не вижу активного окна.")
        winapi.set_topmost(hwnd, on)
        return Result.done("Окно поверх всех." if on else "Окно больше не поверх всех.")

    side = ("left", "right")
    registry.register(Tool("windows.other_screen", "Перенести окно на другой экран", to_other_screen,
                           {"direction": Param(str, required=False, choices=side)}))
    registry.register(Tool("windows.snap", "Прижать окно к краю экрана", snap, {"direction": Param(str, choices=side)}))
    registry.register(Tool("windows.on_top", "Закрепить окно поверх остальных", on_top, {"on": Param(bool, required=False)}))


# ---------------------------------------------------------------- stopwatch

class Stopwatch:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock, self.started, self.kept = clock, None, 0.0

    def start(self) -> Result:
        if self.started is not None:
            return Result.done(f"Секундомер уже идёт: {spell_seconds(round(self.elapsed()))}.")
        self.started = self.clock()
        return Result.done("Секундомер пошёл.")

    def elapsed(self) -> float:
        return self.kept + (self.clock() - self.started if self.started is not None else 0.0)

    def status(self) -> Result:
        if self.started is None and not self.kept:
            return Result.done("Секундомер не запущен.")
        return Result.done(f"На секундомере {spell_seconds(round(self.elapsed()))}.")

    def stop(self) -> Result:
        if self.started is None:
            return Result.done("Секундомер не запущен.")
        total = self.elapsed()
        self.started, self.kept = None, 0.0
        return Result.done(f"Стоп. {spell_seconds(round(total))}.")


def register_stopwatch(registry: Registry, watch: Stopwatch | None = None) -> None:
    watch = watch or Stopwatch()
    registry.register(Tool("stopwatch.start", "Запустить секундомер", watch.start))
    registry.register(Tool("stopwatch.status", "Сказать время на секундомере", watch.status))
    registry.register(Tool("stopwatch.stop", "Остановить секундомер", watch.stop))
