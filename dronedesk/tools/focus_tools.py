"""Focus mode's tools (dronedesk/focus.py): start, stop, how long is left."""

from __future__ import annotations

from ..focus import DEFAULT_MIN, MAX_MIN, Focus
from .base import Access, Param, Registry, Result, Tool


def minutes_word(n: int) -> str:
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} минута"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} минуты"
    return f"{n} минут"


def minutes_acc(n: int) -> str:
    """"на 21 минуту", "на 50 минут"."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} минуту"
    return minutes_word(n)


def register(registry: Registry, focus: Focus) -> None:
    def start(minutes: int = DEFAULT_MIN) -> Result:
        session = focus.start(minutes)
        tail = f" Перерыв через {minutes_acc(session.minutes // 2)}." if session.break_at else ""
        return Result.done(f"Фокус на {minutes_acc(session.minutes)}. Молчу и не отвлекаю.{tail}",
                           data={"minutes": session.minutes})

    def stop() -> Result:
        session = focus.stop()
        if session is None:
            return Result.fail("Фокус и так выключен.")
        done = max(0, round((min(focus.clock(), session.end) - session.start) / 60))
        return Result.done(f"Фокус выключен. Прошло {minutes_word(done)}.", data={"minutes": done})

    def status() -> Result:
        if not focus.active():
            return Result.done("Фокус сейчас выключен.")
        return Result.done(f"До конца фокуса {minutes_word(focus.left_min())}.", data={"left": focus.left_min()})

    cat = "focus"
    registry.register(Tool("focus.start", "Включить режим фокуса на сколько-то минут", start,
                           {"minutes": Param(int, required=False, minimum=5, maximum=MAX_MIN)},
                           access=Access.LOCAL, category=cat, returns="minutes"))
    registry.register(Tool("focus.stop", "Выключить режим фокуса", stop, access=Access.LOCAL, category=cat))
    registry.register(Tool("focus.status", "Сколько осталось до конца фокуса", status, access=Access.READ, category=cat))
