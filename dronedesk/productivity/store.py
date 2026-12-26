"""One SQLite file (`productivity.db` in the data folder) for reminders and their history, memory, projects, and the tool log.

One connection, guarded by one lock: commands run on the worker thread, announcements on the interface thread, and
SQLite in WAL mode handles both without blocking either for long. The schema has a version number, and `_migrate`
brings an older file up to date. A file that cannot be opened is copied aside, never deleted.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

log = logging.getLogger("dronedesk.store")

SCHEMA_VERSION = 1
TOOL_LOG_KEEP = 2000

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    due REAL NOT NULL,             -- epoch seconds of the next time it is said
    repeat TEXT NOT NULL DEFAULT '',  -- '' | daily | weekdays | weekly | monthly
    anchor_day INTEGER,            -- monthly: the day of the month asked for (31 stays 31 after a short month)
    status TEXT NOT NULL DEFAULT 'pending',  -- pending | fired | done | cancelled | dismissed
    related TEXT NOT NULL DEFAULT '',  -- a file or folder to open from the card
    created REAL NOT NULL,
    updated REAL NOT NULL,
    source TEXT NOT NULL DEFAULT ''   -- '' | 'timers.json' | 'schedule.json' (imported once)
);
CREATE INDEX IF NOT EXISTS reminders_due ON reminders (status, due);
CREATE TABLE IF NOT EXISTS reminder_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reminder_id INTEGER NOT NULL,
    event TEXT NOT NULL,            -- created | fired | missed | done | snoozed | cancelled | dismissed | edited
    at REAL NOT NULL,
    due REAL,
    text TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS history_at ON reminder_history (at);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,             -- preference | app | directory | routine | note
    key TEXT NOT NULL,              -- normalised name, the index
    title TEXT NOT NULL,            -- as the user said it
    value TEXT NOT NULL,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    UNIQUE (kind, key)
);
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT NOT NULL UNIQUE,       -- normalised name
    name TEXT NOT NULL,             -- "AeroCash"
    description TEXT NOT NULL DEFAULT '',
    path TEXT NOT NULL DEFAULT '',  -- the project folder ('' until known)
    created REAL NOT NULL,
    updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    tool TEXT NOT NULL,
    ok INTEGER NOT NULL,
    ms REAL NOT NULL,
    error TEXT NOT NULL DEFAULT ''  -- an error type, never a parameter value
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at REAL NOT NULL,
    source TEXT NOT NULL,           -- command | model | agent | plan
    tool TEXT NOT NULL,
    decision TEXT NOT NULL,         -- ran | failed | asked | confirmed | declined | blocked | stopped
    ok INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT ''   -- what she said about it, secrets hidden (agent/activity.py)
);
CREATE INDEX IF NOT EXISTS activity_at ON activity (at);
"""
ACTIVITY_KEEP = 2000  # rows; and nothing older than ACTIVITY_DAYS
ACTIVITY_DAYS = 30


class Store:
    def __init__(self, path: Path | None) -> None:
        """`path` None: an in-memory database (tests)."""
        self.path = path
        self._lock = threading.RLock()
        self.db = self._open()

    def _open(self) -> sqlite3.Connection:
        target = ":memory:" if self.path is None else str(self.path)
        try:
            db = self._connect(target)
        except sqlite3.DatabaseError:
            assert self.path is not None
            backup = self.path.with_suffix(f".broken-{int(time.time())}.db")
            shutil.copy2(self.path, backup)
            self.path.unlink()
            log.error("productivity.db unreadable, kept a copy at %s", backup)
            db = self._connect(target)
        return db

    @staticmethod
    def _connect(target: str) -> sqlite3.Connection:
        db = sqlite3.connect(target, check_same_thread=False, timeout=5.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript(_SCHEMA)
        db.execute("PRAGMA integrity_check").fetchone()
        row = db.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if row is None:
            db.execute("INSERT INTO meta VALUES ('schema', ?)", (str(SCHEMA_VERSION),))
        return db

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """One transaction: everything inside commits together or not at all."""
        with self._lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.db.execute(sql, args).fetchall()

    def meta(self, key: str, default: str = "") -> str:
        rows = self.query("SELECT value FROM meta WHERE key=?", (key,))
        return rows[0]["value"] if rows else default

    def set_meta(self, key: str, value: str) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO meta VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # ------------------------------------------------------------------ tool log

    def log_tool(self, entry) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO tool_log (at, tool, ok, ms, error) VALUES (?, ?, ?, ?, ?)",
                       (time.time(), entry.tool, int(entry.ok), round(entry.ms, 1), entry.error[:120]))
            db.execute("DELETE FROM tool_log WHERE id <= (SELECT MAX(id) FROM tool_log) - ?", (TOOL_LOG_KEEP,))

    # ------------------------------------------------------------------ the activity log (agent/activity.py)

    def log_activity(self, at: float, source: str, tool: str, decision: str, ok: bool, note: str) -> None:
        with self.tx() as db:
            db.execute("INSERT INTO activity (at, source, tool, decision, ok, note) VALUES (?, ?, ?, ?, ?, ?)",
                       (at, source[:20], tool[:80], decision[:20], int(ok), note[:240]))
            db.execute("DELETE FROM activity WHERE id <= (SELECT MAX(id) FROM activity) - ? OR at < ?",
                       (ACTIVITY_KEEP, at - ACTIVITY_DAYS * 86400))

    def activity(self, limit: int = 200) -> list[sqlite3.Row]:
        return self.query("SELECT at, source, tool, decision, ok, note FROM activity ORDER BY id DESC LIMIT ?", (limit,))

    def clear_activity(self) -> None:
        with self.tx() as db:
            db.execute("DELETE FROM activity")

    def close(self) -> None:
        with self._lock:
            self.db.close()
