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
        registry.knowledge = knowledge  # type: ignore[attr-defined] - the dated notes of "remembers your day" live there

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
    from . import code as code_tools

    code_tools.register(registry, _sandbox_maker(settings), check_path=bundle.files.check, available=_sandbox_available)
    personal.register_google(registry)
    personal.register_clipboard(registry)
    personal.register_windows(registry)
    personal.register_stopwatch(registry)
    office_tools.register(registry, office)
    desktop.register(registry)
    from ..eyes import Eyes
    from ..hands import Hands
    from . import screen

    # Her eyes and hands on the screen (docs/V3_PLAN.md Part C): the application gives the hands its pointer and status
    # line; the speed is the Agent page's.
    registry.eyes = Eyes()  # type: ignore[attr-defined]
    registry.hands = Hands(lambda: getattr(getattr(settings, "agent", None), "speed", "normal"))  # type: ignore[attr-defined]
    screen.register(registry, registry.eyes, registry.hands)
    from ..config import data_dir
    from ..focus import Focus
    from . import focus_tools

    registry.focus = Focus(data_dir() / "focus.json")  # type: ignore[attr-defined] - "фокус на 50 минут" (IDEAS_PLAN item 5)
    focus_tools.register(registry, registry.focus)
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


def _sandbox_available() -> str:
    import os

    from ..i18n import T

    return "" if os.name == "nt" else T("Песочница работает только в Windows.", "The sandbox needs Windows.")


def _sandbox_maker(settings):
    """() -> the one Sandbox, made on first use: its one-time setup (opening two folders to the container) happens only
    when the agent first runs code, never at start."""
    made: list = []

    def make():
        if not made:
            from ..config import data_dir
            from ..sandbox import Sandbox

            agent = getattr(settings, "agent", None)
            made.append(Sandbox(data_dir() / "sandbox", memory_mb=getattr(agent, "sandbox_memory_mb", 512),
                                cpu_seconds=getattr(agent, "sandbox_cpu_s", 30), wall_seconds=getattr(agent, "sandbox_wall_s", 60)))
        return made[0]

    return make


__all__ = ["Param", "Registry", "Result", "Risk", "Tool", "build_registry"]
