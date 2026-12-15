"""What she did a moment ago, so that the next phrase can lean on it.

    «открой ютуб»  ->  «теперь найди Imagine Dragons»  ->  «включи первый»

The second phrase means YouTube and the third means the first video of that search, though neither says so. The rules
(commands/engine.py, `_follow_up`) read this context; the language model is not asked. That keeps a follow-up as fast and
as predictable as any other command, and it runs through the same registry, validation and confirmations.

Kept in memory only, for a few minutes, and only the last successful command: what the user said is not written anywhere.
`history` holds the tool ids of the last commands (never their values), for the log and for a future "what did you do".
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

TTL_S = 180.0  # a follow-up is said soon after; later the same words are a new request
HISTORY = 20


@dataclass(frozen=True)
class Recent:
    tool: str
    params: dict[str, Any] = field(default_factory=dict)
    at: float = 0.0
    place: str = ""  # "youtube" | "music" | "web" | "": where the user is now, as far as the command tells


def place_of(tool: str, params: dict[str, Any]) -> str:
    """Where a command took the user, when it says so: the place a follow-up is about."""
    if tool == "web.youtube":
        return "youtube"
    if tool in ("music.play", "music.wave"):
        return "music"
    if tool == "web.search":
        return "web"
    if tool in ("web.open", "apps.open"):
        where = f"{params.get('value', '')} {params.get('label', '')}".lower()
        if "youtube" in where or "ютуб" in where:
            return "youtube"
        if "music.yandex" in where or "яндекс музык" in where or "yandex music" in where or "yandexmusic" in where:
            return "music"
    return ""


class ActionContext:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._last: Recent | None = None
        self.history: deque[tuple[float, str, bool]] = deque(maxlen=HISTORY)  # (when, tool id, ok): never the values

    def note(self, tool: str, params: dict[str, Any] | None, ok: bool) -> None:
        """A command ran. A failed one changes nothing: the user is still where the last one that worked left them."""
        now = self.clock()
        self.history.append((now, tool, ok))
        if not ok:
            return
        place = place_of(tool, params or {})
        if not place and self._last is not None and not tool.startswith(("web.", "apps.", "music.", "files.", "windows.")):
            return  # the volume, a timer, a screenshot: the user has not gone anywhere, the place stays
        self._last = Recent(tool, dict(params or {}), now, place)

    def recent(self) -> Recent | None:
        """The last command that took the user somewhere, while it is still fresh."""
        if self._last is None or self.clock() - self._last.at > TTL_S:
            return None
        return self._last

    def clear(self) -> None:
        self._last = None
        self.history.clear()
