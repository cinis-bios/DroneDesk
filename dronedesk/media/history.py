""""What was that song?" (docs/IDEAS_PLAN.md item 13): the last 20 tracks that played, with the time each began.

Fed by the player whenever the title in front changes (its own files or another program Windows reports). The songs of
the soundtrack that comes with the program are never written here. Kept in `played.json` in the data folder only while
memory is on (settings.memory_enabled); otherwise only in memory, gone at exit. Never sent anywhere.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.history")

MAX_PLAYED = 20
MIN_PLAYED_S = 20.0  # a track skipped within this many seconds is not kept (passed on the way to another)


@dataclass
class Played:
    title: str
    artist: str = ""
    where: str = ""  # "local" or the program's name
    path: str = ""  # the file, for one of the user's own tracks (to play it again)
    at: float = 0.0  # when it began

    def label(self) -> str:
        return f"«{self.title}»" + (f", {self.artist}" if self.artist else "")


class PlayHistory:
    def __init__(self, path: Path | None = None, keep: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.time) -> None:
        self.path, self.keep, self.clock = path, keep, clock
        self._lock = threading.Lock()
        self.items: list[Played] = self._load()
        self._current: Played | None = None  # began, not yet long enough to count

    def _load(self) -> list[Played]:
        if self.path is None or not self.keep() or not self.path.is_file():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            return [Played(str(p["title"]), str(p.get("artist", "")), str(p.get("where", "")), str(p.get("path", "")),
                           float(p.get("at", 0))) for p in raw][-MAX_PLAYED:]
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("played.json unreadable: ignored")
            return []

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            if not self.keep():
                self.path.unlink(missing_ok=True)  # memory switched off: nothing of it stays on disk
                return
            spare = self.path.with_suffix(".tmp")
            spare.write_text(json.dumps([asdict(p) for p in self.items], ensure_ascii=False), encoding="utf-8")
            os.replace(spare, self.path)
        except OSError:
            log.exception("played.json not written")

    def note(self, title: str, artist: str = "", where: str = "", path: str = "", builtin: bool = False) -> None:
        """What plays now (called on every change of title; the same title again changes nothing)."""
        title = (title or "").strip()
        if builtin or not title:
            self._current = None
            return
        now = self.clock()
        with self._lock:
            if self._current is not None and self._current.title == title and self._current.artist == (artist or ""):
                return
            last = self.items[-1] if self.items else None
            if last is not None and last.title == title and last.artist == (artist or "") and now - last.at < 600:
                return  # paused and resumed: the same play
            self._current = Played(title, artist or "", where, path, now)

    def tick(self) -> None:
        """Counts the current track once it has played long enough (the player calls this a few times a second)."""
        current = self._current
        if current is None or self.clock() - current.at < MIN_PLAYED_S:
            return
        with self._lock:
            self._current = None
            self.items.append(current)
            del self.items[:-MAX_PLAYED]
            self._save()

    def recent(self, count: int = MAX_PLAYED) -> list[Played]:
        """Newest first."""
        with self._lock:
            return list(reversed(self.items))[:count]

    def clear(self) -> None:
        with self._lock:
            self.items, self._current = [], None
            self._save()
