"""User aliases: "Запомни YouTube Music под названием музыка".

A plain JSON file the user can read, edit, back up or delete. Nothing else
is remembered - no conversation history, no recordings, no credentials.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .commands.names import candidates
from .commands.normalize import normalize

log = logging.getLogger("dronedesk.memory")


@dataclass
class Alias:
    name: str  # normalised spoken name
    kind: str  # "url" | "app" | "folder" | "uri"
    value: str
    label: str
    created: float


class AliasStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._items: dict[str, Alias] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for item in raw.get("aliases", []):
                alias = Alias(**item)
                self._items[alias.name] = alias
        except (OSError, json.JSONDecodeError, TypeError, AttributeError) as error:
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")
            shutil.copy2(self.path, backup)
            log.error("aliases unreadable (%s), kept a copy at %s", error, backup)

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        data = {"aliases": [asdict(a) for a in sorted(self._items.values(), key=lambda a: a.name)]}
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, name: str, kind: str, value: str, label: str) -> Alias:
        alias = Alias(normalize(name), kind, value, label, time.time())
        with self._lock:
            self._items[alias.name] = alias
            self._save()
        return alias

    def remove(self, name: str) -> Alias | None:
        with self._lock:
            for candidate in candidates(name):
                if candidate in self._items:
                    removed = self._items.pop(candidate)
                    self._save()
                    return removed
        return None

    def find(self, name: str) -> Alias | None:
        for candidate in candidates(name):
            hit = self._items.get(candidate)
            if hit:
                return hit
        return None

    def all(self) -> list[Alias]:
        return sorted(self._items.values(), key=lambda a: a.name)
