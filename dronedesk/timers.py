"""Timers, reminders and alarms: "поставь таймер на 5 минут", "напомни через час позвонить маме".

A TimerBook is a list of things that fall due at a moment in time. It knows nothing about speech or the screen: the
assistant asks it what is due and announces that. It survives a restart, because a reminder lost when the program
restarted is the one failure a reminder must not have: the file in the data folder holds only the moment, how long it
was set for and the words the user said ("позвонить маме"), nothing else.

A timer that fell due while the program was not running is announced the next time it starts (and says it was late).
"""

from __future__ import annotations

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

log = logging.getLogger("dronedesk.timers")

MAX_TIMERS = 12
MAX_SECONDS = 48 * 3600  # "на 3 дня" is a calendar, not a timer
LATE_AFTER = 90  # seconds: later than this and the announcement says it was missed
KINDS = ("timer", "reminder", "alarm")


@dataclass
class Timer:
    due: float  # epoch seconds
    seconds: int  # how long it was set for (0 for an alarm at a clock time)
    label: str = ""  # what to remind about
    kind: str = "timer"  # timer | reminder | alarm

    def announcement(self, late: float = 0.0) -> str:
        if self.kind == "alarm":
            text = "Будильник."
        elif self.kind == "reminder" and self.label:
            text = f"Напоминаю: {self.label}."
        else:
            text = f"Таймер на {spell_seconds(self.seconds)} сработал."
        return f"Пока меня не было, сработало. {text}" if late > LATE_AFTER else text


def _plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    return {1: one, 2: few, 3: few, 4: few}.get(n % 10, many)


def spell_seconds(total: int) -> str:
    """"5 минут", "1 час 30 минут", "45 секунд": how a length of time is said (digits: the voice reads them well)."""
    total = max(0, int(round(total)))
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    parts = []
    if hours:
        parts.append(f"{hours} {_plural(hours, 'час', 'часа', 'часов')}")
    if minutes:
        parts.append(f"{minutes} {_plural(minutes, 'минута', 'минуты', 'минут')}")
    if seconds or not parts:
        parts.append(f"{seconds} {_plural(seconds, 'секунда', 'секунды', 'секунд')}")
    return " ".join(parts[:2]) if hours else " ".join(parts)


def clock_text(seconds: float) -> str:
    """"4:12" or "1:02:10": the countdown on the chip over the character."""
    seconds = max(0, int(seconds + 0.999))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip()


class TimerBook:
    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self.items: list[Timer] = []
        # A timer is set on the command thread and checked on the interface thread: one lock around every change
        self._lock = threading.RLock()
        self._load()

    # ------------------------------------------------------------ the list

    def add(self, seconds: int, label: str = "", kind: str = "timer") -> Timer:
        """Raises ValueError for a length that is not a timer's, or when there are too many already."""
        if not 1 <= seconds <= MAX_SECONDS:
            raise ValueError("length")
        with self._lock:
            if len(self.items) >= MAX_TIMERS:
                raise ValueError("full")
            timer = Timer(self.clock() + seconds, int(seconds), label.strip(), kind if kind in KINDS else "timer")
            self.items.append(timer)
            self.items.sort(key=lambda t: t.due)
            self._save()
            return timer

    def remaining(self, timer: Timer) -> float:
        return max(0.0, timer.due - self.clock())

    def next(self) -> Timer | None:
        with self._lock:
            return self.items[0] if self.items else None

    def pop_due(self) -> list[tuple[Timer, float]]:
        """The timers that have fallen due, each with how late it is (seconds), removed from the list."""
        with self._lock:
            now = self.clock()
            due = [t for t in self.items if t.due <= now]
            if due:
                self.items = [t for t in self.items if t.due > now]
                self._save()
            return [(t, now - t.due) for t in due]

    def cancel(self, label: str = "", everything: bool = False) -> list[Timer]:
        """No label: the nearest one. A label: every one whose words contain it. `everything`: all of them."""
        with self._lock:
            if not self.items:
                return []
            if everything:
                gone = list(self.items)
            elif label.strip():
                words = [w for w in _norm(label).split() if w not in ("про", "о", "об", "на", "с", "для", "что")]
                if words == ["будильник"]:
                    gone = [t for t in self.items if t.kind == "alarm"]
                else:  # by stems, so that "про маму" finds "позвонить маме"
                    gone = [t for t in self.items if all(w[:max(3, len(w) - 2)] in _norm(t.label) for w in words)]
            else:
                gone = [self.items[0]]
            if gone:
                self.items = [t for t in self.items if t not in gone]
                self._save()
            return gone

    def describe(self) -> str:
        """For "сколько осталось": the nearest one, and how many more."""
        with self._lock:
            if not self.items:
                return "Таймеров нет."
            first = self.items[0]
            left = spell_seconds(round(self.remaining(first)))
            what = {"alarm": " до будильника", "reminder": f" до напоминания «{first.label}»"}.get(first.kind, "")
            text = f"Осталось {left}{what}."
            more = len(self.items) - 1
            if more:
                text += f" Ещё {more} {_plural(more, 'таймер', 'таймера', 'таймеров')}."
            return text

    # -------------------------------------------------------------- the file

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps([asdict(t) for t in self.items], ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("timers could not be saved")

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.items = sorted((Timer(float(r["due"]), int(r["seconds"]), str(r.get("label", "")),
                                        r.get("kind") if r.get("kind") in KINDS else "timer") for r in raw),
                                key=lambda t: t.due)[:MAX_TIMERS]
        except (OSError, ValueError, KeyError, TypeError):
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")  # never silently throw the user's file away
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            log.error("timers file unreadable, kept a copy at %s", backup)
            self.items = []
