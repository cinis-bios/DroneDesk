"""Battery: when the assistant should stop transcribing everything the room says.

Listening for her name means the speech recogniser runs on every phrase it hears, addressed to her or not. In the log
of the days with Qwen3-ASR that was 598 phrases in 22 hours of waiting, 29 of them leading to anything, about two seconds
of processor time each: 1.5% of the time on average, but 15-60% in the short sessions with a lot of speech or sound near
the microphone. So on a battery it matters when it is busy around her, and below a charge level she listens only after a
click or the hotkey, like with "Просыпаться по имени" switched off, and comes back to the name when the charger is in.

Windows only (GetSystemPowerStatus); anywhere else, or on a desktop with no battery, nothing is ever "low".
"""

from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass


@dataclass(frozen=True)
class Power:
    percent: int | None  # None: no battery, or Windows does not know
    discharging: bool  # running on the battery (not plugged in)
    os_saver: bool = False  # Windows' own "Battery saver" is on

    @property
    def low_reason(self) -> str:
        if self.percent is not None:
            return f"заряд {self.percent}%"
        return "включена экономия заряда Windows" if self.os_saver else ""


def parse(ac_line: int, flag: int, percent: int, system_flag: int = 0) -> Power:
    """SYSTEM_POWER_STATUS fields to a Power. ACLineStatus: 0 on battery, 1 plugged in, 255 unknown. BatteryFlag: bit 8
    charging, bit 128 no battery, 255 unknown. BatteryLifePercent: 0-100, 255 unknown."""
    if flag != 255 and flag & 128:
        return Power(None, False)  # a desktop: there is no battery to save
    pct = percent if 0 <= percent <= 100 else None
    charging = flag != 255 and bool(flag & 8)
    discharging = ac_line == 0 and not charging
    return Power(pct, discharging, os_saver=bool(system_flag & 1) and ac_line == 0)


class _Status(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong)]


def read_power() -> Power:
    """The state of the battery now. Never raises: when it cannot be read, she is simply not on a low battery."""
    if sys.platform != "win32":
        return Power(None, False)
    try:
        status = _Status()
        if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):  # type: ignore[attr-defined]
            return Power(None, False)
        return parse(status.ACLineStatus, status.BatteryFlag, status.BatteryLifePercent, status.SystemStatusFlag)
    except (OSError, AttributeError):
        return Power(None, False)


class PowerSaver:
    """When to switch the saving on and off. A policy only: it is told the battery state and says what changed.

    On: running on the battery and at or below `below` percent (or Windows' own saver is on). Off: plugged in, or the
    charge is `margin` points above the threshold again (the threshold may have been raised in the settings)."""

    def __init__(self, margin: int = 5) -> None:
        self.on = False
        self.margin = margin

    def update(self, power: Power, enabled: bool = True, below: int = 20) -> bool | None:
        """The new state when it changed, else None."""
        want = self.on
        if not enabled or not power.discharging:
            want = False
        elif (power.percent is not None and power.percent <= below) or power.os_saver:
            want = True
        elif self.on and power.percent is not None and power.percent >= below + self.margin:
            want = False
        if want == self.on:
            return None
        self.on = want
        return want
