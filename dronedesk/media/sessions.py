"""Windows media sessions (GSMTC): what Yandex Music, Spotify or a browser tab is playing, and its buttons.

Only the documented Windows API the volume flyout uses: no OCR, no screen capture, no audio loopback.
The choice of which session to show or control is a pure function (`choose`) so it is tested without Windows."""

from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import threading
from dataclasses import dataclass

log = logging.getLogger("dronedesk.media.sessions")

PLAYING, PAUSED, STOPPED, OTHER = "playing", "paused", "stopped", "other"
# GlobalSystemMediaTransportControlsSessionPlaybackStatus: 0 closed, 1 opened, 2 changing, 3 stopped, 4 playing, 5 paused
_STATUS = {4: PLAYING, 5: PAUSED, 3: STOPPED}

SOURCES = {
    "yandex": ("yandex", "яндекс"),
    "spotify": ("spotify",),
    "chrome": ("chrome",),
    "edge": ("msedge", "edge"),
    "firefox": ("firefox",),
    "browser": ("chrome", "msedge", "firefox", "opera", "browser", "yandex.browser"),
}
NAMES = {"yandex": "Яндекс Музыка", "spotify": "Spotify", "chrome": "Chrome", "edge": "Edge", "firefox": "Firefox"}


@dataclass
class SessionInfo:
    app_id: str
    title: str = ""
    artist: str = ""
    album: str = ""
    status: str = OTHER
    position: float = 0.0
    duration: float = 0.0
    thumbnail: bytes = b""
    can_seek: bool = False
    can_shuffle: bool = False
    shuffle: bool = False
    read: float = -1.0  # the position as Windows last told it (the player counts on from it)

    @property
    def source(self) -> str:
        return source_of(self.app_id)

    @property
    def name(self) -> str:
        return NAMES.get(self.source, self.app_id.split("!")[-1].split("\\")[-1].removesuffix(".exe") or "Плеер")


def source_of(app_id: str) -> str:
    low = app_id.lower()
    if "yandex" in low and "music" in low or "ru.yandex.desktop.music" in low:
        return "yandex"
    for name in ("spotify", "chrome", "firefox"):
        if name in low:
            return name
    if "msedge" in low or "microsoftedge" in low:
        return "edge"
    return low


def matches(session: SessionInfo, wanted: str) -> bool:
    if not wanted:
        return False
    keys = SOURCES.get(wanted, (wanted,))
    low = session.app_id.lower()
    if wanted == "browser":
        return session.source in ("chrome", "edge", "firefox")
    return session.source == wanted or any(k in low for k in keys)


def choose(sessions: list[SessionInfo], explicit: str = "", last: str = "", current: str = "") -> SessionInfo | None:
    """Explicit choice of the user, then the session that is playing, then the last one used, then Windows' current."""
    if not sessions:
        return None
    if explicit:
        chosen = [s for s in sessions if matches(s, explicit)]
        if chosen:
            return next((s for s in chosen if s.status == PLAYING), chosen[0])
        return None  # never send a command to another app when the chosen source is absent
    playing = [s for s in sessions if s.status == PLAYING]
    if playing:
        return next((s for s in playing if last and s.app_id == last), playing[0])
    if last:
        found = next((s for s in sessions if s.app_id == last), None)
        if found:
            return found
    return next((s for s in sessions if s.app_id == current), sessions[0])


class _Worker:
    """Every winrt call runs on ONE thread that lives as long as the application, on its own event loop.

    It used to be a new thread with a new loop for each call, and the player asks every 1.5 s. The Windows objects made
    in such a thread outlived it and were freed later from whichever thread the garbage collector happened to run in
    (the interface thread, inside the avatar's tick): Windows answered RPC_E_DISCONNECTED (0x80010108 in crash.log), and
    on 13.11.2026 the process aborted there. Now they are made, used and dropped in the same living thread, and only
    plain data (SessionInfo, bool) leaves it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None

    def _ensure(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._thread is not None and self._thread.is_alive() and self._loop is not None:
                return self._loop
            ready = threading.Event()

            def target() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                ready.set()
                try:
                    loop.run_forever()
                finally:
                    _forget_manager()  # the last Windows object is dropped here, in its own thread
                    # No gc.collect() here: a full collection in this thread would also destroy whatever Qt objects
                    # are waiting in cycles, from the wrong thread (it aborted the test run exactly so).
                    loop.close()

            self._thread = threading.Thread(target=target, name="dronedesk-winrt", daemon=True)
            self._thread.start()
            ready.wait(5.0)
            return self._loop

    def run(self, coro, timeout: float):
        async def guarded():
            try:
                return await coro
            except Exception as error:  # noqa: BLE001
                # the caller gets the words, not the traceback: its frames hold Windows objects that must die here
                raise RuntimeError(f"{type(error).__name__}: {error}") from None

        try:
            future = asyncio.run_coroutine_threadsafe(guarded(), self._ensure())
        except RuntimeError:  # the loop was closed under us (shutdown)
            coro.close()
            return None
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError:
            future.cancel()
            return None

    def close(self) -> None:
        with self._lock:
            loop, thread = self._loop, self._thread
            self._loop = self._thread = None
        if loop is not None and thread is not None and thread.is_alive():
            loop.call_soon_threadsafe(loop.stop)
            thread.join(2.0)


_worker = _Worker()
_cached_manager = None


def _run(coro, timeout: float = 6.0):
    """A winrt coroutine on the media thread; its value, or None when Windows did not answer in time."""
    return _worker.run(coro, timeout)


def close() -> None:
    """Application shutdown: the media thread drops its Windows objects itself and ends."""
    _worker.close()


def _forget_manager() -> None:
    global _cached_manager
    _cached_manager = None


async def _manager():
    """The session manager, asked from Windows once: it is a live object, its list of sessions is always current."""
    global _cached_manager
    if _cached_manager is None:
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

        _cached_manager = await Manager.request_async()
    return _cached_manager


async def _read_thumbnail(props) -> bytes:
    ref = props.thumbnail
    if ref is None:
        return b""
    from winrt.windows.storage.streams import Buffer, InputStreamOptions

    stream = await ref.open_read_async()
    size = int(stream.size)
    if not size or size > 4_000_000:
        return b""
    buffer = Buffer(size)
    result = await stream.read_async(buffer, size, InputStreamOptions.READ_AHEAD)
    return bytes(memoryview(result))


def _since(told, now=None) -> float:
    """Seconds since the program last told its place in the song; 0 when that is not known."""
    import datetime as dt

    try:
        gone = ((now or dt.datetime.now(dt.timezone.utc)) - told).total_seconds()
    except TypeError:
        return 0.0
    return gone if 0.0 < gone < 6 * 3600 else 0.0


async def _snapshot(with_thumbnails: bool) -> tuple[list[SessionInfo], str]:
    manager = await _manager()
    current = manager.get_current_session()
    out: list[SessionInfo] = []
    for s in manager.get_sessions():
        info = SessionInfo(s.source_app_user_model_id or "")
        try:
            props = await s.try_get_media_properties_async()
            info.title, info.artist, info.album = props.title or "", props.artist or "", props.album_title or ""
            if with_thumbnails:
                try:
                    info.thumbnail = await _read_thumbnail(props)
                except Exception:  # noqa: BLE001 - a cover is a nicety
                    pass
        except Exception:  # noqa: BLE001
            pass
        playback = None
        try:
            playback = s.get_playback_info()
            info.status = _STATUS.get(int(playback.playback_status), OTHER)
            tl = s.get_timeline_properties()
            info.position, info.duration = tl.position.total_seconds(), tl.end_time.total_seconds()
            if info.status == PLAYING:  # many programs tell their place only when something changes: the rest is counted
                at = info.position + _since(tl.last_updated_time) * float(playback.playback_rate or 1.0)
                info.position = min(at, info.duration) if info.duration > 0 else at
        except Exception:  # noqa: BLE001
            pass
        try:
            info.can_seek = bool(playback.controls.is_playback_position_enabled)
            info.can_shuffle = bool(playback.controls.is_shuffle_enabled)
            info.shuffle = bool(playback.is_shuffle_active)
        except Exception:  # noqa: BLE001 - capability metadata is optional
            pass
        out.append(info)
    return out, (current.source_app_user_model_id if current else "")


def snapshot(with_thumbnails: bool = False) -> tuple[list[SessionInfo], str]:
    """(every session, the app id Windows calls current). Empty when the API is unavailable."""
    try:
        return _run(_snapshot(with_thumbnails)) or ([], "")
    except Exception as error:  # noqa: BLE001
        log.info("media sessions unavailable: %s", error)
        _forget_manager()  # the next call asks Windows for a fresh one
        return [], ""


ACTIONS = ("play", "pause", "toggle", "next", "previous")


def control(app_id: str, action: str, seek_to: float | None = None) -> bool | None:
    """Press a button of one session. None = that session is gone."""

    async def go():
        manager = await _manager()
        session = next((s for s in manager.get_sessions() if s.source_app_user_model_id == app_id), None)
        if session is None:
            return None
        if seek_to is not None:
            if not session.get_playback_info().controls.is_playback_position_enabled:
                return False
            return await session.try_change_playback_position_async(int(max(0.0, seek_to) * 10_000_000))
        return await {
            "play": session.try_play_async, "pause": session.try_pause_async,
            "toggle": session.try_toggle_play_pause_async, "next": session.try_skip_next_async,
            "previous": session.try_skip_previous_async,
        }[action]()

    try:
        return _run(go())
    except Exception as error:  # noqa: BLE001
        log.info("media control %s on %s failed: %s", action, app_id, error)
        return False


def set_shuffle(app_id: str, on: bool) -> bool | None:
    """Change only the selected session, and only if it advertises shuffle support."""
    async def go():
        manager = await _manager()
        session = next((s for s in manager.get_sessions() if s.source_app_user_model_id == app_id), None)
        if session is None:
            return None
        if not session.get_playback_info().controls.is_shuffle_enabled:
            return False
        return await session.try_change_shuffle_active_async(on)

    try:
        return _run(go())
    except Exception as error:  # noqa: BLE001
        log.info("external shuffle failed: %s", type(error).__name__)
        return False


def com_ready() -> None:
    """This thread may use Windows' COM objects. A thread is prepared once, in one of two ways, and asking for the other
    way is an error (RPC_E_CHANGED_MODE), though both do here: so whoever came first is right."""
    import sys

    try:
        import comtypes
    except OSError:  # the very first import prepares the thread itself, and this one was prepared otherwise
        sys.coinit_flags = 0
        import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        pass


def sounding() -> set[str]:
    """The music programs that are heard at this moment, "yandex" and "spotify", whether they tell Windows what they
    play or not."""
    out: set[str] = set()
    try:
        com_ready()
        from pycaw.pycaw import IAudioMeterInformation

        for app in ("yandex", "spotify"):
            for s in ExternalDucker()._sessions(app):
                if s._ctl.QueryInterface(IAudioMeterInformation).GetPeakValue() > 0.001:
                    out.add(app)
    except Exception as error:  # noqa: BLE001
        log.info("the programs' sound was not read: %s", type(error).__name__)
    return out


def app_volume(app_id: str, value: int | None = None) -> int | None:
    """The program's own slider in the Windows volume mixer, 0..100 (never the master volume); `value` moves it.
    None: it has no sound open now."""
    try:
        com_ready()
        found = ExternalDucker()._sessions(app_id)
        if value is not None:
            for s in found:
                s.SimpleAudioVolume.SetMasterVolume(min(1.0, max(0.0, value / 100)), None)
        return round(found[0].SimpleAudioVolume.GetMasterVolume() * 100) if found else None
    except Exception as error:  # noqa: BLE001
        log.info("external volume failed: %s", type(error).__name__)
        return None


class ExternalDucker:
    """Lowers ONE app's own Windows audio session (its slider in the volume mixer) while the drone speaks, and puts
    back exactly what was there. Never the master volume. Off unless the user turns it on in settings."""

    def __init__(self) -> None:
        self._saved: dict[int, float] = {}

    def _sessions(self, app_id: str):
        try:
            from pycaw.pycaw import AudioUtilities, ISimpleAudioVolume  # noqa: F401
        except Exception:  # noqa: BLE001
            return []
        source = source_of(app_id)
        exe_names = {"yandex": ("яндекс музыка.exe", "yandex music.exe"), "spotify": ("spotify.exe",),
                     "chrome": ("chrome.exe",), "edge": ("msedge.exe",), "firefox": ("firefox.exe",)}.get(source, ())
        out = []
        for s in AudioUtilities.GetAllSessions():
            try:
                name = (s.Process.name() if s.Process else "").lower()
            except Exception:  # noqa: BLE001
                continue
            if name in exe_names or (not exe_names and name and name.removesuffix(".exe") in app_id.lower()):
                out.append(s)
        return out

    def duck(self, app_id: str, factor: float) -> bool:
        if self._saved:
            return True
        try:
            com_ready()
            for s in self._sessions(app_id):
                vol = s.SimpleAudioVolume
                self._saved[s.ProcessId] = vol.GetMasterVolume()
                vol.SetMasterVolume(self._saved[s.ProcessId] * factor, None)
            return bool(self._saved)
        except Exception as error:  # noqa: BLE001
            log.info("external ducking failed: %s", error)
            return False

    def restore(self) -> None:
        if not self._saved:
            return
        try:
            from pycaw.pycaw import AudioUtilities

            for s in AudioUtilities.GetAllSessions():
                if s.ProcessId in self._saved:
                    s.SimpleAudioVolume.SetMasterVolume(self._saved[s.ProcessId], None)
        except Exception as error:  # noqa: BLE001
            log.info("restoring external volume failed: %s", error)
        self._saved.clear()
