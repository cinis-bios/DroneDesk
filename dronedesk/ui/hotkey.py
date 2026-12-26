"""A system-wide hotkey (RegisterHotKey) on its own message-loop thread."""

from __future__ import annotations

import ctypes
import logging
import threading
import weakref
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

from ..i18n import T

log = logging.getLogger("dronedesk.hotkey")

MODS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
KEYS = {"space": 0x20, "enter": 0x0D, "pause": 0x13, "scrolllock": 0x91, "insert": 0x2D, "home": 0x24}
WM_HOTKEY, WM_QUIT, WM_USER = 0x0312, 0x0012, 0x0400
WM_PAUSE = 0x8000 + 0x21  # WM_APP + n: let the keys through while a shortcut is being recorded (wParam 1), or take them back
TAKEN = 1409  # ERROR_HOTKEY_ALREADY_REGISTERED: another program (or another of hers) holds the keys
_PROBE_ID = 0xBFF0  # a moment's test registration (an application's ids are 0x0000-0xBFFF)

# The chat's keys when the ones it has are held by another program. Ctrl+Alt+Space was the default until 25.12.2026, but
# the Claude app holds it on the user's laptop (it opened instead of the chat); the old default moves on by itself.
CHAT_DEFAULTS = ("ctrl+alt+c", "ctrl+alt+space")
CHAT_SPARES = ("ctrl+alt+c", "ctrl+alt+t", "ctrl+shift+space", "ctrl+alt+enter")

_live: weakref.WeakSet = weakref.WeakSet()  # the hotkeys serving now, for pause_all
_live_lock = threading.Lock()  # their threads add and drop themselves while the interface may be pausing them
_paused = False


def hotkey_label(spec: str) -> str:
    """"ctrl+alt+n" -> "Ctrl+Alt+N", the way it is written on a keyboard."""
    names = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "space": T("Пробел", "Space")}
    return "+".join(names.get(p.strip().lower(), p.strip().upper()) for p in spec.split("+") if p.strip())


def norm(spec: str | None) -> str:
    return (spec or "").strip().lower()


def held_elsewhere(spec: str) -> bool:
    """True when the keys are held already (registering them fails with 1409): by another program, or by one of DroneDesk's
    own hotkeys unless those are paused (pause_all). A moment's registration, given back at once."""
    parsed = parse(spec)
    if parsed is None or not hasattr(ctypes, "WinDLL"):
        return False
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    if user32.RegisterHotKey(None, _PROBE_ID, parsed[0], parsed[1]):
        user32.UnregisterHotKey(None, _PROBE_ID)
        return False
    return ctypes.get_last_error() == TAKEN


def pause_all(on: bool) -> None:
    """While a shortcut is being recorded DroneDesk's own hotkeys let their keys through: a registered combination never
    reaches the window in front, so pressing her keys in the field called her instead (25.12.2026: "nothing happens")."""
    global _paused
    _paused = bool(on)
    with _live_lock:
        serving = list(_live)
    for hotkey in serving:
        hotkey.pause(on)


def parse(spec: str) -> tuple[int, int] | None:
    parts = [p.strip().lower() for p in spec.split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for part in parts[:-1]:
        if part not in MODS:
            return None
        mods |= MODS[part]
    key = parts[-1]
    if key in KEYS:
        vk = KEYS[key]
    elif len(key) == 1 and key.isascii() and key.isalnum():  # "ß".upper() is "SS": only the keys' own letters
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 12:
        vk = 0x6F + int(key[1:])
    else:
        return None
    return mods | MOD_NOREPEAT, vk


class Hotkey(QObject):
    pressed = Signal()
    failed = Signal(str)

    def __init__(self, spec: str) -> None:
        super().__init__()
        self.spec = spec
        self.taken = False  # it failed because the keys are held elsewhere (error 1409)
        self._thread_id = 0
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()

    def start(self) -> None:
        """Call after connecting `pressed`/`failed` - a failure emitted earlier would be lost."""
        self._thread = threading.Thread(target=self._run, name="dronedesk-hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(1.0)  # registered (or failed), and its queue exists: stop() and pause() reach it from now on

    def _fail(self, text: str, taken: bool = False) -> None:
        self.taken = taken
        log.warning("hotkey %s: %s", self.spec, text)
        self.failed.emit(text)

    def _run(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, WM_USER, WM_USER, 0)  # makes the thread's queue before anyone posts to it
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        with _live_lock:
            _live.add(self)
        try:
            self._serve(user32, msg)
        finally:
            with _live_lock:
                _live.discard(self)
            self._thread_id = 0  # a finished thread's id may be given to another thread: never post to it again
            self._ready.set()

    def _serve(self, user32, msg) -> None:
        parsed = parse(self.spec)
        label = hotkey_label(self.spec)
        if parsed is None:
            self._fail(T(f"Не поняла горячую клавишу «{self.spec}».", f"I don't understand the shortcut “{self.spec}”."))
            return
        registered = False
        if not _paused:  # while a shortcut is being recorded it waits for pause_all(False)
            registered = bool(user32.RegisterHotKey(None, 1, parsed[0], parsed[1]))
            if not registered:
                error = ctypes.get_last_error()
                if error == TAKEN:
                    self._fail(T(f"Сочетание {label} уже занято другой программой. Выберите другое в Настройках → "
                                 "«Голос и микрофон».",
                                 f"{label} is already used by another program. Choose other keys in Settings → Voice Setup."),
                               taken=True)
                else:
                    self._fail(T(f"Не удалось назначить горячую клавишу {label} (код {error}).",
                                 f"Couldn't set the shortcut {label} (error {error})."))
                return
            log.info("hotkey registered: %s", self.spec)
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.pressed.emit()
            elif msg.message == WM_PAUSE:
                if msg.wParam and registered:
                    user32.UnregisterHotKey(None, 1)
                    registered = False
                elif not msg.wParam and not registered:
                    registered = bool(user32.RegisterHotKey(None, 1, parsed[0], parsed[1]))
                    if not registered:
                        log.warning("hotkey %s: taken while it was paused (error %d)", self.spec, ctypes.get_last_error())
        if registered:
            user32.UnregisterHotKey(None, 1)

    def pause(self, on: bool) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_PAUSE, int(bool(on)), 0)

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(0.5)  # its keys are free before anyone registers them again (keys swapped in Settings)
