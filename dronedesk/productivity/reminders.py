"""Reminders: one-time and repeating (daily, weekdays, weekly, monthly), with snooze, done, cancel, edit and history.

They live in SQLite (store.py) and are said by DroneDesk itself (assistant tick -> card + voice), never through Windows
notifications. When DroneDesk is not running nothing can appear. A reminder that fell due meanwhile (the program was
off or the computer slept) is reconciled at the next check according to `missed`: said one by one ("announce"), as one
summary line ("summary"), or only written into the history ("silent").

Times are epoch seconds. Repetition is calculated in wall-clock time of the user's time zone (`tz`: an IANA name from
the settings, or None for the Windows zone), so "каждый день в 9:00" stays at 9:00 across a daylight-saving change.

Duplicate protection: firing claims the row with `UPDATE ... WHERE id=? AND due=? AND status='pending'`, so a reminder
is said once even if two checks race or the clock jumps back.
"""

from __future__ import annotations

import calendar
import datetime as dt
import logging
import time
from dataclasses import dataclass
from typing import Callable

from .store import Store

log = logging.getLogger("dronedesk.reminders")

REPEATS = ("", "daily", "weekdays", "weekly", "monthly")
MISSED_POLICIES = ("announce", "summary", "silent")
LATE_AFTER = 90  # seconds: later than this, it is said as late
OLD_AFTER = 24 * 3600  # missed longer ago than this: only counted, never read out one by one
MAX_PENDING = 200
REPEAT_WORDS = {"daily": "каждый день", "weekdays": "по будням", "weekly": "каждую неделю", "monthly": "каждый месяц"}
_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября",
           "декабря")


@dataclass
class Reminder:
    id: int
    text: str
    due: float
    repeat: str
    status: str
    related: str
    created: float
    anchor_day: int | None = None

    @staticmethod
    def of(row) -> "Reminder":
        return Reminder(row["id"], row["text"], row["due"], row["repeat"], row["status"], row["related"], row["created"],
                        row["anchor_day"])


@dataclass
class Due:
    reminder: Reminder
    late: float  # seconds after its time
    words: str  # what is said


def _zone(tz: str | None):
    if not tz:
        return None
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(tz)
    except Exception:  # noqa: BLE001 - an unknown name falls back to the Windows zone, and the log says so
        log.warning("unknown time zone %r: using the Windows one", tz)
        return None


class ReminderBook:
    def __init__(self, store: Store, clock: Callable[[], float] = time.time, tz: str | None = None,
                 missed: str = "announce") -> None:
        self.store = store
        self.clock = clock
        self.zone = _zone(tz)
        self.missed = missed if missed in MISSED_POLICIES else "announce"
        self.checked = clock()  # set back to the last check of the previous run by `reconcile`

    # ------------------------------------------------------------------ time

    def local(self, moment: float) -> dt.datetime:
        """Wall-clock time (naive) in the user's zone."""
        if self.zone is None:
            return dt.datetime.fromtimestamp(moment)
        return dt.datetime.fromtimestamp(moment, self.zone).replace(tzinfo=None)

    def epoch(self, wall: dt.datetime) -> float:
        if self.zone is None:
            return wall.timestamp()
        return wall.replace(tzinfo=self.zone).timestamp()

    def next_after(self, reminder: Reminder, after: float) -> float | None:
        """The first time of a repeating reminder later than `after`, at the same wall-clock time."""
        if not reminder.repeat:
            return None
        wall = self.local(reminder.due)
        limit = 0
        while self.epoch(wall) <= after and limit < 5000:
            limit += 1
            if reminder.repeat == "daily":
                wall += dt.timedelta(days=1)
            elif reminder.repeat == "weekdays":
                wall += dt.timedelta(days=1)
                while wall.weekday() >= 5:
                    wall += dt.timedelta(days=1)
            elif reminder.repeat == "weekly":
                wall += dt.timedelta(days=7)
            elif reminder.repeat == "monthly":
                year, month = (wall.year + 1, 1) if wall.month == 12 else (wall.year, wall.month + 1)
                day = min(reminder.anchor_day or wall.day, calendar.monthrange(year, month)[1])
                wall = wall.replace(year=year, month=month, day=day)
        return self.epoch(wall)

    def spell(self, moment: float) -> str:
        """"сегодня в 9:00", "завтра в 21:30", "5 декабря в 10:00"."""
        wall, today = self.local(moment), self.local(self.clock()).date()
        if wall.date() == today:
            day = "сегодня"
        elif wall.date() == today + dt.timedelta(days=1):
            day = "завтра"
        else:
            day = f"{wall.day} {_MONTHS[wall.month - 1]}"
        return f"{day} в {wall.hour}:{wall.minute:02d}"

    # ------------------------------------------------------------------ list

    def add(self, due: float, text: str, repeat: str = "", related: str = "", source: str = "") -> Reminder:
        text = " ".join(text.split())
        if not text:
            raise ValueError("text")
        if repeat not in REPEATS:
            raise ValueError("repeat")
        now = self.clock()
        if due < now - 60 and not repeat and not source:
            raise ValueError("past")
        with self.store.tx() as db:
            count = db.execute("SELECT COUNT(*) FROM reminders WHERE status='pending'").fetchone()[0]
            if count >= MAX_PENDING:
                raise ValueError("full")
            anchor = self.local(due).day if repeat == "monthly" else None
            cursor = db.execute(
                "INSERT INTO reminders (text, due, repeat, anchor_day, related, created, updated, source)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (text, float(due), repeat, anchor, related, now, now, source))
            rid = cursor.lastrowid
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, 'created', ?, ?, ?)",
                       (rid, now, due, text))
        return self.get(rid)  # type: ignore[arg-type,return-value]

    def get(self, rid: int) -> Reminder | None:
        rows = self.store.query("SELECT * FROM reminders WHERE id=?", (rid,))
        return Reminder.of(rows[0]) if rows else None

    def pending(self) -> list[Reminder]:
        return [Reminder.of(r) for r in self.store.query("SELECT * FROM reminders WHERE status='pending' ORDER BY due")]

    def fired(self) -> list[Reminder]:
        """Said, but not yet marked done or dismissed: what the card still shows."""
        return [Reminder.of(r) for r in self.store.query("SELECT * FROM reminders WHERE status='fired' ORDER BY due")]

    def on_day(self, day: dt.date) -> list[Reminder]:
        """Pending reminders that fall on this day, repeating ones included."""
        begin = self.epoch(dt.datetime.combine(day, dt.time()))
        end = self.epoch(dt.datetime.combine(day + dt.timedelta(days=1), dt.time()))
        found = []
        for reminder in self.pending():
            moment = reminder.due
            if reminder.repeat and moment < begin:
                moment = self.next_after(reminder, begin - 1) or moment
            if begin <= moment < end:
                found.append(Reminder(reminder.id, reminder.text, moment, reminder.repeat, reminder.status,
                                      reminder.related, reminder.created, reminder.anchor_day))
        return sorted(found, key=lambda r: r.due)

    def overdue(self) -> list[Reminder]:
        now = self.clock()
        return [r for r in self.pending() if r.due <= now] + self.fired()

    def history(self, since: float = 0.0, events: tuple[str, ...] = ()) -> list[dict]:
        sql = "SELECT * FROM reminder_history WHERE at >= ?"
        args: tuple = (since,)
        if events:
            sql += f" AND event IN ({','.join('?' * len(events))})"
            args += events
        return [dict(r) for r in self.store.query(sql + " ORDER BY at", args)]

    def find(self, about: str, statuses: tuple[str, ...] = ("pending", "fired")) -> list[Reminder]:
        """By word stems, so "про маму" finds "позвонить маме"."""
        words = [w for w in _norm(about).split() if w not in _STOP]
        if not words:
            return []
        marks = ",".join("?" * len(statuses))
        rows = self.store.query(f"SELECT * FROM reminders WHERE status IN ({marks}) ORDER BY due", statuses)
        return [Reminder.of(r) for r in rows if all(w[:max(3, len(w) - 2)] in _norm(r["text"]) for w in words)]

    def last_created(self) -> Reminder | None:
        rows = self.store.query("SELECT * FROM reminders WHERE status='pending' ORDER BY created DESC, id DESC LIMIT 1")
        return Reminder.of(rows[0]) if rows else None

    def nearest(self) -> Reminder | None:
        rows = self.store.query("SELECT * FROM reminders WHERE status='pending' ORDER BY due LIMIT 1")
        return Reminder.of(rows[0]) if rows else None

    # ------------------------------------------------------------------ changes

    def _set_status(self, reminder: Reminder, status: str, event: str) -> None:
        now = self.clock()
        with self.store.tx() as db:
            db.execute("UPDATE reminders SET status=?, updated=? WHERE id=?", (status, now, reminder.id))
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, ?, ?, ?, ?)",
                       (reminder.id, event, now, reminder.due, reminder.text))

    def cancel(self, reminder: Reminder) -> None:
        self._set_status(reminder, "cancelled", "cancelled")

    def complete(self, reminder: Reminder) -> None:
        """Done. A repeating one is done for this time: it stays for the next."""
        if reminder.repeat and reminder.status == "fired":
            self._reschedule(reminder, "done")
        elif reminder.repeat:
            self._record(reminder, "done")
        else:
            self._set_status(reminder, "done", "done")

    def dismiss(self, reminder: Reminder) -> None:
        if reminder.repeat:
            self._reschedule(reminder, "dismissed")
        else:
            self._set_status(reminder, "dismissed", "dismissed")

    def snooze(self, reminder: Reminder, minutes: int) -> Reminder:
        """Said again in `minutes`. A repeating one is snoozed as a one-time copy: its own rhythm stays as it was."""
        if not 1 <= minutes <= 24 * 60:
            raise ValueError("minutes")
        due = self.clock() + minutes * 60
        if reminder.repeat:
            copy = self.add(due, reminder.text, "", reminder.related)
            if reminder.status == "fired":
                self._reschedule(reminder, "snoozed")
            return copy
        now = self.clock()
        with self.store.tx() as db:
            db.execute("UPDATE reminders SET due=?, status='pending', updated=? WHERE id=?", (due, now, reminder.id))
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, 'snoozed', ?, ?, ?)",
                       (reminder.id, now, due, reminder.text))
        return self.get(reminder.id)  # type: ignore[return-value]

    def edit(self, reminder: Reminder, due: float | None = None, text: str | None = None) -> Reminder:
        now = self.clock()
        with self.store.tx() as db:
            db.execute("UPDATE reminders SET due=?, text=?, status='pending', updated=? WHERE id=?",
                       (float(due) if due is not None else reminder.due, " ".join((text or reminder.text).split()), now,
                        reminder.id))
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, 'edited', ?, ?, ?)",
                       (reminder.id, now, due, text or reminder.text))
        return self.get(reminder.id)  # type: ignore[return-value]

    def _record(self, reminder: Reminder, event: str, due: float | None = None) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, ?, ?, ?, ?)",
                       (reminder.id, event, self.clock(), reminder.due if due is None else due, reminder.text))

    def _reschedule(self, reminder: Reminder, event: str) -> None:
        nxt = self.next_after(reminder, max(self.clock(), reminder.due))
        now = self.clock()
        with self.store.tx() as db:
            db.execute("UPDATE reminders SET due=?, status='pending', updated=? WHERE id=?", (nxt, now, reminder.id))
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, ?, ?, ?, ?)",
                       (reminder.id, event, now, reminder.due, reminder.text))

    # ------------------------------------------------------------------ due

    def pop_due(self) -> list[Due]:
        """What should be said now, each once. A one-time reminder becomes `fired` (the card keeps it until done or
        dismissed); a repeating one moves on to its next time. Missed ones follow the `missed` policy."""
        now = self.clock()
        rows = self.store.query("SELECT * FROM reminders WHERE status='pending' AND due <= ? ORDER BY due", (now,))
        said: list[Due] = []
        missed_quietly: list[Reminder] = []
        for row in rows:
            reminder = Reminder.of(row)
            late = now - reminder.due
            if not self._claim(reminder, now):
                continue  # another check got it first
            old = late > OLD_AFTER
            if late > LATE_AFTER and (self.missed != "announce" or old):
                missed_quietly.append(reminder)
                continue
            words = f"С опозданием: {reminder.text}." if late > LATE_AFTER else f"Напоминаю: {reminder.text}."
            said.append(Due(reminder, late, words))
        self.checked = now
        if missed_quietly and self.missed != "silent":
            names = ", ".join(r.text for r in missed_quietly[:3])
            more = f" и ещё {len(missed_quietly) - 3}" if len(missed_quietly) > 3 else ""
            said.append(Due(missed_quietly[0], now - missed_quietly[0].due,
                            f"Пропущено напоминаний, пока меня не было: {len(missed_quietly)}. {names}{more}."))
        return said

    def _claim(self, reminder: Reminder, now: float) -> bool:
        with self.store.tx() as db:
            if reminder.repeat:
                nxt = self.next_after(reminder, now)
                cursor = db.execute("UPDATE reminders SET due=?, updated=? WHERE id=? AND due=? AND status='pending'",
                                    (nxt, now, reminder.id, reminder.due))
            else:
                cursor = db.execute("UPDATE reminders SET status='fired', updated=? WHERE id=? AND due=? AND status='pending'",
                                    (now, reminder.id, reminder.due))
            if cursor.rowcount != 1:
                return False
            event = "missed" if now - reminder.due > LATE_AFTER else "fired"
            db.execute("INSERT INTO reminder_history (reminder_id, event, at, due, text) VALUES (?, ?, ?, ?, ?)",
                       (reminder.id, event, now, reminder.due, reminder.text))
        if reminder.repeat:
            reminder.status = "pending"
        else:
            reminder.status = "fired"
        return True

    # ------------------------------------------------------------------ words

    def describe(self, items: list[Reminder], empty: str = "Напоминаний нет.") -> str:
        if not items:
            return empty
        parts = []
        for r in items[:5]:
            when = self.spell(r.due)
            parts.append(f"{when} — {r.text}" + (f" ({REPEAT_WORDS[r.repeat]})" if r.repeat else ""))
        more = f" И ещё {len(items) - 5}." if len(items) > 5 else ""
        return "; ".join(parts) + "." + more

    # ------------------------------------------------------------------ import

    def import_legacy(self, timers=None, schedule=None) -> int:
        """Once: reminders from timers.json and the repeating ones from schedule.json come here, so one list holds
        them all. The old entries are removed from the old files only after they are safely in the database."""
        if self.store.meta("legacy_imported") == "1":
            return 0
        moved = 0
        if timers is not None:
            for timer in [t for t in list(timers.items) if t.kind == "reminder" and t.label]:
                self.add(timer.due, timer.label, source="timers.json")
                moved += 1
            if moved:
                with timers._lock:
                    timers.items = [t for t in timers.items if not (t.kind == "reminder" and t.label)]
                    timers._save()
        if schedule is not None:
            kept = []
            for event in list(schedule.items):
                if event.repeat and event.remind == 0:  # a repeating reminder, not a meeting
                    first = event.start
                    if first < self.clock():
                        probe = Reminder(0, event.title, first, event.repeat, "pending", "", 0)
                        first = self.next_after(probe, self.clock()) or first
                    self.add(first, event.title, event.repeat, source="schedule.json")
                    moved += 1
                else:
                    kept.append(event)
            if len(kept) != len(schedule.items):
                with schedule._lock:
                    schedule.items = kept
                    schedule._save()
        self.store.set_meta("legacy_imported", "1")
        if moved:
            log.info("imported %d reminders from the old files", moved)
        return moved


_STOP = {"про", "о", "об", "на", "с", "для", "что", "в", "и", "мне", "напоминание", "напоминания"}


def _norm(text: str) -> str:
    return " ".join(text.lower().replace("ё", "е").split())
