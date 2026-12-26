"""What she can do with what is on the screen (docs/V3_PLAN.md, Part C): say what is there, point at a named button or
field, click it, type into it. Read through UI Automation (dronedesk/eyes.py), acted on by her hands (dronedesk/hands.py):
each target shown first, at the user's chosen speed, the user always first, anything risky counted down.
"""

from __future__ import annotations

import threading
from typing import Callable

from ..eyes import Eyes, describe, find, role_word, split_role
from ..hands import Hands, Interrupted, risky_name
from ..i18n import T
from ..screen_words import tell
from .base import Access, Param, Registry, Result, Tool


def _stopped(stop: Interrupted) -> Result:
    if stop.reason in ("window", "refind"):
        return Result.fail(T("Окно поменялось, пока я ждала. Скажи ещё раз, и я начну сначала.",
                             "The window changed while I waited. Say it again and I'll start over."))
    return Result.done(T("Остановилась.", "Stopped."))


def register(registry: Registry, eyes: Eyes, hands: Hands, countdown_s: Callable[[], int] = lambda: 3) -> None:
    def target(name: str, role_hint: str = ""):
        words, role = split_role(name)
        snapshot = eyes.look()
        found = find(snapshot, words, role or role_hint)
        return snapshot, words, found

    def not_seen(words: str) -> Result:
        return Result.fail(T(f"Не вижу «{words}» на экране.", f"I can't see “{words}” on the screen."))

    def read() -> Result:
        """Her answer is one plain sentence ("Oh, I'm seeing ChatGPT in Chrome..."); the window's buttons and fields go to
        the detail, which only the model reads (agent observations), never her voice or bubble."""
        snapshot = eyes.look()
        return Result.done(tell(snapshot), detail=describe(snapshot),
                           data={"title": snapshot.title, "app": snapshot.app, "site": snapshot.site,
                                 "count": len(snapshot.elements)})

    def point(name: str) -> Result:
        _snapshot, words, found = target(name)
        if found is None:
            return not_seen(words)
        hands.show(found.rect, found.name, 3.0)
        return Result.done(T(f"Вот {role_word(found.role)} «{found.name}».", f"Here: the {role_word(found.role)} “{found.name}”."),
                           data={"name": found.name, "rect": list(found.rect)})

    def click(name: str, cancel: threading.Event | None = None) -> Result:
        cancel = cancel or threading.Event()
        for attempt in range(2):  # the second look: the window changed and the user said "продолжай"
            snapshot, words, found = target(name)
            if found is None:
                return not_seen(words)
            seconds = max(0, int(countdown_s()))
            if risky_name(found.name) and seconds:  # C5: "Отправить", "Удалить", "Оплатить"... counted down first
                hands.show(found.rect, found.name, seconds + 1.0)
                hands.note(T(f"Нажму «{found.name}» через {seconds} с. Esc — отмена.",
                             f"Pressing “{found.name}” in {seconds} s. Esc to cancel."))
                if not hands.count_down(T(f"Нажимаю «{found.name}»", f"Pressing “{found.name}”"), seconds, cancel):
                    return Result.done(T("Отменила, не нажимаю.", "Cancelled, not pressing it."))
            try:
                hands.click(found.rect, found.name, cancel, snapshot.hwnd)
            except Interrupted as stop:
                if stop.reason == "refind" and attempt == 0:
                    continue
                return _stopped(stop)
            return Result.done(T(f"Нажала «{found.name}».", f"Clicked “{found.name}”."), data={"name": found.name})
        return _stopped(Interrupted("window"))

    def type_into(text: str, name: str = "", cancel: threading.Event | None = None) -> Result:
        cancel = cancel or threading.Event()
        snapshot = eyes.look()
        found = find(snapshot, split_role(name)[0], "field") if name else None
        if name and found is None:
            return not_seen(split_role(name)[0])
        try:
            if found is not None:
                hands.click(found.rect, found.name, cancel, snapshot.hwnd)
            elif snapshot.hwnd and hasattr(hands.system, "bring_forward"):
                hands.system.bring_forward(snapshot.hwnd)  # typed to from her chat: the keys go to the user's window
            hands.type(text, cancel, snapshot.hwnd)
        except Interrupted as stop:
            return _stopped(stop)
        where = T(f" в «{found.name}»", f" into “{found.name}”") if found is not None else ""
        return Result.done(T(f"Напечатала{where}.", f"Typed it{where}."))

    cat = "screen"
    registry.register(Tool("screen.read", "Сказать, что на экране: окно, кнопки, поля", read, access=Access.READ, category=cat,
                           returns="title, count"))
    registry.register(Tool("screen.point", "Показать на экране кнопку или поле по названию", point,
                           {"name": Param(str, max_length=120, description="название кнопки или поля")},
                           access=Access.READ, category=cat, returns="name, rect"))
    registry.register(Tool("screen.click", "Нажать кнопку или пункт на экране по названию", click,
                           {"name": Param(str, max_length=120, description="название кнопки")},
                           access=Access.LOCAL, category=cat, returns="name"))
    registry.register(Tool("screen.type", "Напечатать текст в поле на экране", type_into,
                           {"text": Param(str, max_length=2000), "name": Param(str, required=False, max_length=120,
                                                                                description="название поля")},
                           access=Access.LOCAL, category=cat))
