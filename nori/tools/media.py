"""Media control: the DroneDesk player's own files, or the Windows media session (GSMTC).

The Windows API is the one the volume flyout uses: it talks to whatever player owns the session - a browser tab
playing YouTube, Spotify, Yandex Music - and, unlike pressing a media key, it can *seek*, report what is playing,
and tell us honestly that nothing is playing at all.

Which one a command means: the player's local files when they play (or were the last thing used and nothing else
plays); otherwise the session that plays, the source the user chose, the last one used, Windows' current one.
Windows' "current" session alone was the old play/pause bug: a paused browser tab became current while Yandex Music
played, and "пауза" went to the tab.
"""

from __future__ import annotations

import asyncio
import logging
import threading

from . import winapi
from .base import Param, Registry, Result, Tool

log = logging.getLogger("nori.media")

# The DroneDesk player (nori/ui/player.py), set by the application: an object with .hub (PlayerHub) and .window
# (MediaPlayer). None in tests and when the player is switched off.
PLAYER = None
LAST_APP = {"id": ""}  # the session the user last controlled by voice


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


def _local():
    """The player, when a command means its local files; None otherwise."""
    if PLAYER is None:
        return None
    try:
        return PLAYER if PLAYER.hub.call(PLAYER.window.owns_control) else None
    except Exception as error:  # noqa: BLE001
        log.info("player did not answer: %s", error)
        return None


async def _session():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    from ..media.sessions import PAUSED, PLAYING, SessionInfo, choose

    manager = await Manager.request_async()
    found = list(manager.get_sessions())
    if not found:
        return None
    infos = []
    for s in found:
        try:
            status = int(s.get_playback_info().playback_status)
        except Exception:  # noqa: BLE001
            status = 0
        infos.append(SessionInfo(s.source_app_user_model_id or "", status={4: PLAYING, 5: PAUSED}.get(status, "other")))
    current = manager.get_current_session()
    explicit = ""
    if PLAYER is not None and PLAYER.window.cfg.source not in ("auto", "local"):
        explicit = PLAYER.window.cfg.source
    chosen = choose(infos, explicit, LAST_APP["id"], current.source_app_user_model_id if current else "")
    if chosen is None:
        return None
    LAST_APP["id"] = chosen.app_id
    return found[infos.index(chosen)]


def _fmt(seconds: float) -> str:
    seconds = int(max(0, seconds))
    m, s = divmod(seconds, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def pause() -> Result:
    local = _local()
    if local is not None:
        local.hub.call(local.window.pause)
        return Result.done("Пауза.")

    async def go():
        session = await _session()
        return None if session is None else await session.try_pause_async()

    ok = _run(go())
    if ok is None:
        return Result.fail("Сейчас ничего не играет.")
    return Result.done("Пауза.") if ok else Result.fail("Плеер не поставил на паузу.")


def play() -> Result:
    local = _local()
    if local is not None:
        ok = local.hub.call(local.window.play)
        return Result.done("Продолжаю.") if ok else Result.fail("В плеере нет музыки. Выбери папку в меню плеера.")

    async def go():
        session = await _session()
        return None if session is None else await session.try_play_async()

    ok = _run(go())
    if ok is None:
        if PLAYER is not None and PLAYER.hub.call(PLAYER.window.play_library):
            return Result.done("Включаю твою музыку.")
        return Result.fail("Сейчас ничего не играет. Скажи, что включить, например: включи imagine dragons.",
                           "нет активного плеера")
    return Result.done("Продолжаю.") if ok else Result.fail("Плеер не продолжил воспроизведение.")


def next_track() -> Result:
    local = _local()
    if local is not None:
        local.hub.call(local.window.next)
        return Result.done("Следующий.")

    async def go():
        session = await _session()
        return None if session is None else await session.try_skip_next_async()

    ok = _run(go())
    if ok is None:
        winapi.press(["media_next"])
        return Result.done("Следующий.", "no media session; sent the media key")
    return Result.done("Следующий.") if ok else Result.fail("Плеер не переключил трек.")


def previous_track() -> Result:
    local = _local()
    if local is not None:
        local.hub.call(local.window.previous)
        return Result.done("Предыдущий.")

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
    local = _local()
    if local is not None:
        target = local.hub.call(lambda: local.window.seek(seconds))
        return Result.done(f"Ставлю на {_fmt(target)}.")
    status, target, end = _run(_seek_to(float(seconds), None))
    if status == "none":
        return Result.fail("Сейчас ничего не играет.")
    if status == "refused":
        return Result.fail("Этот плеер не даёт перематывать.")
    if end and seconds >= end:
        return Result.done(f"Видео короче — ставлю на {_fmt(target)}.")
    return Result.done(f"Ставлю на {_fmt(target)}.")


def seek_relative(seconds: int) -> Result:
    local = _local()
    if local is not None:
        local.hub.call(lambda: local.window.seek(seconds, relative=True))
        return Result.done("Перематываю вперёд." if seconds > 0 else "Перематываю назад.")
    status, target, _end = _run(_seek_to(None, float(seconds)))
    if status == "none":
        return Result.fail("Сейчас ничего не играет.")
    if status == "refused":
        return Result.fail("Этот плеер не даёт перематывать.")
    return Result.done("Перематываю вперёд." if seconds > 0 else "Перематываю назад.", _fmt(target))


def now_playing() -> Result:
    if PLAYER is not None:
        try:
            info = PLAYER.hub.call(PLAYER.window.now_playing)
        except Exception:  # noqa: BLE001
            info = None
        if info:
            title, artist, where = info
            return Result.done(f"Играет «{title}»" + (f", {artist}." if artist else "."), where)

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


# ------------------------------------------------------------------ the DroneDesk player

def _player():
    if PLAYER is None:
        return None, Result.fail("Плеер выключен в настройках.")
    return PLAYER, None


def play_album(query: str = "") -> Result:
    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):  # a big folder is still being read
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    album = p.hub.call(lambda: w.find_album(query)) if query else None
    if query and album is None:
        names = p.hub.call(lambda: [a.label for a in w.albums[:4]])
        if not names:
            return Result.fail("В папках с музыкой ничего нет. Выбери папку в меню плеера.")
        return Result.fail(f"Не нашла «{query}». Есть: " + "; ".join(names) + ".")
    if album is None:
        if not p.hub.call(w.play_library):
            return Result.fail("В папках с музыкой ничего нет. Выбери папку в меню плеера.")
        p.hub.call(w.show_player)
        return Result.done("Включаю твою музыку.")

    def go():
        w.play_album(album)
        w.show_player()

    p.hub.call(go)
    return Result.done(f"Включаю {album.label}.")


def list_albums() -> Result:
    """"Какие у меня альбомы?": how many, and the first few by name (a voice answer is short)."""
    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    names = p.hub.call(lambda: [a.label for a in w.albums])
    if not names:
        return Result.fail("В папках с музыкой ничего нет. Выбери папку в меню плеера.")
    shown = "; ".join(names[:5])
    more = f" И ещё {len(names) - 5}." if len(names) > 5 else ""
    return Result.done(f"Альбомов: {len(names)}. {shown}.{more}", detail="\n".join(names), data={"albums": names})


def play_track(query: str) -> Result:
    """A song of the user's own by its title: the album it is in becomes the queue, starting at that song."""
    from ..media.library import find_track

    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    found = p.hub.call(lambda: find_track(w.albums, query))
    if found is None:
        return Result.fail(f"Не нашла песню «{query}» в твоих папках.")
    album, index = found

    def go():
        w.play_album(album, index)
        w.show_player()

    p.hub.call(go)
    return Result.done(f"Включаю «{album.tracks[index].title}».")


VIEW_LINES = {"hidden": "Скрыла плеер. Музыка играет дальше.", "collapsed": "Свернула плеер.", "expanded": "Вот плейлист.",
              "video": "Показываю видео.", "mini": "Готово.", "show": "Вот плеер."}


def player_view(mode: str) -> Result:
    p, err = _player()
    if err:
        return err
    w = p.window
    p.hub.call(w.show_player if mode == "show" else (lambda: w.set_mode(mode)))
    return Result.done(VIEW_LINES.get(mode, "Готово."))


def player_source(source: str) -> Result:
    p, err = _player()
    if err:
        return err
    w = p.window
    from ..media import sessions as ms

    p.hub.call(lambda: w.set_source(source))
    if source == "local":
        return play_album("")
    if source == "auto":
        return Result.done("Плеер показывает то, что играет.")
    found, _current = ms.snapshot()
    target = next((s for s in found if ms.matches(s, source) and s.status == ms.PLAYING), None) or \
        next((s for s in found if ms.matches(s, source)), None)
    if target is None:
        if source == "yandex":
            from . import yandex_music

            if yandex_music.installed():
                return Result.fail("Яндекс Музыка сейчас ничего не играет. Скажи, что включить: «включи Believer в Яндекс Музыке».")
        return Result.fail(f"{ms.NAMES.get(source, 'Браузер')} сейчас не открыт или ничего не играет.")
    p.hub.call(w.player.pause)  # one thing at a time: the local files pause
    ok = ms.control(target.app_id, "play")
    LAST_APP["id"] = target.app_id
    p.hub.call(w.show_player)
    return Result.done(f"Включаю {target.name}." if ok else f"Показываю {target.name}.")


def player_shuffle(on: bool = True) -> Result:
    p, err = _player()
    if err:
        return err
    p.hub.call(lambda: p.window.set_shuffle(on))
    return Result.done("Перемешала." if on else "Играю по порядку.")


def player_repeat(mode: str = "all") -> Result:
    p, err = _player()
    if err:
        return err
    p.hub.call(lambda: p.window.cycle_repeat(mode))
    return Result.done({"one": "Повторяю эту песню.", "all": "Повторяю весь альбом.", "off": "Повтор выключен."}[mode])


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
    registry.register(Tool("player.album", "Включить свою музыку с компьютера: альбом, волюм или папку по названию",
                           play_album, {"query": Param(str, required=False, max_length=120,
                                                       description="«volume 1», название альбома; пусто = всё")}))
    registry.register(Tool("player.albums", "Сказать, какие альбомы есть в папках с музыкой", list_albums, returns="albums"))
    registry.register(Tool("player.track", "Включить свою песню с компьютера по названию", play_track,
                           {"query": Param(str, max_length=120, description="название песни")}))
    registry.register(Tool("player.view", "Показать, скрыть, свернуть плеер; показать плейлист или видео", player_view,
                           {"mode": Param(str, choices=("show", "hidden", "collapsed", "mini", "expanded", "video"))}))
    registry.register(Tool("player.source", "Что показывает и включает плеер: свои файлы, Яндекс Музыка, Spotify, браузер",
                           player_source, {"source": Param(str, choices=("local", "yandex", "spotify", "browser", "auto"))}))
    registry.register(Tool("player.shuffle", "Перемешать песни или играть по порядку", player_shuffle, {"on": Param(bool)}))
    registry.register(Tool("player.repeat", "Повтор: одной песни, всего альбома или выключить", player_repeat,
                           {"mode": Param(str, choices=("one", "all", "off"))}))
