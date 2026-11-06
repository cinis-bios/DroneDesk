"""What the user asked DroneDesk to remember about their work: projects, preferences, favourite apps, folders, routines.

Opt-in and explicit: something is stored only when the user says "запомни…" (or adds it in the memory panel), and only
when memory is switched on (`memory_enabled`). Passwords, codes and keys are refused (`looks_secret`). Conversations
are never stored here (the separate chat history in chat.json has its own switch).

Retrieval for the language model is by keywords on an index, a handful of entries at most: the database is never put
into the prompt whole.

The plain facts of knowledge.json ("запомни, что у меня кошка") stay where they are; `MemoryView` shows both together.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .store import Store

KINDS = ("preference", "app", "directory", "routine", "note")
MAX_ENTRIES = 500
_SECRET = re.compile(r"\b(?:парол\w*|password|pin|пин[- ]?код\w*|cvv|cvc|токен\w*|token|api[- _]?key|ключ\w* api|"
                     r"секретн\w+ (?:слов|код|вопрос)\w*|код\w* (?:из смс|подтвержден\w*)|номер\w* карт\w*|сид[- ]?фраз\w*|"
                     r"seed phrase)\b", re.IGNORECASE)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text) or _CARD.search(text))


def key_of(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", text.lower().replace("ё", "е")).split())


@dataclass
class Project:
    id: int
    name: str
    description: str
    path: str


@dataclass
class Memory:
    id: int
    kind: str
    title: str
    value: str
    updated: float


class Refused(ValueError):
    """Not stored: the message is said to the user."""


class ProjectMemory:
    def __init__(self, store: Store, enabled: Callable[[], bool] = lambda: True, clock: Callable[[], float] = time.time) -> None:
        self.store = store
        self.enabled = enabled
        self.clock = clock

    def _guard(self, *texts: str) -> None:
        if not self.enabled():
            raise Refused("Память отключена в настройках.")
        if any(looks_secret(t) for t in texts):
            raise Refused("Пароли, коды и номера карт я не запоминаю.")

    # ------------------------------------------------------------------ projects

    def save_project(self, name: str, description: str = "", path: str = "") -> Project:
        name = " ".join(name.split()).strip(" .,«»\"")
        if not name:
            raise Refused("Не расслышала название проекта.")
        self._guard(name, description)
        now, key = self.clock(), key_of(name)
        with self.store.tx() as db:
            if db.execute("SELECT COUNT(*) FROM projects").fetchone()[0] >= MAX_ENTRIES:
                raise Refused("Проектов слишком много, удалите ненужные.")
            db.execute("INSERT INTO projects (key, name, description, path, created, updated) VALUES (?, ?, ?, ?, ?, ?)"
                       " ON CONFLICT(key) DO UPDATE SET description=CASE WHEN excluded.description='' THEN description"
                       " ELSE excluded.description END, path=CASE WHEN excluded.path='' THEN path ELSE excluded.path END,"
                       " name=excluded.name, updated=excluded.updated", (key, name, description.strip(), path, now, now))
        return self.project(name)  # type: ignore[return-value]

    def project(self, name: str) -> Project | None:
        """Exact by key, then a project whose name is one of the words said ("открой проект аэрокэш" must be said as
        written; the entity layer handles respelling)."""
        key = key_of(name)
        rows = self.store.query("SELECT * FROM projects WHERE key=?", (key,))
        if not rows:
            words = set(key.split())
            rows = [r for r in self.store.query("SELECT * FROM projects") if r["key"] in words or (key and key in r["key"].split())]
        return Project(rows[0]["id"], rows[0]["name"], rows[0]["description"], rows[0]["path"]) if rows else None

    def projects(self) -> list[Project]:
        return [Project(r["id"], r["name"], r["description"], r["path"])
                for r in self.store.query("SELECT * FROM projects ORDER BY name")]

    def project_paths(self) -> list[str]:
        return [p.path for p in self.projects() if p.path]

    def set_project_path(self, name: str, path: str) -> Project | None:
        project = self.project(name)
        if project is None:
            return None
        with self.store.tx() as db:
            db.execute("UPDATE projects SET path=?, updated=? WHERE id=?", (path, self.clock(), project.id))
        return self.project(project.name)

    def delete_project(self, name: str) -> Project | None:
        project = self.project(name)
        if project is not None:
            with self.store.tx() as db:
                db.execute("DELETE FROM projects WHERE id=?", (project.id,))
        return project

    # ------------------------------------------------------------------ other memories

    def save(self, kind: str, title: str, value: str) -> Memory:
        if kind not in KINDS:
            raise Refused("Такое я не запоминаю.")
        title, value = " ".join(title.split()), " ".join(value.split())
        if not title or not value:
            raise Refused("Нечего запоминать.")
        self._guard(title, value)
        now = self.clock()
        with self.store.tx() as db:
            if db.execute("SELECT COUNT(*) FROM memories").fetchone()[0] >= MAX_ENTRIES:
                raise Refused("Память переполнена, удалите ненужное.")
            db.execute("INSERT INTO memories (kind, key, title, value, created, updated) VALUES (?, ?, ?, ?, ?, ?)"
                       " ON CONFLICT(kind, key) DO UPDATE SET value=excluded.value, title=excluded.title,"
                       " updated=excluded.updated", (kind, key_of(title), title, value, now, now))
        row = self.store.query("SELECT * FROM memories WHERE kind=? AND key=?", (kind, key_of(title)))[0]
        return Memory(row["id"], row["kind"], row["title"], row["value"], row["updated"])

    def all(self) -> list[Memory]:
        return [Memory(r["id"], r["kind"], r["title"], r["value"], r["updated"])
                for r in self.store.query("SELECT * FROM memories ORDER BY updated DESC")]

    def edit(self, memory_id: int, value: str) -> bool:
        self._guard(value)
        with self.store.tx() as db:
            return db.execute("UPDATE memories SET value=?, updated=? WHERE id=?",
                              (" ".join(value.split()), self.clock(), memory_id)).rowcount == 1

    def delete(self, memory_id: int) -> bool:
        with self.store.tx() as db:
            return db.execute("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount == 1

    def last(self) -> Memory | None:
        items = self.all()
        return items[0] if items else None

    def find(self, about: str) -> list[Memory]:
        stems = [w[:max(3, len(w) - 2)] for w in key_of(about).split() if len(w) > 2]
        if not stems:
            return []
        return [m for m in self.all() if all(s in key_of(f"{m.title} {m.value}") for s in stems)]

    def clear(self) -> int:
        with self.store.tx() as db:
            gone = db.execute("DELETE FROM memories").rowcount + db.execute("DELETE FROM projects").rowcount
        return gone

    # ------------------------------------------------------------------ retrieval

    def relevant(self, text: str, limit: int = 4) -> list[str]:
        """A few lines for the language model: the entries sharing the most word stems with the request."""
        if not self.enabled():
            return []
        stems = {w[:max(3, len(w) - 2)] for w in key_of(text).split() if len(w) > 2}
        if not stems:
            return []
        scored = []
        for p in self.projects():
            hay = key_of(f"{p.name} {p.description}")
            score = sum(1 for s in stems if s in hay)
            if score:
                scored.append((score, f"проект {p.name}: {p.description or 'без описания'}"))
        for m in self.all():
            hay = key_of(f"{m.title} {m.value}")
            score = sum(1 for s in stems if s in hay)
            if score:
                scored.append((score, f"{m.title}: {m.value}"))
        scored.sort(key=lambda pair: -pair[0])
        return [line for _score, line in scored[:limit]]

    def export(self, target: Path, facts: list[str] | None = None) -> Path:
        data = {"projects": [p.__dict__ for p in self.projects()], "memories": [m.__dict__ for m in self.all()],
                "facts": list(facts or []), "exported": time.strftime("%Y-%m-%d %H:%M")}
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return target
