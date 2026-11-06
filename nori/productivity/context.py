"""What "его", "это письмо", "этот файл" refer to: the last things the user's commands produced.

Kept in memory only, and only for a short while (FRESH_S), so "открой его" an hour later does not open some old file.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

FRESH_S = 15 * 60


class Context:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._items: dict[str, tuple[float, Any]] = {}
        self._lock = threading.Lock()

    def put(self, kind: str, value: Any) -> None:
        with self._lock:
            self._items[kind] = (self.clock(), value)

    def get(self, kind: str) -> Any:
        with self._lock:
            hit = self._items.get(kind)
            if hit is None or self.clock() - hit[0] > FRESH_S:
                return None
            return hit[1]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
