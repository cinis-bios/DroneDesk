"""A system-wide hotkey (RegisterHotKey) on its own message-loop thread."""

from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject, Signal

from ..i18n import T

log = logging.getLogger("dronedesk.hotkey")

MODS = {"ctrl": 0x0002, "alt": 0x0001, "shift": 0x0004, "win": 0x0008}
MOD_NOREPEAT = 0x4000
KEYS = {"space": 0x20, "enter": 0x0D, "pause": 0x13, "scrolllock": 0x91, "insert": 0x2D, "home": 0x24}
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def hotkey_label(spec: str) -> str:
    """"ctrl+alt+n" -> "Ctrl+Alt+N", the way it is written on a keyboard."""
    names = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win", "space": T("Пробел", "Space")}
    return "+".join(names.get(p.strip().lower(), p.strip().upper()) for p in spec.split("+") if p.strip())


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
    elif len(key) == 1 and key.isalnum():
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
        self._thread_id = 0

    def start(self) -> None:
        """Call after connecting `pressed`/`failed` - a failure emitted earlier would be lost."""
        threading.Thread(target=self._run, name="dronedesk-hotkey", daemon=True).start()

    def _fail(self, text: str) -> None:
        log.warning("hotkey %s: %s", self.spec, text)
        self.failed.emit(text)

    def _run(self) -> None:
        parsed = parse(self.spec)
        if parsed is None:
            self._fail(f"Не поняла горячую клавишу «{self.spec}».")
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        if not user32.RegisterHotKey(None, 1, parsed[0], parsed[1]):
            error = ctypes.get_last_error()
            if error == 1409:
                self._fail(f"Сочетание «{self.spec}» уже занято другой программой. Выберите другое в Настройках.")
            else:
                self._fail(f"Не удалось назначить горячую клавишу (код {error}).")
            return
        log.info("hotkey registered: %s", self.spec)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                self.pressed.emit()
        user32.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
