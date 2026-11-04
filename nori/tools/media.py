"""Media control through the Windows media session (GSMTC).

The same API the volume flyout uses: it talks to whatever player owns the
session - a browser tab playing YouTube, Spotify, the Films app - and, unlike
pressing a media key, it can *seek* and report what is playing, and it can
tell us honestly that nothing is playing at all.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from . import winapi
from .base import Param, Registry, Result, Tool

log = logging.getLogger("nori.media")


def _run(coro):
    """winrt calls are async; run each on a private loop in a short-lived thread so a
    caller already inside an event loop (Qt, asyncio) is never blocked or re-entered."""
    box: dict = {}

    def target():
        try:
            box["value"] = asyncio.run(coro)
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout=8)
    if "error" in box:
        raise box["error"]
    return box.get("value")


async def _session():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    manager = await Manager.request_async()
    return manager.get_current_session()


def _fmt(seconds: float) -> str:
    seconds = int(max(0, seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def pause() -> Result:
    async def go():
        session = await _session()
        return None if session is None else await session.try_pause_async()

    ok = _run(go())
    if ok is None:
        return Result.fail("Сейчас ничего не играет.")
    return Result.done("Пауза.") if ok else Result.fail("Плеер не поставил на паузу.")


def play() -> Result:
    async def go():
        session = await _session()
        return None if session is None else await session.try_play_async()

    ok = _run(go())
    if ok is None:
        return Result.fail("Сейчас ничего не играет. Скажи, что включить, например: включи imagine dragons.",
                           "нет активного плеера")
    return Result.done("Продолжаю.") if ok else Result.fail("Плеер не продолжил воспроизведение.")


def next_track() -> Result:
    async def go():
        session = await _session()
        return None if session is None else await session.try_skip_next_async()

    ok = _run(go())
    if ok is None:
        winapi.press(["media_next"])
        return Result.done("Следующий.", "no media session; sent the media key")
    return Result.done("Следующий.") if ok else Result.fail("Плеер не переключил трек.")


def previous_track() -> Result:
    async def go():
        session = await _session()
        return None if session is None else await session.try_skip_previous_async()

    ok = _run(go())
    if ok is None:
        winapi.press(["media_prev"])
        return Result.done("Предыдущий.", "no media session; sent the media key")
    return Result.done("Предыдущий.") if ok else Result.fail("Плеер не переключил трек.")


async def _seek_to(target_seconds: float | None, delta: float | None):
    session = await _session()
    if session is None:
        return "none", 0.0, 0.0
    timeline = session.get_timeline_properties()
    position = timeline.position.total_seconds()
    end = timeline.end_time.total_seconds()
    target = target_seconds if target_seconds is not None else position + (delta or 0)
    if end > 0:
        target = min(max(0.0, target), end - 1)
    target = max(0.0, target)
    ticks = int(target * 10_000_000)
    ok = await session.try_change_playback_position_async(ticks)
    return ("ok" if ok else "refused"), target, end


def seek(seconds: int) -> Result:
    status, target, end = _run(_seek_to(float(seconds), None))
    if status == "none":
        return Result.fail("Сейчас ничего не играет.")
    if status == "refused":
        return Result.fail("Этот плеер не даёт перематывать.")
    if end and seconds >= end:
        return Result.done(f"Видео короче — ставлю на {_fmt(target)}.")
    return Result.done(f"Ставлю на {_fmt(target)}.")


def seek_relative(seconds: int) -> Result:
    status, target, _end = _run(_seek_to(None, float(seconds)))
    if status == "none":
        return Result.fail("Сейчас ничего не играет.")
    if status == "refused":
        return Result.fail("Этот плеер не даёт перематывать.")
    return Result.done("Перематываю вперёд." if seconds > 0 else "Перематываю назад.", _fmt(target))


def now_playing() -> Result:
    async def go():
        session = await _session()
        if session is None:
            return None
        props = await session.try_get_media_properties_async()
        return props.title, props.artist

    info = _run(go())
    if not info or not info[0]:
        return Result.fail("Сейчас ничего не играет.")
    title, artist = info
    return Result.done(f"Играет «{title}»" + (f", {artist}." if artist else "."))


def register(registry: Registry) -> None:
    registry.register(Tool("media.pause", "Поставить воспроизведение на паузу", lambda: pause()))
    registry.register(Tool("media.play", "Продолжить воспроизведение", lambda: play()))
    registry.register(Tool("media.next", "Следующий трек или видео", lambda: next_track()))
    registry.register(Tool("media.previous", "Предыдущий трек или видео", lambda: previous_track()))
    registry.register(Tool(
        "media.seek", "Перемотать на точное время от начала", seek,
        {"seconds": Param(int, minimum=0, maximum=24 * 3600, description="позиция в секундах")},
    ))
    registry.register(Tool(
        "media.seek_relative", "Перемотать вперёд (+) или назад (-) на N секунд", seek_relative,
        {"seconds": Param(int, minimum=-24 * 3600, maximum=24 * 3600)},
    ))
    registry.register(Tool("media.now_playing", "Сказать, что сейчас играет", lambda: now_playing()))
