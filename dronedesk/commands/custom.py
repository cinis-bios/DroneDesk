"""The user's own commands: a phrase of theirs that stands for a few ordinary commands.

    «рабочий режим»  ->  «открой хром», «громкость 30», «включи музыку»

A step is a command she already understands, written the way it would be said. Nothing else can be put into one: no
program path, no shell line, no script. Each step is read by the same rules as a spoken phrase (commands/engine.py) and
runs through the same registry with the same checks, so a step that has to be confirmed ("выключи компьютер", "отправь
сообщение") cannot hide inside a chain: such a chain does not run at all. The language model never writes these.

The file (`commands.json` in the data folder) is plain JSON the user can read, edit, back up or delete.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .normalize import normalize

log = logging.getLogger("dronedesk.custom")

MAX_COMMANDS = 100
MAX_STEPS = 6
MAX_PHRASE = 60
MAX_STEP = 120


@dataclass
class CustomCommand:
    phrase: str  # as the user wrote it
    steps: list[str] = field(default_factory=list)  # ordinary commands, in the order they run

    @property
    def key(self) -> str:
        return normalize(self.phrase)


class CustomStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._items: dict[str, CustomCommand] = {}
        self._load()

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for item in raw.get("commands", [])[:MAX_COMMANDS]:
                command = CustomCommand(str(item["phrase"])[:MAX_PHRASE],
                                        [str(s)[:MAX_STEP] for s in item.get("steps", []) if str(s).strip()][:MAX_STEPS])
                if command.key and command.steps:
                    self._items[command.key] = command
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            backup = self.path.with_suffix(f".broken-{int(time.time())}.json")
            try:
                shutil.copy2(self.path, backup)
            except OSError:
                pass
            log.error("own commands unreadable (%s), kept a copy at %s", type(error).__name__, backup)

    def _save(self) -> None:
        if self.path is None:
            return
        tmp = self.path.with_suffix(".tmp")
        data = {"commands": [asdict(c) for c in self.all()]}
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.path)

    def all(self) -> list[CustomCommand]:
        return sorted(self._items.values(), key=lambda c: c.key)

    def find(self, *spoken: str) -> CustomCommand | None:
        """The command whose phrase is exactly one of these readings of what was said (no guessing by likeness: a
        chain of actions must not start from a phrase that merely resembles its name)."""
        for text in spoken:
            hit = self._items.get(normalize(text)) if text else None
            if hit is not None:
                return hit
        return None

    def save(self, phrase: str, steps: list[str], replaces: str = "") -> CustomCommand:
        """Add a command or change one (`replaces`: the phrase it had before the edit)."""
        command = CustomCommand(" ".join(phrase.split())[:MAX_PHRASE], [" ".join(s.split())[:MAX_STEP] for s in steps if s.strip()][:MAX_STEPS])
        if not command.key or not command.steps:
            raise ValueError("empty command")
        with self._lock:
            old = normalize(replaces) if replaces else ""
            if command.key not in self._items and old not in self._items and len(self._items) >= MAX_COMMANDS:
                raise ValueError("too many commands")
            if old and old != command.key:
                self._items.pop(old, None)
            self._items[command.key] = command
            self._save()
        return command

    def remove(self, phrase: str) -> bool:
        with self._lock:
            if self._items.pop(normalize(phrase), None) is None:
                return False
            self._save()
        return True
