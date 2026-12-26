"""The activity log: every action DroneDesk takes or refuses, who asked for it, and what came of it.

One row per decision: a command run at once, a question asked before an action, the answer to it, an action refused by a
Never rule, an agent task stopped. The note is what she said about it, with secrets hidden (privacy.redact) and cut short;
the parameters themselves are never written down. Kept in productivity.db (the last 2000 rows, 30 days at most); without
a database (tests, or before the productivity layer is up) the last rows stay in memory only.

The user can switch it off (agent.activity_log) and clear it on the Activity page.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from ..privacy import redact

log = logging.getLogger("dronedesk.activity")

SOURCES = ("command", "model", "agent", "plan")
DECISIONS = ("ran", "failed", "asked", "confirmed", "declined", "blocked", "stopped")
MEMORY_KEEP = 300


@dataclass(frozen=True)
class Entry:
    at: float
    source: str  # command | model | agent | plan
    tool: str
    decision: str  # ran | failed | asked | confirmed | declined | blocked | stopped
    ok: bool
    note: str = ""


class ActivityLog:
    def __init__(self, store=None, enabled: bool = True, clock: Callable[[], float] = time.time) -> None:
        self.store = store  # productivity.store.Store, or None
        self.enabled = enabled
        self.clock = clock
        self._memory: list[Entry] = []
        self._lock = threading.Lock()
        self._listeners: list[Callable[[], None]] = []
        self.version = 0  # grows with every row: a page redraws only when it changed

    def listen(self, callback: Callable[[], None]) -> None:
        self._listeners.append(callback)

    def add(self, source: str, tool: str, decision: str, ok: bool = True, note: str = "") -> None:
        if not self.enabled:
            return
        note = redact(" ".join((note or "").split()))[:240]
        entry = Entry(self.clock(), source if source in SOURCES else "command", tool or "", decision, bool(ok), note)
        try:
            if self.store is not None:
                self.store.log_activity(entry.at, entry.source, entry.tool, entry.decision, entry.ok, entry.note)
            else:
                with self._lock:
                    self._memory.append(entry)
                    del self._memory[:-MEMORY_KEEP]
        except Exception:  # noqa: BLE001 - the log must never break a command
            log.exception("activity row not written")
            return
        self.version += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001
                log.exception("activity listener failed")

    def recent(self, limit: int = 200, source: str = "") -> list[Entry]:
        if self.store is not None:
            try:
                rows = [Entry(r["at"], r["source"], r["tool"], r["decision"], bool(r["ok"]), r["note"])
                        for r in self.store.activity(limit if not source else limit * 5)]
            except Exception:  # noqa: BLE001
                log.exception("activity unreadable")
                rows = []
        else:
            with self._lock:
                rows = list(reversed(self._memory))
        if source:
            rows = [r for r in rows if r.source == source]
        return rows[:limit]

    def clear(self) -> None:
        if self.store is not None:
            self.store.clear_activity()
        with self._lock:
            self._memory.clear()
        self.version += 1
        for callback in list(self._listeners):
            try:
                callback()
            except Exception:  # noqa: BLE001
                log.exception("activity listener failed")
