"""What she knows and keeps between runs: facts about the user, the tasks, the notes.

One readable JSON file in the data folder (`knowledge.json`): the user can open it, edit it or delete it. Only what the
user told her to keep ("запомни, что…", "добавь задачу…", "запиши заметку…", "меня зовут…") goes in: no recordings and
no transcripts of what the room said. The facts and the open tasks are what the local language model is shown, so that
it does not have to guess who it is talking to and what is being worked on.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.knowledge")

MAX_FACTS = 60
MAX_TASKS = 100
MAX_NOTES = 500
_STOP = {"про", "о", "об", "на", "с", "для", "что", "в", "и", "мне", "задачу", "задача", "заметку", "заметка"}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip()


def _finds(wanted: str, text: str) -> bool:
    """By stems: "про маму" finds "позвонить маме". An empty question finds nothing."""
    words = [w for w in _norm(wanted).split() if w not in _STOP]
    return bool(words) and all(w[:max(3, len(w) - 2)] in _norm(text) for w in words)


class Knowledge:
    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = path, clock
        self.facts: list[str] = []
        self.tasks: list[dict] = []  # {"text": ..., "done": bool, "created": epoch}
        self.notes: list[dict] = []  # {"text": ..., "created": epoch}
        self.days: list = []  # days.DayNote: "у меня в пятницу экзамен" (docs/IDEAS_PLAN.md item 8)
        self._lock = threading.RLock()
        self._load()

    # ------------------------------------------------------------------ facts

    def remember(self, fact: str) -> bool:
        """False when she knew it already."""
        fact = fact.strip().rstrip(".")
        with self._lock:
            if not fact or any(_norm(f) == _norm(fact) for f in self.facts):
                return False
            self.facts.append(fact)
            del self.facts[:-MAX_FACTS]
            self._save()
            return True

    def forget(self, about: str) -> list[str]:
        with self._lock:
            gone = [f for f in self.facts if _finds(about, f)]
            days = [d for d in self.days if _finds(about, d.what) or _finds(about, d.en)]
            if gone or days:
                self.facts = [f for f in self.facts if f not in gone]
                self.days = [d for d in self.days if d not in days]
                self._save()
            from . import i18n

            return gone + [d.en if i18n.en() else d.what for d in days]

    def forget_everything(self) -> int:
        with self._lock:
            count = len(self.facts) + len(self.days)
            self.facts, self.days = [], []
            self._save()
            return count

    # ------------------------------------------------------------------ days

    def add_day(self, note) -> bool:
        """A dated note ("экзамен" on a date); the same event on the same day is kept once. False when it was there."""
        from .days import MAX_DAYS

        with self._lock:
            if any(d.what == note.what and d.date == note.date for d in self.days):
                return False
            self.days.append(note)
            del self.days[:-MAX_DAYS]
            self._save()
            return True

    def day_notes(self, today=None) -> list:
        """The dated notes still worth keeping; the old ones go away here."""
        import datetime as dt

        from .days import fresh

        with self._lock:
            kept = fresh(self.days, today or dt.date.fromtimestamp(self.clock()))
            if len(kept) != len(self.days):
                self.days = kept
                self._save()
            return list(kept)

    def mark_day(self, note, flag: str) -> None:
        with self._lock:
            setattr(note, flag, True)
            self._save()

    def forget_last_day(self, within_s: float = 3600.0):
        """"Забудь это": the dated note made last, if it was made in the last hour; else None."""
        with self._lock:
            if not self.days:
                return None
            last = max(self.days, key=lambda d: d.created)
            if self.clock() - last.created > within_s:
                return None
            self.days.remove(last)
            self._save()
            return last

    # ------------------------------------------------------------------ tasks

    def add_task(self, text: str) -> None:
        with self._lock:
            self.tasks.append({"text": text.strip(), "done": False, "created": self.clock()})
            del self.tasks[:-MAX_TASKS]
            self._save()

    def open_tasks(self) -> list[str]:
        with self._lock:
            return [t["text"] for t in self.tasks if not t["done"]]

    def finish_task(self, about: str = "") -> list[str]:
        """Mark as done: the ones matching `about`, or with no words the oldest open one (the current task)."""
        with self._lock:
            open_ = [t for t in self.tasks if not t["done"]]
            hit = [t for t in open_ if _finds(about, t["text"])] if about.strip() else open_[:1]
            for t in hit:
                t["done"] = True
                t["finished"] = self.clock()  # for the end-of-day summary
            if hit:
                self._save()
            return [t["text"] for t in hit]

    # ------------------------------------------------------------------ notes

    def add_note(self, text: str) -> None:
        with self._lock:
            self.notes.append({"text": text.strip(), "created": self.clock()})
            del self.notes[:-MAX_NOTES]
            self._save()

    def find_notes(self, about: str = "") -> list[str]:
        with self._lock:
            return [n["text"] for n in self.notes if not about.strip() or _finds(about, n["text"])]

    def clear_notes(self) -> int:
        with self._lock:
            count = len(self.notes)
            self.notes = []
            self._save()
            return count

    # ----------------------------------------------------------------- prompt

    def prompt_block(self, facts: int = 12, tasks: int = 5) -> str:
        """For the language model: short, because every word of it costs time on a processor."""
        with self._lock:
            parts = []
            if self.facts:
                parts.append("О пользователе: " + "; ".join(self.facts[-facts:]) + ".")
            open_ = self.open_tasks()
            if open_:
                parts.append("Его задачи: " + "; ".join(open_[:tasks]) + ".")
            soon = self._soon()
            if soon:
                parts.append("Скоро у него: " + "; ".join(soon) + ".")
            return " ".join(parts)

    def _soon(self, ahead: int = 7) -> list[str]:
        import datetime as dt

        today = dt.date.fromtimestamp(self.clock())
        soon = []
        for d in self.days:
            when = dt.date.fromisoformat(d.date)
            if 0 <= (when - today).days <= ahead:
                soon.append(f"{d.what} {when.day:02d}.{when.month:02d}")
        return soon[:4]

    # ------------------------------------------------------------------- file

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"facts": self.facts, "tasks": self.tasks, "notes": self.notes,
                                       "days": [d.as_dict() for d in self.days]},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            log.exception("knowledge could not be saved")

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            self.facts = [str(f) for f in raw.get("facts", [])]
            self.tasks = [{"text": str(t["text"]), "done": bool(t.get("done")), "created": float(t.get("created", 0)),
                           **({"finished": float(t["finished"])} if t.get("finished") else {})}
                          for t in raw.get("tasks", [])]
            self.notes = [{"text": str(n["text"]), "created": float(n.get("created", 0))} for n in raw.get("notes", [])]
            from .days import DayNote

            self.days = [DayNote.of(d) for d in raw.get("days", [])]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")  # never silently throw the user's file away
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            log.error("knowledge file unreadable, kept a copy at %s", backup)
            self.facts, self.tasks, self.notes = [], [], []
