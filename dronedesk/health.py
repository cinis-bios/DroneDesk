"""The crash catcher (docs/IDEAS_PLAN.md item 20): when her voice or her hearing stops, she says so once in a bubble and
starts that part again quietly; when it keeps failing, she stops trying and points to the readiness check, whose Fix
button (selfcheck.py, item 19) starts it again by hand.

Only the decision is here: what failed, how often lately, whether to say something, whether to restart. The app does the
restarting (app.py: _part_failed), so this stays a small thing the tests drive with a fake clock.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

from .i18n import T

PARTS = ("voice", "hearing")
LIMIT = 3  # restarts within WINDOW_S; one more failure and she stops trying
WINDOW_S = 600.0


def _restarting(part: str) -> str:
    return (T("Голос сбился. Перезапускаю его, это пара секунд.", "My voice glitched. Restarting it, a couple of seconds.")
            if part == "voice" else T("Слух сбился. Перезапускаю его.", "My hearing glitched. Restarting it."))


def _gave_up(part: str) -> str:
    return (T("Голос сбивается снова и снова, больше не перезапускаю: отвечаю текстом. В «Проверке готовности» есть кнопка "
              "«Перезапустить голос».",
              "My voice keeps failing, so I've stopped restarting it and answer in text. The readiness check has a "
              "“Restart the voice” button.")
            if part == "voice" else
            T("Слух сбивается снова и снова, больше не перезапускаю. В «Проверке готовности» есть кнопка «Перезапустить слух».",
              "My hearing keeps failing, so I've stopped restarting it. The readiness check has a “Restart hearing” button."))


@dataclass(frozen=True)
class Decision:
    restart: bool
    say: str = ""  # a line for the bubble; empty: nothing to say (she already said it)


class Health:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._failures: dict[str, list[float]] = {p: [] for p in PARTS}
        self._errors: dict[str, str] = {p: "" for p in PARTS}
        self._told: dict[str, bool] = {p: False for p in PARTS}
        self._gave_up: dict[str, bool] = {p: False for p in PARTS}

    def failed(self, part: str, error: str = "") -> Decision:
        """A part stopped. The first time (after a quiet while) she says so and it restarts; then it restarts without a
        word; past LIMIT failures within WINDOW_S she says so once more and it stays stopped."""
        now = self.clock()
        with self._lock:
            before = [t for t in self._failures[part] if now - t < WINDOW_S]
            if not before:
                self._told[part] = False  # a quiet while since the last time: a new failure is news again
            self._failures[part] = before + [now]
            self._errors[part] = error or self._errors[part]
            if self._gave_up[part]:
                return Decision(False)
            if len(self._failures[part]) > LIMIT:
                self._gave_up[part] = True
                return Decision(False, _gave_up(part))
            first = not self._told[part]
            self._told[part] = True
            return Decision(True, _restarting(part) if first else "")

    def gave_up(self, part: str) -> bool:
        return self._gave_up[part]

    def state(self, part: str) -> tuple[str, str]:
        """For the readiness check: ("fail" | "warn" | "ok", the last error)."""
        now = self.clock()
        with self._lock:
            if self._gave_up[part]:
                return "fail", self._errors[part]
            if any(now - t < WINDOW_S for t in self._failures[part]):
                return "warn", self._errors[part]
            return "ok", ""

    def reset(self, part: str) -> None:
        """The readiness check's Fix button: forgotten, and allowed to restart again."""
        with self._lock:
            self._failures[part], self._errors[part] = [], ""
            self._told[part] = self._gave_up[part] = False
