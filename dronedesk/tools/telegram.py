"""Sending a Telegram message through the Telegram Desktop window.

UI automation, not an API: there is no local Telegram API without logging in
a second client, which would mean handling the user's credentials. So this
drives the real window - and therefore verifies each step instead of
assuming it worked. The chat is only typed into after the window title
proves the right chat is open; otherwise nothing is sent.

Sequence adapted from Capricorn's automation.py (MIT, see THIRD_PARTY_NOTICES.md).
"""

from __future__ import annotations

import logging
import subprocess
import time

from . import winapi
from .base import Param, Registry, Result, Risk, Tool

log = logging.getLogger("dronedesk.telegram")


def _telegram_window() -> int | None:
    import psutil

    for hwnd in winapi.top_windows():
        try:
            if psutil.Process(winapi.pid_of(hwnd)).name().lower() == "telegram.exe":
                return hwnd
        except psutil.Error:
            continue
    return None


def _paste(text: str) -> None:
    """Paste via the clipboard: Telegram drops characters typed too fast."""
    old = winapi.get_clipboard()
    if not winapi.set_clipboard(text):  # another program holds it: slower, but it gets there
        winapi.type_text(text, delay=0.02)
        return
    time.sleep(0.05)
    winapi.press(["ctrl", "v"])
    time.sleep(0.5)
    winapi.set_clipboard(old)


def _stem(word: str) -> str:
    """"мамой" -> "мам", "диме" -> "дим": spoken names come in any case, Telegram matches a prefix."""
    if len(word) > 4 and word.endswith(("ой", "ей", "ом", "ем", "ою", "ею", "ам", "ям")):
        return word[:-2]
    if len(word) > 3 and word.endswith(("е", "у", "ю", "ы", "и", "а", "я")):
        return word[:-1]
    return word


def _open_chat(chat: str) -> int | Result:
    """Bring up Telegram Desktop with `chat` open. Returns the window, or a failed Result."""
    hwnd = _telegram_window()
    if hwnd is None:
        subprocess.Popen(["explorer.exe", "tg://"], close_fds=True)
        for _ in range(20):
            time.sleep(0.4)
            hwnd = _telegram_window()
            if hwnd:
                break
    if hwnd is None:
        return Result.fail("Telegram не открылся. Он установлен?")
    winapi.focus(hwnd)
    time.sleep(0.4)
    winapi.press(["esc"])
    time.sleep(0.2)
    winapi.press(["esc"])
    time.sleep(0.3)
    winapi.press(["ctrl", "a"])
    stems = [_stem(w) for w in chat.lower().split() if len(w) >= 2]
    _paste(" ".join(stems) or chat)
    time.sleep(1.5)  # Telegram searches as you type
    winapi.press(["enter"])
    for _ in range(12):
        time.sleep(0.3)
        title = winapi.title(hwnd).replace("‎", "").lower()
        if any(s[:4] in title for s in stems):
            break
    else:
        return Result.fail(f"Не нашла чат «{chat}».", winapi.title(hwnd))
    return hwnd


def open_chat(chat: str) -> Result:
    opened = _open_chat(chat)
    if isinstance(opened, Result):
        return opened
    return Result.done(f"Открыла чат «{chat}».")


def send(chat: str, text: str) -> Result:
    opened = _open_chat(chat)
    if isinstance(opened, Result):
        return Result.fail(opened.say + " Ничего не отправила.", opened.detail)
    _paste(text)
    time.sleep(0.2)
    winapi.press(["enter"])
    return Result.done(f"Отправила в чат «{chat}».")


def register(registry: Registry) -> None:
    # Opening a chat only shows it; nothing is sent, so it needs no confirmation.
    registry.register(Tool("telegram.open_chat", "Открыть чат в Telegram Desktop", open_chat, {"chat": Param(str)}))
    registry.register(Tool(
        "telegram.send",
        "Отправить сообщение в Telegram Desktop (только после подтверждения)",
        send,
        {"chat": Param(str), "text": Param(str)},
        risk=Risk.HIGH,
        confirm_text=lambda p: f"Отправить в Telegram, чат «{p['chat']}»: «{p['text']}»?",
    ))
