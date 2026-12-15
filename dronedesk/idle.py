"""Is the user at the computer? Seconds since the last keyboard or mouse input, and whether the session is locked.

Used for the automatic sleep (assistant.py): when nobody is there the microphone is closed, so DroneDesk does not
listen to an empty room, a video, or music for hours.
"""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes

log = logging.getLogger("dronedesk.idle")


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def idle_seconds() -> float:
    """Seconds since the last keyboard or mouse input (0 when it cannot be read)."""
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(info)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        return max(0.0, ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0)
    except Exception:  # noqa: BLE001 - not on Windows, or no desktop: treat the user as present
        return 0.0


def session_locked() -> bool:
    """The lock screen / secure desktop is up: the input desktop cannot be opened."""
    try:
        user32 = ctypes.windll.user32
        user32.OpenInputDesktop.restype = wintypes.HANDLE
        desktop = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not desktop:
            return True
        user32.CloseDesktop(desktop)
        return False
    except Exception:  # noqa: BLE001
        return False


def presence() -> tuple[float, bool]:
    """(seconds idle, session locked)."""
    return idle_seconds(), session_locked()
