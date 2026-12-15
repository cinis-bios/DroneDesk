"""The tools behind "поставь таймер", "напомни через час…", "отмени таймер", "сколько осталось"."""

from __future__ import annotations

import datetime as dt

from ..timers import KINDS, MAX_SECONDS, MAX_TIMERS, TimerBook, spell_seconds
from .base import Param, Registry, Result, Tool


def register(registry: Registry, book: TimerBook) -> None:
    def set_timer(seconds: int, label: str = "", kind: str = "timer") -> Result:
        try:
            timer = book.add(seconds, label, kind)
        except ValueError as error:
            if str(error) == "full":
                return Result.fail(f"Уже стоит {MAX_TIMERS} таймеров, больше не поставлю.")
            return Result.fail("Такой срок я не поставлю: от секунды до двух суток.")
        if kind == "alarm":
            when = dt.datetime.fromtimestamp(timer.due)
            tomorrow = " завтра" if when.date() != dt.datetime.fromtimestamp(book.clock()).date() else ""
            return Result.done(f"Будильник{tomorrow} на {when.hour}:{when.minute:02d}.")
        if kind == "reminder" and timer.label:
            return Result.done(f"Хорошо, напомню через {spell_seconds(seconds)}: {timer.label}.")
        return Result.done(f"Таймер на {spell_seconds(seconds)} запущен.")

    def status() -> Result:
        return Result.done(book.describe())

    def cancel(label: str = "", everything: bool = False) -> Result:
        gone = book.cancel(label, everything)
        if not gone:
            return Result.fail("Таймеров нет." if not book.items else f"Не нашла такого: «{label}».")
        if len(gone) > 1:
            return Result.done(f"Отменила: {len(gone)}.")
        return Result.done({"alarm": "Будильник отменён.", "reminder": "Напоминание отменено."}.get(gone[0].kind, "Таймер отменён."))

    registry.register(Tool("timer.set", "Поставить таймер, напоминание или будильник", set_timer,
                           {"seconds": Param(int, minimum=1, maximum=MAX_SECONDS), "label": Param(str, required=False),
                            "kind": Param(str, required=False, choices=KINDS)}))
    registry.register(Tool("timer.status", "Сказать, сколько осталось до таймера", status))
    registry.register(Tool("timer.cancel", "Отменить таймер, напоминание или будильник", cancel,
                           {"label": Param(str, required=False), "everything": Param(bool, required=False)}))
