"""Registered actions. build_registry() is the only place they are assembled."""

from __future__ import annotations

from pathlib import Path

from ..memory import AliasStore
from .base import Param, Registry, Result, Risk, Tool


def build_registry(aliases: AliasStore, screenshot_dir: Path, memory_enabled: bool = True, timers=None, knowledge=None,
                   schedule=None, office=None, remind_minutes: int = 10) -> Registry:
    from . import desktop, media, personal, system, telegram, yandex_music
    from . import office as office_tools
    from . import timers as timer_tools

    registry = Registry()
    media.register(registry)
    system.register(registry, screenshot_dir)
    if timers is not None:  # the application's TimerBook (timers.py); without one the timer phrases answer that they cannot
        timer_tools.register(registry, timers)
    if knowledge is not None:
        personal.register_knowledge(registry, knowledge)
    if schedule is not None:
        personal.register_schedule(registry, schedule, remind_minutes)
    personal.register_google(registry)
    personal.register_clipboard(registry)
    personal.register_windows(registry)
    personal.register_stopwatch(registry)
    office_tools.register(registry, office)
    desktop.register(registry)
    telegram.register(registry)
    yandex_music.register(registry)

    def save_alias(alias: str, kind: str, value: str, label: str) -> Result:
        if not memory_enabled:
            return Result.fail("Память отключена в настройках.")
        aliases.add(alias, kind, value, label)
        return Result.done(f"Запомнила: «{alias}» — это {label}.")

    def forget_alias(alias: str) -> Result:
        removed = aliases.remove(alias)
        if removed is None:
            return Result.fail(f"Я не знаю названия «{alias}».")
        return Result.done(f"Забыла «{removed.name}».")

    registry.register(Tool(
        "memory.save_alias", "Запомнить своё название для сайта, программы или папки", save_alias,
        {"alias": Param(str), "kind": Param(str, choices=("url", "app", "folder", "uri")),
         "value": Param(str), "label": Param(str)},
    ))
    registry.register(Tool("memory.forget_alias", "Забыть своё название", forget_alias, {"alias": Param(str)}))
    return registry


__all__ = ["Param", "Registry", "Result", "Risk", "Tool", "build_registry"]
