"""Thin ctypes layer over the Win32 calls the tools need: synthetic input and windows.

SendInput rather than SendKeys/PowerShell: it is instant, needs no helper
process, types Russian regardless of the keyboard layout (KEYEVENTF_UNICODE),
and can send the Windows key, which SendKeys cannot. Approach informed by
Capricorn's automation.py (MIT, see THIRD_PARTY_NOTICES.md); written fresh here.
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

user32 = ctypes.WinDLL("user32", use_last_error=True)
ULONG_PTR = ctypes.c_size_t

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_EXTENDEDKEY, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0001, 0x0002, 0x0004
MOUSEEVENTF_WHEEL = 0x0800
WM_CLOSE = 0x0010
SW_MINIMIZE, SW_MAXIMIZE, SW_RESTORE = 6, 3, 9


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]


class _UNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _UNION)]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT

VK = {
    "win": 0x5B, "ctrl": 0x11, "alt": 0x12, "shift": 0x10, "tab": 0x09, "enter": 0x0D, "esc": 0x1B,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "printscreen": 0x2C, "capslock": 0x14,
    "media_play_pause": 0xB3, "media_next": 0xB0, "media_prev": 0xB1, "media_stop": 0xB2,
}
for _i in range(1, 13):
    VK[f"f{_i}"] = 0x6F + _i
for _c in "abcdefghijklmnopqrstuvwxyz":
    VK[_c] = ord(_c.upper())
for _d in "0123456789":
    VK[_d] = ord(_d)
EXTENDED = {"win", "delete", "insert", "home", "end", "pageup", "pagedown", "left", "up", "right", "down",
            "media_play_pause", "media_next", "media_prev", "media_stop"}
MODIFIERS = ("ctrl", "alt", "shift", "win")


def _key(vk: int, up: bool, extended: bool) -> INPUT:
    flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
    return INPUT(type=INPUT_KEYBOARD, u=_UNION(ki=KEYBDINPUT(vk, 0, flags, 0, 0)))


def _send(events: list[INPUT]) -> None:
    array = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), array, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise OSError(ctypes.get_last_error(), "SendInput was blocked")


def press(keys: list[str]) -> None:
    """Press a combination: modifiers held, the rest tapped, all released in reverse."""
    unknown = [k for k in keys if k not in VK]
    if unknown:
        raise ValueError(f"unknown keys {unknown}")
    mods = [k for k in keys if k in MODIFIERS]
    rest = [k for k in keys if k not in MODIFIERS]
    events = [_key(VK[k], False, k in EXTENDED) for k in mods]
    for k in rest:
        events += [_key(VK[k], False, k in EXTENDED), _key(VK[k], True, k in EXTENDED)]
    if not rest:  # "нажми вин" - a lone modifier is still a press
        pass
    events += [_key(VK[k], True, k in EXTENDED) for k in reversed(mods)]
    _send(events)


def utf16_units(text: str) -> list[int]:
    """What SendInput types: UTF-16 code units (an emoji is two of them, a surrogate pair)."""
    raw = text.encode("utf-16-le")
    return [int.from_bytes(raw[i:i + 2], "little") for i in range(0, len(raw), 2)]


def type_text(text: str, delay: float = 0.004) -> None:
    for code in utf16_units(text.replace("\n", "\r")):
        _send([
            INPUT(type=INPUT_KEYBOARD, u=_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0))),
            INPUT(type=INPUT_KEYBOARD, u=_UNION(ki=KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))),
        ])
        if delay:
            time.sleep(delay)


def scroll(clicks: int) -> None:
    """Positive scrolls up, negative down, in wheel notches (120 units each)."""
    _send([INPUT(type=INPUT_MOUSE, u=_UNION(mi=MOUSEINPUT(0, 0, ctypes.c_uint32(clicks * 120).value,
                                                          MOUSEEVENTF_WHEEL, 0, 0)))])


# ------------------------------------------------------------------ windows

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.IsIconic.argtypes = (wintypes.HWND,)
EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


SPI_GETCLIENTAREAANIMATION = 0x1042


def animations_on() -> bool:
    """Windows' own "Animation effects" switch (Settings > Accessibility > Visual effects). True when it cannot be read."""
    flag = wintypes.BOOL(True)
    try:
        if user32.SystemParametersInfoW(SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(flag), 0):
            return bool(flag.value)
    except (OSError, AttributeError):
        pass
    return True


def foreground() -> int:
    return user32.GetForegroundWindow() or 0


def title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def pid_of(hwnd: int) -> int:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def top_windows() -> list[int]:
    """Visible, titled, unowned top-level windows - the ones a person would call a window."""
    found: list[int] = []

    def callback(hwnd, _lparam):
        if user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd) > 0 and not user32.GetWindow(hwnd, 4):
            found.append(hwnd)
        return True

    user32.EnumWindows(EnumWindowsProc(callback), 0)
    return found


def _cloaked(hwnd: int) -> bool:
    """A window Windows keeps but does not show (a suspended Store app): not one a person sees."""
    try:
        value = wintypes.DWORD()
        ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), ctypes.sizeof(value))
        return bool(value.value)
    except (AttributeError, OSError):
        return False


def front_window() -> int:
    """The window the user works in: the one in front, or, when that is one of DroneDesk's own (the chat she was typed
    to, her bubble), the first of someone else's below it."""
    import os

    hwnd = foreground()
    if hwnd and pid_of(hwnd) != os.getpid():
        return hwnd
    for other in top_windows():  # top to bottom
        if pid_of(other) != os.getpid() and not user32.IsIconic(other) and not _cloaked(other):
            return other
    return 0


def bring_forward(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.SetForegroundWindow(hwnd))


def close_window(hwnd: int) -> bool:
    """A polite close (WM_CLOSE) - the program may still ask about unsaved work."""
    return bool(user32.PostMessageW(hwnd, WM_CLOSE, 0, 0))


def show(hwnd: int, command: int) -> None:
    user32.ShowWindow(hwnd, command)


# ---------------------------------------------------------------- clipboard
# Plain Win32, callable from any thread (tools run on a worker thread, where Qt's clipboard must not be touched).

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GlobalAlloc.argtypes = (wintypes.UINT, ctypes.c_size_t)
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = (wintypes.HGLOBAL,)
kernel32.GlobalFree.argtypes = (wintypes.HGLOBAL,)
user32.OpenClipboard.argtypes = (wintypes.HWND,)
user32.GetClipboardData.argtypes = (wintypes.UINT,)
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = (wintypes.UINT, wintypes.HANDLE)
user32.SetClipboardData.restype = wintypes.HANDLE


def _open_clipboard() -> bool:
    for _ in range(10):  # another program may hold it for a moment
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.03)
    return False


def get_clipboard() -> str:
    """The text on the clipboard ("" when there is none, or it stays busy)."""
    if not _open_clipboard():
        return ""
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def set_clipboard(text: str) -> bool:
    if not _open_clipboard():
        return False
    try:
        user32.EmptyClipboard()
        raw = text.encode("utf-16-le") + b"\0\0"
        handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            kernel32.GlobalFree(handle)
            return False
        ctypes.memmove(pointer, raw, len(raw))
        kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)  # on success the clipboard owns it
            return False
        return True
    finally:
        user32.CloseClipboard()


def set_topmost(hwnd: int, on: bool = True) -> bool:
    """Keep the window above the others, or let it go."""
    HWND_TOPMOST, HWND_NOTOPMOST, NOSIZE, NOMOVE, NOACTIVATE = -1, -2, 0x0001, 0x0002, 0x0010
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    return bool(user32.SetWindowPos(hwnd, HWND_TOPMOST if on else HWND_NOTOPMOST, 0, 0, 0, 0, NOSIZE | NOMOVE | NOACTIVATE))


def focus(hwnd: int) -> bool:
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Windows refuses SetForegroundWindow from a background process unless the
    # last input event was ours; a no-op Alt tap satisfies that rule.
    _send([_key(VK["alt"], False, False), _key(VK["alt"], True, False)])
    return bool(user32.SetForegroundWindow(hwnd))
