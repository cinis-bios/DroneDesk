"""Windows media sessions (GSMTC): what Yandex Music, Spotify or a browser tab is playing, and its buttons.

Only the documented Windows API the volume flyout uses: no OCR, no screen capture, no audio loopback.
The choice of which session to show or control is a pure function (`choose`) so it is tested without Windows."""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass

log = logging.getLogger("nori.media.sessions")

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
    playing = [s for s in sessions if s.status == PLAYING]
    if playing:
        return next((s for s in playing if last and s.app_id == last), playing[0])
    if last:
        found = next((s for s in sessions if s.app_id == last), None)
        if found:
            return found
    return next((s for s in sessions if s.app_id == current), sessions[0])


def _run(coro, timeout: float = 6.0):
    """winrt calls on a private loop in a short-lived thread (callers may sit inside Qt's or another event loop)."""
    box: dict = {}

    def target():
        try:
            box["value"] = asyncio.run(coro)
        except BaseException as error:  # noqa: BLE001
            box["error"] = error

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout=timeout)
    if "error" in box:
        raise box["error"]
    return box.get("value")


async def _manager():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager

    return await Manager.request_async()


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
        try:
            info.status = _STATUS.get(int(s.get_playback_info().playback_status), OTHER)
            tl = s.get_timeline_properties()
            info.position, info.duration = tl.position.total_seconds(), tl.end_time.total_seconds()
        except Exception:  # noqa: BLE001
            pass
        out.append(info)
    return out, (current.source_app_user_model_id if current else "")


def snapshot(with_thumbnails: bool = False) -> tuple[list[SessionInfo], str]:
    """(every session, the app id Windows calls current). Empty when the API is unavailable."""
    try:
        return _run(_snapshot(with_thumbnails)) or ([], "")
    except Exception as error:  # noqa: BLE001
        log.info("media sessions unavailable: %s", error)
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
            import comtypes

            try:
                comtypes.CoInitialize()
            except OSError:
                pass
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
