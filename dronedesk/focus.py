"""Focus mode (docs/IDEAS_PLAN.md item 5): "фокус на 50 минут".

While it lasts she keeps her idle remarks to herself, notices (once per session) when a window from the user's own
list of distractions comes to the front and says so gently, calls the break halfway through a long session and the
end. It is a file (`focus.json` in the data folder), so it survives a restart; a session that ended long before the
start is closed quietly. Closing a distracting program is never done here: the chat offers it as a button, which goes
through the usual permissions.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

log = logging.getLogger("dronedesk.focus")

DEFAULT_MIN = 50
MAX_MIN = 240
BREAK_FROM_MIN = 90  # a session this long gets a break halfway
STALE_S = 600  # ended this long before she started again: closed without a word


@dataclass
class Session:
    start: float
    end: float
    minutes: int
    break_at: float = 0.0  # 0 = no break in this one
    break_said: bool = False
    warned: list[str] = field(default_factory=list)  # distractions already mentioned this session


class Focus:
    def __init__(self, path: Path | None = None, clock: Callable[[], float] = time.time) -> None:
        self.path = path
        self.clock = clock
        self._lock = threading.Lock()
        self.session: Session | None = self._load()

    # ------------------------------------------------------------ the file

    def _load(self) -> Session | None:
        if self.path is None or not self.path.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            session = Session(float(raw["start"]), float(raw["end"]), int(raw["minutes"]), float(raw.get("break_at", 0.0)),
                              bool(raw.get("break_said", False)), [str(w) for w in raw.get("warned", [])][:50])
        except (OSError, ValueError, KeyError, TypeError):
            log.warning("focus.json unreadable: ignored")
            return None
        if self.clock() > session.end + STALE_S:
            self._remove()
            return None
        return session

    def _save(self) -> None:
        if self.path is None:
            return
        if self.session is None:
            self._remove()
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            spare = self.path.with_suffix(".tmp")
            spare.write_text(json.dumps(asdict(self.session), ensure_ascii=False), encoding="utf-8")
            os.replace(spare, self.path)
        except OSError:
            log.exception("focus.json not written")

    def _remove(self) -> None:
        try:
            if self.path is not None:
                self.path.unlink(missing_ok=True)
        except OSError:
            pass

    # ------------------------------------------------------------ the session

    def start(self, minutes: int = DEFAULT_MIN) -> Session:
        minutes = max(5, min(MAX_MIN, int(minutes or DEFAULT_MIN)))
        now = self.clock()
        with self._lock:
            self.session = Session(now, now + minutes * 60, minutes,
                                   now + minutes * 30 if minutes >= BREAK_FROM_MIN else 0.0)
            self._save()
            return self.session

    def stop(self) -> Session | None:
        with self._lock:
            session, self.session = self.session, None
            self._save()
            return session

    def active(self) -> bool:
        session = self.session
        return session is not None and self.clock() < session.end

    def left_min(self) -> int:
        session = self.session
        if session is None:
            return 0
        return max(0, round((session.end - self.clock()) / 60))

    def due(self) -> str:
        """"break" or "end" once each when its time has come, else "". The end closes the session."""
        session = self.session
        if session is None:
            return ""
        now = self.clock()
        with self._lock:
            if now >= session.end:
                self.session = None
                self._save()
                return "end"
            if session.break_at and not session.break_said and now >= session.break_at:
                session.break_said = True
                self._save()
                return "break"
        return ""

    def distraction(self, title: str, names: list[str]) -> str:
        """The first of the user's distractions in this window title that was not mentioned yet this session."""
        session = self.session
        if session is None or not title or not self.active():
            return ""
        lowered = title.lower()
        for name in names:
            word = name.strip().lower()
            if len(word) >= 3 and word in lowered and word not in session.warned:
                with self._lock:
                    session.warned.append(word)
                    self._save()
                return name.strip()
        return ""
