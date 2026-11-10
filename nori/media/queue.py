"""The play order: shuffle and repeat, kept apart from the player so it is tested without audio."""

from __future__ import annotations

import random

REPEAT_MODES = ("off", "all", "one")


class PlayQueue:
    def __init__(self, count: int = 0, shuffle: bool = False, repeat: str = "off", rng: random.Random | None = None) -> None:
        self.rng = rng or random.Random()
        self.count = count
        self.repeat = repeat if repeat in REPEAT_MODES else "off"
        self.shuffle = False
        self.order: list[int] = list(range(count))
        self.pos = 0
        if shuffle:
            self.set_shuffle(True)

    @property
    def current(self) -> int | None:
        return self.order[self.pos] if self.order else None

    def load(self, count: int, start: int = 0) -> None:
        self.count = count
        self.order = list(range(count))
        self.pos = 0
        if self.shuffle:
            self._reshuffle(start)
        else:
            self.pos = max(0, min(start, count - 1)) if count else 0

    def jump(self, index: int) -> None:
        if 0 <= index < self.count:
            self.pos = self.order.index(index)

    def set_shuffle(self, on: bool) -> None:
        current = self.current
        self.shuffle = on
        if on:
            self._reshuffle(current or 0)
        else:
            self.order = list(range(self.count))
            self.pos = current or 0

    def _reshuffle(self, keep_first: int) -> None:
        rest = [i for i in range(self.count) if i != keep_first]
        self.rng.shuffle(rest)
        self.order = ([keep_first] if self.count else []) + rest
        self.pos = 0

    def cycle_repeat(self) -> str:
        self.repeat = REPEAT_MODES[(REPEAT_MODES.index(self.repeat) + 1) % len(REPEAT_MODES)]
        return self.repeat

    def next(self, auto: bool = False) -> int | None:
        """The next track; `auto` = the previous one ended by itself (repeat one replays it). None = the end."""
        if not self.order:
            return None
        if auto and self.repeat == "one":
            return self.current
        if self.pos + 1 < len(self.order):
            self.pos += 1
            return self.current
        if self.repeat in ("all", "one") or not auto:
            if self.shuffle:
                self._reshuffle(self.rng.randrange(self.count))
            else:
                self.pos = 0
            return self.current
        return None

    def previous(self) -> int | None:
        if not self.order:
            return None
        if self.pos > 0:
            self.pos -= 1
        elif self.repeat != "off":
            self.pos = len(self.order) - 1
        return self.current
