"""Programs, websites, folders, keys, windows and text entry."""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from . import winapi
from .base import Param, Registry, Result, Risk, Tool

log = logging.getLogger("dronedesk.desktop")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ----------------------------------------------------------------- programs

def open_app(value: str, label: str) -> Result:
    from . import yandex_music

    if value == yandex_music.APP_ID and yandex_music.installed():
        return yandex_music.open_app()  # started so that DroneDesk can search and play in it
    if value.startswith("exe:"):
        subprocess.Popen([value[4:]], creationflags=_NO_WINDOW, close_fds=True)
    else:
        # The AppID from Get-StartApps; explorer launches classic and Store apps alike.
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{value}"], creationflags=_NO_WINDOW, close_fds=True)
    return Result.done(f"Открываю {label}.")


def open_uri(value: str, label: str) -> Result:
    os.startfile(value)  # noqa: S606 - a fixed ms-settings:/shell: target from the catalogue
    return Result.done(f"Открываю {label}.")


def _label_tokens(label: str) -> list[str]:
    return [t for t in re.split(r"[^\w]+", label.lower()) if len(t) >= 3 and t not in ("google", "microsoft", "desktop")]


def close_app(value: str, label: str) -> Result:
    """Politely close the program's windows (WM_CLOSE) - never force-kill."""
    import psutil

    tokens = _label_tokens(label) or [label.lower()]
    closed = 0
    for hwnd in winapi.top_windows():
        pid = winapi.pid_of(hwnd)
        try:
            name = psutil.Process(pid).name().lower()
        except psutil.Error:
            continue
        if name in ("explorer.exe", "python.exe", "pythonw.exe"):
            continue
        if any(token in name for token in tokens):
            closed += winapi.close_window(hwnd)
    if not closed:
        return Result.fail(f"{label} не запущен.")
    return Result.done(f"Закрываю {label}.")


# ------------------------------------------------------------------ the web

_opened: list[tuple[float, str]] = []  # (when, address) of what she opened in the browser lately
SAME_PAGE_S = 20.0  # the same page again within this is not opened again
BURST = (3, 15.0)  # at most this many pages within this many seconds
_throttle_lock = threading.Lock()


def _may_open(url: str, now: float | None = None) -> Result | None:
    """None when the page may be opened, else the answer to give. A phrase heard twice, a video that talks into the
    microphone, a model that keeps proposing: none of them may fill the browser with tabs."""
    now = time.monotonic() if now is None else now
    with _throttle_lock:
        _opened[:] = [(t, u) for t, u in _opened if now - t < 60]
        if any(u == url and now - t < SAME_PAGE_S for t, u in _opened):
            return Result.done("Это уже открыто.")
        if sum(1 for t, _u in _opened if now - t < BURST[1]) >= BURST[0]:
            return Result.fail("Слишком много вкладок подряд. Подожди немного.")
        _opened.append((now, url))
    return None


def _browse(url: str) -> None:
    webbrowser.open(url)


def open_url(value: str, label: str) -> Result:
    if not value.startswith(("https://", "http://")):
        return Result.fail("Это не адрес сайта.")
    refused = _may_open(value)
    if refused is not None:
        return refused
    _browse(value)
    return Result.done(f"Открываю {label}.")


def search(query: str) -> Result:
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(query)
    refused = _may_open(url)
    if refused is not None:
        return refused
    _browse(url)
    return Result.done("Ищу.")


def _first_youtube_video(query: str) -> str | None:
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "ru"})
    with urllib.request.urlopen(request, timeout=6) as response:  # noqa: S310 - fixed https host
        html = response.read().decode("utf-8", "replace")
    match = re.search(r'"videoId":"([\w-]{11})"', html)
    return match.group(1) if match else None


def youtube(query: str, play: bool = False) -> Result:
    if play:
        try:
            video = _first_youtube_video(query)
        except Exception as error:  # noqa: BLE001 - offline, blocked, layout changed
            log.info("youtube lookup failed: %s", error)
            video = None
        if video:
            watch = f"https://www.youtube.com/watch?v={video}"
            refused = _may_open(watch)
            if refused is not None:
                return refused
            _browse(watch)
            return Result.done("Включаю.")
    results = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(query)
    refused = _may_open(results)
    if refused is not None:
        return refused
    _browse(results)
    return Result.done("Ищу на YouTube.")


# ------------------------------------------------------------------ folders

def open_folder(value: str, label: str) -> Result:
    path = Path(value)
    if not path.is_dir():
        return Result.fail(f"Папка «{label}» не найдена.")
    os.startfile(str(path))  # noqa: S606
    return Result.done(f"Открываю {label}.")


_BAD_NAME = re.compile(r'[<>:"/\\|?*]')


def create_folder(name: str, base: Path | None = None) -> Result:
    if _BAD_NAME.search(name) or name.strip(". ") != name or len(name) > 120:
        return Result.fail("Такое название папки нельзя использовать.")
    base = base or Path(os.path.expandvars(r"%USERPROFILE%\Desktop"))
    path = base / name
    if path.exists():
        return Result.fail(f"Папка «{name}» уже есть.")
    path.mkdir()
    return Result.done(f"Создала папку «{name}» на рабочем столе.", str(path))


# ------------------------------------------------------------- keys/windows

def press_keys(keys: list) -> Result:
    if not all(isinstance(k, str) for k in keys) or not keys:
        return Result.fail("Не поняла, какие клавиши нажать.")
    if sorted(keys) == ["alt", "ctrl", "delete"]:
        return Result.fail("Это сочетание Windows не разрешает нажимать программам.")
    winapi.press(keys)
    return Result.done("Нажимаю.")


def type_text(text: str) -> Result:
    time.sleep(0.15)  # let the target window finish taking focus back from DroneDesk
    winapi.type_text(text)
    return Result.done("Напечатала.")


def scroll(direction: str) -> Result:
    winapi.scroll(5 if direction == "up" else -5)
    return Result.done("Листаю.")


def _foreground_or_fail() -> int | Result:
    hwnd = winapi.foreground()
    if not hwnd or not winapi.title(hwnd):
        return Result.fail("Не вижу активного окна.")
    return hwnd


def minimize() -> Result:
    hwnd = _foreground_or_fail()
    if isinstance(hwnd, Result):
        return hwnd
    winapi.show(hwnd, winapi.SW_MINIMIZE)
    return Result.done("Сворачиваю.")


def maximize() -> Result:
    hwnd = _foreground_or_fail()
    if isinstance(hwnd, Result):
        return hwnd
    winapi.show(hwnd, winapi.SW_MAXIMIZE)
    return Result.done("Разворачиваю.")


def close_foreground() -> Result:
    hwnd = _foreground_or_fail()
    if isinstance(hwnd, Result):
        return hwnd
    winapi.close_window(hwnd)
    return Result.done("Закрываю окно.")


def register(registry: Registry) -> None:
    target = {"value": Param(str), "label": Param(str)}
    registry.register(Tool("apps.open", "Открыть программу из каталога", open_app, dict(target)))
    registry.register(Tool("apps.open_uri", "Открыть раздел Windows (параметры, корзина)", open_uri, dict(target)))
    registry.register(Tool("apps.close", "Закрыть программу (вежливо, без принудительного завершения)", close_app,
                           dict(target), risk=Risk.MEDIUM))
    registry.register(Tool("web.open", "Открыть сайт", open_url, dict(target)))
    registry.register(Tool("web.search", "Найти в интернете", search, {"query": Param(str)}))
    registry.register(Tool("web.youtube", "Найти или включить на YouTube", youtube,
                           {"query": Param(str), "play": Param(bool, required=False)}))
    registry.register(Tool("files.open_folder", "Открыть папку", open_folder, dict(target)))
    registry.register(Tool("files.create_folder", "Создать папку на рабочем столе", create_folder,
                           {"name": Param(str)}))
    registry.register(Tool("keys.press", "Нажать сочетание клавиш", press_keys, {"keys": Param(list)},
                           risk=Risk.MEDIUM))
    registry.register(Tool("keys.type", "Напечатать текст в активном окне", type_text, {"text": Param(str)},
                           risk=Risk.MEDIUM))
    registry.register(Tool("keys.scroll", "Прокрутить страницу", scroll,
                           {"direction": Param(str, choices=("up", "down"))}))
    registry.register(Tool("windows.minimize", "Свернуть активное окно", lambda: minimize()))
    registry.register(Tool("windows.maximize", "Развернуть активное окно", lambda: maximize()))
    registry.register(Tool("windows.close", "Закрыть активное окно", lambda: close_foreground(), risk=Risk.MEDIUM))
    registry.register(Tool("windows.switch", "Переключиться на другое окно",
                           lambda: (winapi.press(["alt", "tab"]), Result.done("Переключаю."))[1]))
    registry.register(Tool("windows.show_desktop", "Свернуть все окна",
                           lambda: (winapi.press(["win", "d"]), Result.done("Сворачиваю всё."))[1]))
