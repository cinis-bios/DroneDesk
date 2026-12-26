"""Her hands on the screen (docs/V3_PLAN.md, Part C3-C5): clicks and typing that can be followed, and that the user can
always take over.

- C3: every click first shows its target (the pointer, ui/pointer.py), then the mouse glides there at the chosen speed
  (Careful · Normal · Fast, `agent.speed`), then clicks. Typing goes at that speed too.
- C4: the user always wins. Moving the mouse or pressing a key while she acts pauses her at once; she goes on after
  QUIET_S of calm. If the window in front changed meanwhile she waits for "продолжай" (then looks again: the target is
  found anew in the window now in front) and stops after CONTINUE_S. Esc twice stops everything (app.py watches for it
  while she acts); a single Esc cancels a countdown.
- C5: anything risky (a button named "Send", "Delete", "Pay"...) is counted down first: "Нажимаю через 3… (Esc — отмена)".

`WinSystem` is the real mouse and keyboard (SendInput, GetLastInputInfo); the tests give a fake one.
"""

from __future__ import annotations

import ctypes
import logging
import re
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Protocol

from .i18n import T

log = logging.getLogger("dronedesk.hands")

QUIET_S = 2.0  # the user is done when nothing moved for this long
POLL_S = 0.05
CONTINUE_S = 90.0  # after the window changed, how long she waits for "продолжай"


@dataclass(frozen=True)
class Speed:
    point_s: float  # the target is shown this long before she moves
    glide_s: float  # the mouse's way to it
    char_s: float  # per typed character


SPEEDS = {"careful": Speed(1.4, 0.7, 0.06), "normal": Speed(0.7, 0.35, 0.025), "fast": Speed(0.2, 0.1, 0.006)}
SPEED_NAMES = {"careful": ("Осторожно", "Careful"), "normal": ("Обычно", "Normal"), "fast": ("Быстро", "Fast")}

_RISKY = re.compile(r"отправ|удал|оплат|купи|покуп|заказ|подтверд|переве[дс]|стере|сотр|очист|выйти|опубликов|"
                    r"send|delete|remove|pay|buy|purchase|order|confirm|transfer|erase|clear|sign out|log out|publish|post\b|"
                    r"submit", re.IGNORECASE)


def risky_name(name: str) -> bool:
    """A control whose name says it sends, deletes, pays or publishes: counted down before she presses it."""
    return bool(_RISKY.search(name or ""))


class Interrupted(Exception):
    """She stopped: `reason` is "stopped" (Esc twice, "стоп", the hotkey), "window" (the screen changed and nobody said
    "продолжай") or "refind" (it changed and the user said "продолжай": look again before acting)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class System(Protocol):
    def last_input(self) -> int: ...
    def cursor(self) -> tuple[int, int]: ...
    def move(self, x: int, y: int) -> None: ...
    def click(self) -> None: ...
    def type_char(self, code: int) -> None: ...
    def foreground(self) -> int: ...


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class WinSystem:
    """The real mouse and keyboard of this computer."""

    MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004

    def last_input(self) -> int:
        info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
        return int(info.dwTime)

    def cursor(self) -> tuple[int, int]:
        point = wintypes.POINT()
        ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
        return point.x, point.y

    def move(self, x: int, y: int) -> None:
        ctypes.windll.user32.SetCursorPos(int(x), int(y))

    def click(self) -> None:
        from .tools import winapi

        events = [winapi.INPUT(type=winapi.INPUT_MOUSE, u=winapi._UNION(mi=winapi.MOUSEINPUT(0, 0, 0, flag, 0, 0)))
                  for flag in (self.MOUSEEVENTF_LEFTDOWN, self.MOUSEEVENTF_LEFTUP)]
        winapi._send(events)

    def type_char(self, code: int) -> None:
        from .tools import winapi

        winapi._send([
            winapi.INPUT(type=winapi.INPUT_KEYBOARD, u=winapi._UNION(ki=winapi.KEYBDINPUT(0, code, winapi.KEYEVENTF_UNICODE, 0, 0))),
            winapi.INPUT(type=winapi.INPUT_KEYBOARD, u=winapi._UNION(ki=winapi.KEYBDINPUT(0, code, winapi.KEYEVENTF_UNICODE | winapi.KEYEVENTF_KEYUP, 0, 0))),
        ])

    def foreground(self) -> int:
        from .tools.winapi import front_window

        return int(front_window() or 0)  # her own chat in front does not count as the user changing windows

    def bring_forward(self, hwnd: int) -> bool:
        from .tools.winapi import bring_forward

        return bring_forward(hwnd)


class Hands:
    """Clicks and typing at the user's chosen speed, each target shown first, the user always first."""

    def __init__(self, speed_of: Callable[[], str] = lambda: "normal", system: System | None = None,
                 sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic) -> None:
        self.speed_of = speed_of
        self.system = system or WinSystem()
        self.sleep = sleep
        self.clock = clock
        self.show: Callable[[tuple[int, int, int, int], str, float], None] = lambda rect, label, seconds: None  # the pointer
        self.status: Callable[[str], None] = lambda text: None  # the status line under her
        self.note: Callable[[str], None] = lambda text: None  # one message in the chat (the countdown)
        self._seen = 0  # the last input tick that was hers (or already looked at)
        self.waiting_continue = False
        self.counting = False
        self._go_on = threading.Event()
        self._abort = threading.Event()

    def go_on(self) -> bool:
        """"Продолжай": the wait after a changed window ends. False: she was not waiting."""
        if not self.waiting_continue:
            return False
        self._go_on.set()
        return True

    def abort_countdown(self) -> bool:
        """A single Esc during a countdown. False: there was none."""
        if not self.counting:
            return False
        self._abort.set()
        return True

    @property
    def speed(self) -> Speed:
        return SPEEDS.get(self.speed_of(), SPEEDS["normal"])

    # ------------------------------------------------------------ the user always wins

    def mark(self) -> None:
        """Everything up to now is known: her own input, or the user's that was already waited out."""
        self._seen = self.system.last_input()

    def user_busy(self) -> bool:
        return self.system.last_input() != self._seen

    def wait_for_user(self, cancel: threading.Event, window: int = 0) -> None:
        """If the user touched the mouse or the keyboard, wait until they have been still for QUIET_S. Raises Interrupted
        when stopped, or when the window in front is no longer `window` afterwards."""
        if not self.user_busy():
            return
        log.info("the user moved: paused")
        self.status(T("Пауза: жду, пока ты закончишь…", "Paused: waiting for you to finish…"))
        quiet_from = self.clock()
        self.mark()
        while self.clock() - quiet_from < QUIET_S:
            if cancel.is_set():
                raise Interrupted("stopped")
            if self.user_busy():
                quiet_from = self.clock()
                self.mark()
            self.sleep(POLL_S)
        if window and self.system.foreground() != window:
            self._await_continue(cancel)
            raise Interrupted("refind")
        self.status("")

    def _await_continue(self, cancel: threading.Event) -> None:
        """The window in front is not the one she was working in: nothing is clicked blindly. She waits for
        "продолжай" (then the caller looks again) and gives up after CONTINUE_S."""
        self._go_on.clear()
        self.waiting_continue = True
        self.status(T("Окно поменялось. Скажи «продолжай» — продолжу здесь. Esc дважды — стоп.",
                      "The window changed. Say “continue” and I'll go on here. Esc twice stops me."))
        try:
            end = self.clock() + CONTINUE_S
            while not self._go_on.is_set():
                if cancel.is_set():
                    raise Interrupted("stopped")
                if self.clock() > end:
                    raise Interrupted("window")
                self.sleep(POLL_S)
        finally:
            self.waiting_continue = False
            self.status("")
        self.mark()

    def _hold(self, seconds: float, cancel: threading.Event, window: int) -> None:
        """Wait while the target is shown; the user moving pauses it."""
        end = self.clock() + seconds
        while self.clock() < end:
            if cancel.is_set():
                raise Interrupted("stopped")
            if self.user_busy():
                self.wait_for_user(cancel, window)
                end = self.clock() + seconds  # shown again in full after the pause
            self.sleep(min(POLL_S, max(0.0, end - self.clock())))

    # ------------------------------------------------------------ acting

    def glide(self, to: tuple[int, int], seconds: float) -> None:
        """The mouse travels to `to` in small steps, so the eye can follow it (an ease-out, no jump)."""
        start = self.system.cursor()
        steps = max(1, int(seconds / 0.016))
        for i in range(1, steps + 1):
            t = i / steps
            eased = 1 - (1 - t) ** 3
            self.system.move(round(start[0] + (to[0] - start[0]) * eased), round(start[1] + (to[1] - start[1]) * eased))
            if i < steps:
                self.sleep(seconds / steps)

    def click(self, rect: tuple[int, int, int, int], label: str, cancel: threading.Event, window: int = 0) -> None:
        speed = self.speed
        self.mark()
        self.wait_for_user(cancel, window)
        self.show(rect, label, speed.point_s + speed.glide_s + 0.3)
        self._hold(speed.point_s, cancel, window)
        if window and self.system.foreground() != window:
            self._await_continue(cancel)
            raise Interrupted("refind")
        center = ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        self.glide(center, speed.glide_s)
        if cancel.is_set():
            raise Interrupted("stopped")
        self.system.click()
        self.sleep(0.05)
        self.mark()

    def type(self, text: str, cancel: threading.Event, window: int = 0) -> None:
        """Typed at the chosen speed; the user typing or moving pauses it between characters."""
        from .tools.winapi import utf16_units

        speed = self.speed
        self.mark()
        for code in utf16_units(text.replace("\n", "\r")):
            if cancel.is_set():
                raise Interrupted("stopped")
            if self.user_busy():
                self.wait_for_user(cancel, window)
            self.system.type_char(code)
            self.mark()
            if speed.char_s:
                self.sleep(speed.char_s)

    def count_down(self, what: str, seconds: int, cancel: threading.Event) -> bool:
        """C5: "Нажимаю «Отправить» через 3… (Esc — отмена)". False: cancelled (Esc, "стоп", the hotkey)."""
        self._abort.clear()
        self.counting = True
        try:
            for left in range(int(seconds), 0, -1):
                self.status(T(f"{what} через {left}… (Esc — отмена)", f"{what} in {left}… (Esc to cancel)"))
                end = self.clock() + 1.0
                while self.clock() < end:
                    if cancel.is_set() or self._abort.is_set():
                        return False
                    self.sleep(POLL_S)
            return not (cancel.is_set() or self._abort.is_set())
        finally:
            self.counting = False
            self.status("")
