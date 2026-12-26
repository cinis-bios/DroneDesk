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
import time

from ..media import library
from . import winapi
from .base import Access, Param, Registry, Result, Tool

log = logging.getLogger("dronedesk.media")

# The DroneDesk player (dronedesk/ui/player.py), set by the application: an object with .hub (PlayerHub) and .window
# (MediaPlayer). None in tests and when the player is switched off.
PLAYER = None
HISTORY = None  # media.history.PlayHistory: what played lately ("что это была за песня?")
LAST_APP = {"id": ""}  # the session the user last controlled by voice


def _selected_source() -> str:
    source = PLAYER.window.cfg.source if PLAYER is not None else "auto"
    return "" if source == "auto" else source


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
    if _selected_source() == "local":
        return None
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
        return Result.done("Продолжаю.") if ok else Result.fail("В плеере нет музыки. Добавь папку с музыкой в настройках.")

    async def go():
        session = await _session()
        return None if session is None else await session.try_play_async()

    ok = _run(go())
    if ok is None:
        if PLAYER is not None and _selected_source() in ("", "local") and PLAYER.hub.call(PLAYER.window.play_library):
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
        if _selected_source():
            return Result.fail("Выбранный источник сейчас недоступен.")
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
        if _selected_source():
            return Result.fail("Выбранный источник сейчас недоступен.")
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


def play_mood(mood: str = "calm") -> Result:
    """"Включи что-нибудь спокойное / энергичное": the user's own songs, measured (media/moods.py), a third of them."""
    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    moods = getattr(w, "moods", None)
    if moods is None:
        return Result.fail("Подбор музыки по настроению сейчас выключен.")
    count = p.hub.call(lambda: w.play_mood(mood))
    if count:
        return Result.done("Включаю спокойное из твоей музыки." if mood == "calm" else "Включаю энергичное из твоей музыки.",
                           data={"count": count})
    if moods.busy():
        return Result.fail(f"Ещё слушаю твою музыку: разобрала {moods.done} из {moods.total}. Попробуй чуть позже.")
    return Result.fail("Мало своей музыки, чтобы выбрать по настроению: нужно хотя бы шесть песен в папках с музыкой.")


def recent(count: int = 1) -> Result:
    """"Что это была за песня?" (count 1): the one before what plays now, or the last one; "последние песни": a few."""
    played = HISTORY.recent() if HISTORY is not None else []
    if not played:
        return Result.fail("Я пока не помню, что играло.")
    if count <= 1:
        now_title = ""
        if PLAYER is not None:
            try:
                info = PLAYER.hub.call(PLAYER.window.now_playing)
                now_title = info[0] if info else ""
            except Exception:  # noqa: BLE001
                now_title = ""
        before = [p for p in played if p.title != now_title] or played
        last = before[0]
        clock = time.strftime("%H:%M", time.localtime(last.at))
        return Result.done(f"До этого играла {last.label()} (в {clock}).", data={"title": last.title, "artist": last.artist})
    shown = played[:min(count, 5)]
    return Result.done("Недавно играли: " + "; ".join(p.label() for p in shown) + ".",
                       data={"titles": [p.title for p in shown]})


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
        names = p.hub.call(lambda: [a.label for a in library.own(w.albums)[:4]])
        if not names:
            return Result.fail(f"Не нашла «{query}». Добавь папку с музыкой в настройках.")
        return Result.fail(f"Не нашла «{query}». Есть: " + "; ".join(names) + ".")
    if album is None:
        if not p.hub.call(w.play_library):
            return Result.fail("Музыки нет. Добавь папку с музыкой в настройках.")
        p.hub.call(w.show_player)
        return Result.done("Включаю твою музыку.")

    def go():
        w.play_album(album)
        w.show_player()

    p.hub.call(go)
    if album.tracks and album.tracks[0].builtin:  # an album of the soundtrack that comes with the program
        return Result.done("Включаю лучшие песни.", album.label, data={"album": album.name})
    return Result.done(f"Включаю {album.label}.")


def play_soundtrack() -> Result:
    """"Поставь плейлист": the whole soundtrack that comes with the program, album after album in its own order."""
    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    album = p.hub.call(lambda: getattr(w, "ost", None))
    if album is None or not album.tracks:
        return Result.fail("Саундтрека в программе нет: его файлы не установлены.")

    def go():
        w.play_album(album)
        w.show_player()

    p.hub.call(go)
    return Result.done("Как скажешь.", album.name, data={"tracks": len(album.tracks)})


def list_albums() -> Result:
    """"Какие у меня альбомы?": how many, and the first few by name (a voice answer is short)."""
    p, err = _player()
    if err:
        return err
    w = p.window
    ready = getattr(w, "library_ready", None)
    if ready is not None and not ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")
    names = p.hub.call(lambda: [a.label for a in library.own(w.albums)])
    if not names:
        return Result.fail("Музыки нет. Добавь папку с музыкой в настройках.")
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
              "mini": "Готово.", "show": "Вот плеер."}


def list_playlists() -> Result:
    from ..media.playlists import PlaylistError, error_message

    p, err = _player()
    if err:
        return err

    def go():
        store = p.window.playlists
        if store.load_error:
            return Result.fail(error_message(PlaylistError("unreadable")))
        names = [item.name for item in store.items]
        if not names:
            return Result.fail("Сохранённых плейлистов пока нет. Создай плейлист в меню плеера.")
        return Result.done(f"Плейлисты ({len(names)}): " + "; ".join(names[:5]) + ".",
                           detail="\n".join(names), data={"playlists": names})

    return p.hub.call(go)


def play_playlist(name: str) -> Result:
    from ..media.playlists import PlaylistError, error_message

    p, err = _player()
    if err:
        return err
    if not p.window.library_ready.wait(20):
        return Result.fail("Ещё читаю папки с музыкой. Скажи ещё раз через минуту.")

    def lookup():
        w = p.window
        if w.playlists.load_error:
            return Result.fail(error_message(PlaylistError("unreadable")))
        item = w.playlists.find(name)
        if item is None:
            return Result.fail(f"Не нашла плейлист «{name}».")
        return item, list(w.albums)

    found = p.hub.call(lookup)
    if isinstance(found, Result):
        return found
    item, albums = found
    album, missing = item.resolve(albums)  # file checks belong to the command worker, not Qt
    if not album.tracks:
        return Result.fail("В плейлисте нет доступных файлов.")
    p.hub.call(lambda: (p.window.play_album(album), p.window.show_player()))
    line = f"Включаю плейлист «{item.name}»."
    if missing:
        line += f" Пропущено недоступных файлов: {missing}."
    return Result.done(line, data={"playlist_id": item.id, "tracks": len(album.tracks), "missing": missing})


def save_playlist(name: str) -> Result:
    from ..media.playlists import PlaylistError, error_message

    p, err = _player()
    if err:
        return err

    def go():
        w = p.window
        if w.album is None or not w._showing_local():
            return Result.fail("Сначала выбери локальную музыку в плеере.")
        return w.playlists, [w.album.tracks[i].path for i in w.queue.order]

    snapshot = p.hub.call(go)
    if isinstance(snapshot, Result):
        return snapshot
    store, paths = snapshot
    try:
        item = store.create(name, paths)  # never overwrites; the write runs on the command worker
    except PlaylistError as error:
        return Result.fail(error_message(error))
    return Result.done(f"Сохранила плейлист «{item.name}».", data={"playlist_id": item.id})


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
    if _local() is not None:
        p.hub.call(lambda: p.window.set_shuffle(on))
    else:
        async def go():
            session = await _session()
            if session is None or not session.get_playback_info().controls.is_shuffle_enabled:
                return False
            return await session.try_change_shuffle_active_async(on)

        if not _run(go()):
            return Result.fail("Этот плеер не даёт менять перемешивание.")
    return Result.done("Перемешала." if on else "Играю по порядку.")


def player_repeat(mode: str = "all") -> Result:
    p, err = _player()
    if err:
        return err
    if _local() is None:
        return Result.fail("Повтор доступен для локальной музыки в плеере.")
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
    registry.register(Tool("media.recent", "Сказать, что играло до этого", lambda count=1: recent(count),
                           {"count": Param(int, required=False, minimum=1, maximum=20)}, access=Access.READ))
    registry.register(Tool("player.mood", "Включить спокойную или энергичную музыку из своих папок", play_mood,
                           {"mood": Param(str, choices=("calm", "energetic"))}, access=Access.LOCAL))
    registry.register(Tool("player.album", "Включить свою музыку с компьютера: альбом, волюм или папку по названию",
                           play_album, {"query": Param(str, required=False, max_length=120,
                                                       description="«volume 1», название альбома; пусто = всё")}))
    registry.register(Tool("player.soundtrack", "Включить плейлист без названия",
                           lambda: play_soundtrack(), returns="tracks"))
    registry.register(Tool("player.albums", "Сказать, какие альбомы есть в папках с музыкой", list_albums, returns="albums"))
    registry.register(Tool("player.playlists", "Назвать сохранённые локальные плейлисты", list_playlists, returns="playlists"))
    registry.register(Tool("player.playlist", "Включить сохранённый локальный плейлист по названию", play_playlist,
                           {"name": Param(str, max_length=80)}, returns="playlist_id, tracks, missing"))
    registry.register(Tool("player.playlist_save", "Сохранить текущую локальную очередь как новый плейлист без перезаписи",
                           save_playlist, {"name": Param(str, max_length=80)}, returns="playlist_id"))
    registry.register(Tool("player.track", "Включить свою песню с компьютера по названию", play_track,
                           {"query": Param(str, max_length=120, description="название песни")}))
    registry.register(Tool("player.view", "Показать, скрыть, свернуть плеер; показать плейлист", player_view,
                           {"mode": Param(str, choices=("show", "hidden", "collapsed", "mini", "expanded"))}))
    registry.register(Tool("player.source", "Что показывает и включает плеер: свои файлы, Яндекс Музыка, Spotify, браузер",
                           player_source, {"source": Param(str, choices=("local", "yandex", "spotify", "browser", "auto"))}))
    registry.register(Tool("player.shuffle", "Перемешать песни или играть по порядку", player_shuffle, {"on": Param(bool)}))
    registry.register(Tool("player.repeat", "Повтор: одной песни, всего альбома или выключить", player_repeat,
                           {"mode": Param(str, choices=("one", "all", "off"))}))
