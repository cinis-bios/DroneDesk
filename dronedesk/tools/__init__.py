"""Registered actions. build_registry() is the only place they are assembled."""

from __future__ import annotations

from pathlib import Path

from ..memory import AliasStore
from .base import Param, Registry, Result, Risk, Tool


def build_registry(aliases: AliasStore, screenshot_dir: Path, memory_enabled: bool = True, timers=None, knowledge=None,
                   schedule=None, office=None, remind_minutes: int = 10, productivity=None, settings=None) -> Registry:
    """`productivity`: the productivity bundle (productivity/setup.py). None: an in-memory one with the user's real
    folders for file tools (tests that use file tools pass their own)."""
    from . import desktop, media, personal, system, telegram, yandex_music
    from . import office as office_tools
    from . import productivity_tools
    from . import timers as timer_tools

    registry = Registry()
    media.register(registry)
    system.register(registry, screenshot_dir)
    if timers is not None:  # the application's TimerBook (timers.py); without one the timer phrases answer that they cannot
        timer_tools.register(registry, timers)
    if knowledge is not None:
        personal.register_knowledge(registry, knowledge)

    if productivity is None:
        from ..config import Settings
        from ..productivity.credentials import MemoryVault
        from ..productivity.setup import build

        clock = timers.clock if timers is not None else (schedule.clock if schedule is not None else None)
        productivity = build(settings or Settings(), None, clock=clock or __import__("time").time, vault=MemoryVault())
    bundle = productivity
    google_day = None
    if bundle.google is not None:
        from . import google_tools

        google_tools.register(registry, bundle.google)

        def google_day(day):  # noqa: F811 - the Google events of a day, for the merged schedule answers
            if bundle.connectors.reason("google.calendar"):
                return []
            g = bundle.google
            import datetime as _dt

            begin = g.epoch(_dt.datetime.combine(day, _dt.time()))
            return [(e["start"], e["title"]) for e in g.calendar.events(begin, begin + 86400) if not e["all_day"]]

    if schedule is not None:
        personal.register_schedule(registry, schedule, remind_minutes, google_day=google_day)
    llm = getattr(settings, "ai", None)
    output = getattr(getattr(settings, "productivity", None), "output_dir", "")
    services = productivity_tools.Services(
        bundle.reminders, bundle.files, bundle.memory, bundle.connectors, bundle.context, knowledge, schedule,
        output_dir=(lambda: Path(output)) if output else productivity_tools.docs_folder,
        llm_url=llm.url if llm else "http://127.0.0.1:11434", llm_model=llm.model if llm else "granite4.1:3b",
        calendar_day=google_day, clock=bundle.reminders.clock)
    productivity_tools.register(registry, services)
    registry.services = services  # type: ignore[attr-defined] - the assistant finds the reminder book here
    registry.bundle = bundle  # type: ignore[attr-defined]
    registry.connected = bundle.connectors.reason
    for connector in bundle.connectors.items.values():
        if connector.name.startswith("google."):
            connector.operations = tuple(t.id for t in registry.all() if t.connector == connector.name)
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
