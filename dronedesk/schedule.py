"""The schedule: meetings and repeating reminders, and the calendars the user chooses to subscribe to.

Own events live in `schedule.json` in the data folder ("добавь встречу завтра в 15:00 созвон с Петей", "каждый день в 9:00
напоминай пить таблетки"). A calendar from elsewhere (Google, Outlook) comes in read-only as an iCal file or address the
user puts in the settings (`calendar.ics`): nothing is sent anywhere, and no password is needed. Only DAILY and WEEKLY
repetition of such events is understood; anything fancier is taken as its first occurrence.

What falls due is announced by the assistant: `remind` minutes before a meeting, and when it starts.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.schedule")

REPEATS = ("", "daily", "weekly", "weekdays")
LATE_AFTER = 90  # seconds: later than this and the announcement says it was missed
MISSED_WINDOW = 12 * 3600  # what fell due while she was off is told only when it is this recent
MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря")
WEEKDAYS = ("понедельник", "вторник", "среду", "четверг", "пятницу", "субботу", "воскресенье")
_ICS_DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


@dataclass
class Event:
    start: float  # epoch seconds of the first occurrence
    title: str
    repeat: str = ""  # "" | daily | weekly | weekdays
    remind: int = 10  # minutes before; 0: only when it starts (a repeating reminder)
    all_day: bool = False
    source: str = ""  # "" = her own; "ics" = from a subscribed calendar (read-only)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip()


def clock_of(moment: float) -> str:
    when = dt.datetime.fromtimestamp(moment)
    return f"{when.hour}:{when.minute:02d}"


def day_name(day: dt.date, today: dt.date) -> str:
    if day == today:
        return "сегодня"
    if day == today + dt.timedelta(days=1):
        return "завтра"
    return f"{day.day} {MONTHS[day.month - 1]}"


def occurrences(event: Event, begin: float, end: float) -> list[float]:
    """The moments of this event within [begin, end)."""
    if not event.repeat:
        return [event.start] if begin <= event.start < end else []
    first = dt.datetime.fromtimestamp(event.start)
    day = max(first.date(), dt.datetime.fromtimestamp(begin).date())
    last = dt.datetime.fromtimestamp(end).date()
    found = []
    while day <= last:
        if ((event.repeat == "daily") or (event.repeat == "weekdays" and day.weekday() < 5)
                or (event.repeat == "weekly" and day.weekday() == first.weekday())):
            moment = dt.datetime.combine(day, first.time()).timestamp()
            if begin <= moment < end and moment >= event.start:
                found.append(moment)
        day += dt.timedelta(days=1)
    return found


class Schedule:
    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = path, clock
        self.items: list[Event] = []
        self.external: list[Event] = []  # from the subscribed calendars; never written to the file
        self.checked = clock()  # everything before this moment has been announced
        self._lock = threading.RLock()
        self._load()

    # ------------------------------------------------------------------ list

    def add(self, start: float, title: str, repeat: str = "", remind: int = 10) -> Event:
        event = Event(float(start), title.strip(), repeat if repeat in REPEATS else "", int(remind))
        with self._lock:
            self.items.append(event)
            self._save()
        return event

    def all_events(self) -> list[Event]:
        with self._lock:
            return self.items + self.external

    def on_day(self, day: dt.date) -> list[tuple[float, Event]]:
        begin = dt.datetime.combine(day, dt.time()).timestamp()
        end = begin + 86400
        moments = [(m, e) for e in self.all_events() for m in occurrences(e, begin, end)]
        return sorted(moments, key=lambda pair: pair[0])

    def next_one(self) -> tuple[float, Event] | None:
        now = self.clock()
        soonest = [(m, e) for e in self.all_events() for m in occurrences(e, now, now + 90 * 86400)[:1]]
        return min(soonest, key=lambda pair: pair[0]) if soonest else None

    def cancel(self, about: str = "") -> list[Event]:
        """Her own events only: a subscribed calendar is changed where it lives. No words: the nearest coming one."""
        with self._lock:
            if about.strip():
                words = [w for w in _norm(about).split() if w not in ("про", "о", "об", "на", "с", "для", "встречу", "встреча")]
                gone = [e for e in self.items if words and all(w[:max(3, len(w) - 2)] in _norm(e.title) for w in words)]
            else:
                now = self.clock()
                coming = [(occurrences(e, now, now + 90 * 86400) or [float("inf")])[0] for e in self.items]
                gone = [self.items[coming.index(min(coming))]] if coming and min(coming) != float("inf") else []
            if gone:
                self.items = [e for e in self.items if e not in gone]
                self._save()
            return gone

    def describe_day(self, day: dt.date) -> str:
        today = dt.datetime.fromtimestamp(self.clock()).date()
        name = day_name(day, today)
        moments = self.on_day(day)
        if not moments:
            return f"На {name} ничего нет." if name != "сегодня" else "Сегодня ничего нет."
        parts = [e.title if e.all_day else f"в {clock_of(m)} {e.title}" for m, e in moments[:6]]
        more = f" И ещё {len(moments) - 6}." if len(moments) > 6 else ""
        return f"{name.capitalize()}: {', '.join(parts)}.{more}"

    # ------------------------------------------------------------------ due

    def pop_due(self) -> list[tuple[str, float]]:
        """What should be said now: (words, how late in seconds). Everything since the last check, each once."""
        with self._lock:
            now, since = self.clock(), self.checked
            if now <= since:
                return []
            self.checked = now
            told = []
            floor = max(since, now - MISSED_WINDOW)
            for event in self.all_events():
                if event.all_day:
                    continue
                before = event.remind * 60
                for moment in occurrences(event, floor, now + before + 1):
                    if before and floor < moment - before <= now and moment > now:
                        told.append((moment - before, f"Через {event.remind} минут: {event.title}."))
                    if floor < moment <= now:
                        told.append((moment, f"Напоминаю: {event.title}." if not before else f"Сейчас: {event.title}."))
            self._save_checked()
            return [(words, now - when) for when, words in sorted(told, key=lambda pair: pair[0])]

    # ------------------------------------------------------------------ file

    def _save_checked(self) -> None:
        self._save()

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"checked": self.checked, "events": [asdict(e) for e in self.items]},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("schedule could not be saved")

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = [Event(float(e["start"]), str(e["title"]), e.get("repeat", "") if e.get("repeat", "") in REPEATS else "",
                                int(e.get("remind", 10))) for e in raw.get("events", [])]
            self.checked = float(raw.get("checked", self.clock()))  # what fell due while she was off is told once
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            log.error("schedule file unreadable, kept a copy at %s", backup)
            self.items = []

    # ------------------------------------------------------------------ iCal

    def set_external(self, events: list[Event]) -> None:
        with self._lock:
            self.external = events


def _ics_moment(value: str) -> tuple[float, bool] | None:
    """(epoch, all day) of a DTSTART value: 20261105T150000Z, 20261105T150000 or 20261105. Without a Z it is taken as local
    time: a time zone named by TZID is not converted, which is right when the calendar is in the user's own zone."""
    try:
        if value.endswith("Z"):
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc).timestamp(), False
        if "T" in value:
            return dt.datetime.strptime(value, "%Y%m%dT%H%M%S").timestamp(), False
        return dt.datetime.strptime(value, "%Y%m%d").timestamp(), True
    except ValueError:
        return None


def parse_ics(text: str, remind: int = 10) -> list[Event]:
    """The events of an iCal file. Lines may be folded; unknown properties are ignored; a broken event is skipped."""
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        else:
            lines.append(raw)
    events, current = [], None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current and "DTSTART" in current:
                moment = _ics_moment(current["DTSTART"])
                if moment is not None:
                    title = current.get("SUMMARY", "событие").replace("\\,", ",").replace("\\;", ";").replace("\\n", " ").strip()
                    events.append(Event(moment[0], title or "событие", _ics_repeat(current.get("RRULE", "")), remind, moment[1], "ics"))
            current = None
        elif current is not None and ":" in line:
            key, _, value = line.partition(":")
            current[key.split(";")[0].upper()] = value.strip()
    return events


def _ics_repeat(rule: str) -> str:
    parts = dict(p.split("=", 1) for p in rule.split(";") if "=" in p)
    if parts.get("FREQ") == "DAILY" and parts.get("INTERVAL", "1") == "1" and "UNTIL" not in parts and "COUNT" not in parts:
        return "daily"
    if parts.get("FREQ") == "WEEKLY" and parts.get("INTERVAL", "1") == "1" and "UNTIL" not in parts and "COUNT" not in parts:
        days = parts.get("BYDAY", "").split(",") if parts.get("BYDAY") else []
        if sorted(days) == sorted(["MO", "TU", "WE", "TH", "FR"]):
            return "weekdays"
        if len(days) <= 1:
            return "weekly"
    return ""


def load_ics_sources(sources: list[str], remind: int = 10, timeout: float = 15.0) -> list[Event]:
    """Every configured calendar: a path or an http(s) address. One that fails is logged and skipped. The address itself is
    the user's secret (a Google calendar's "private address"), so it never goes to the log."""
    import urllib.request

    events: list[Event] = []
    for source in sources:
        try:
            if source.startswith(("http://", "https://", "webcal://")):
                url = source.replace("webcal://", "https://", 1)
                with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - the user's own setting
                    text = response.read().decode("utf-8", "replace")
            else:
                text = Path(source).read_text(encoding="utf-8", errors="replace")
            events += parse_ics(text, remind)
        except Exception as error:  # noqa: BLE001 - offline, moved, not a calendar: the rest still count
            log.warning("a calendar could not be read: %s", type(error).__name__)
    return events
