"""Yandex Music desktop app: open it, search and play a track, start «Моя волна».

The app (Electron, ru.yandex.desktop.music) registers no link scheme and has no API, so this
drives its window through Windows UI Automation - the same accessibility interface screen
readers use. Electron only exposes that interface to programs when started with
--force-renderer-accessibility, so DroneDesk launches the app with that flag (and, if it is already
running without it, restarts it once). Measured on this laptop: the search box opens in ~0.7 s,
results appear ~3 s after the query is typed.

Playing and pausing what is already on is not done here: the app publishes its player to
Windows, so the ordinary media commands (пауза, дальше, что играет) already work for it.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path

from .base import Param, Registry, Result, Tool

log = logging.getLogger("dronedesk.yandex_music")
APP_ID = "ru.yandex.desktop.music"
FLAG = "--force-renderer-accessibility"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def exe() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "YandexMusic" / "Яндекс Музыка.exe"


def installed() -> bool:
    return exe().is_file()


class _Ui:
    """A thin, read-mostly view of the app's window through UI Automation."""

    def __init__(self) -> None:
        from ..media.sessions import com_ready

        com_ready()
        import comtypes.client

        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as UIA

        self.UIA = UIA
        self.auto = comtypes.client.CreateObject(UIA.CUIAutomation, interface=UIA.IUIAutomation)

    def window(self):
        import comtypes
        import psutil

        windows = self.auto.GetRootElement().FindAll(self.UIA.TreeScope_Children, self.auto.CreateTrueCondition())
        for i in range(windows.Length):
            w = windows.GetElement(i)
            try:
                if "яндекс" in psutil.Process(w.CurrentProcessId).name().lower() and "Яндекс Музыка" in (w.CurrentName or ""):
                    return w
            except (psutil.Error, OSError, comtypes.COMError):  # a window that closes while it is being looked at
                continue
        return None

    def elements(self, window, control_type=None) -> list:
        cond = (self.auto.CreatePropertyCondition(self.UIA.UIA_ControlTypePropertyId, control_type)
                if control_type else self.auto.CreateTrueCondition())
        found = window.FindAll(self.UIA.TreeScope_Descendants, cond)
        return [found.GetElement(i) for i in range(found.Length)]

    def accessible(self, window) -> bool:
        return window is not None and len(self.elements(window)) > 40

    def invoke(self, element) -> None:
        pattern = element.GetCurrentPattern(self.UIA.UIA_InvokePatternId)
        pattern.QueryInterface(self.UIA.IUIAutomationInvokePattern).Invoke()

    def set_text(self, element, text: str) -> None:
        element.SetFocus()
        pattern = element.GetCurrentPattern(self.UIA.UIA_ValuePatternId)
        pattern.QueryInterface(self.UIA.IUIAutomationValuePattern).SetValue(text)


def _kill_app() -> None:
    import psutil

    for proc in psutil.process_iter(["name"]):
        if (proc.info["name"] or "").lower() == "яндекс музыка.exe":
            try:
                proc.kill()
            except psutil.Error:
                pass


def _started_with_flag() -> bool | None:
    """True/False for a running app, None when it is not running."""
    import psutil

    for proc in psutil.process_iter(["name", "cmdline"]):
        try:
            cmd = proc.info["cmdline"] or []
            if (proc.info["name"] or "").lower() == "яндекс музыка.exe" and not any(a.startswith("--type=") for a in cmd):
                return FLAG in cmd
        except psutil.Error:
            continue
    return None


def _show(window) -> None:
    """A minimised (or tray-hidden) Chromium window publishes no elements: bring it up first."""
    from . import winapi

    hwnd = window.CurrentNativeWindowHandle
    if hwnd:
        winapi.show(hwnd, 9)  # SW_RESTORE: also un-hides a window closed to the tray
        winapi.focus(hwnd)


def _ready(ui: _Ui, timeout: float = 45.0):
    """The app's window with its accessibility tree open, starting it (or, only if it was started
    without the accessibility flag, restarting it) when needed."""
    window = ui.window()
    if ui.accessible(window):
        return window
    flagged = _started_with_flag()
    if flagged:
        _show(window) if window is not None else None
    else:
        if flagged is False:
            # Running, but started without the flag (by the user or by Windows at login): the
            # interface stays closed to DroneDesk until the app is restarted.
            log.info("restarting Yandex Music with %s", FLAG)
            _kill_app()
            time.sleep(1.0)
        subprocess.Popen([str(exe()), FLAG], creationflags=_NO_WINDOW, close_fds=True)
    deadline = time.time() + timeout
    shown = False
    while time.time() < deadline:
        time.sleep(0.5)
        window = ui.window()
        if ui.accessible(window):
            return window
        if window is not None and not shown:  # a freshly started app may come up minimised to the tray
            _show(window)
            shown = True
    return None


def open_app() -> Result:
    if not installed():
        return Result.fail("Приложение Яндекс Музыка не установлено.")
    window = _ready(_Ui())
    if window is None:
        return Result.fail("Яндекс Музыка не открылась.")
    try:
        window.SetFocus()
    except Exception:  # noqa: BLE001 - focusing is a nicety
        pass
    return Result.done("Открываю Яндекс Музыку.")


def _by_name(ui: _Ui, window, control_type, name: str):
    return next((e for e in ui.elements(window, control_type) if (e.CurrentName or "") == name), None)


def _ours_stops() -> None:
    """Yandex Music plays now: DroneDesk's own player makes room for it."""
    from . import media

    if media.PLAYER is not None:
        try:
            media.PLAYER.hub.call(media.PLAYER.window.other_began)
        except Exception as error:  # noqa: BLE001
            log.info("the player did not make room: %s", type(error).__name__)


def play(query: str) -> Result:
    if not installed():
        return Result.fail("Приложение Яндекс Музыка не установлено.")
    ui = _Ui()
    window = _ready(ui)
    if window is None:
        return Result.fail("Яндекс Музыка не открылась.")
    UIA = ui.UIA
    link = _by_name(ui, window, UIA.UIA_HyperlinkControlTypeId, "Поиск")
    if link is None:
        return Result.fail("Не нашла поиск в Яндекс Музыке.")
    ui.invoke(link)
    box = None
    for _ in range(25):
        time.sleep(0.2)
        edits = ui.elements(ui.window(), UIA.UIA_EditControlTypeId)
        if edits:
            box = edits[0]
            break
    if box is None:
        return Result.fail("Поле поиска в Яндекс Музыке не появилось.")
    before = _first_result(ui)
    ui.set_text(box, query)

    # The results list, as the app lays it out (inspected 2026-10-28): "Очистить поиск", the filter
    # tabs, then per result an image named "Трек Believer" / "Артист ..." followed by its
    # «Воспроизведение» button. Wait until the list is the new one - it changed from the previous
    # search, or names a word of the query - so an old result is never played.
    words = [w for w in query.lower().split() if len(w) >= 3] or [query.lower()]
    started = time.time()
    while time.time() - started < 8:
        time.sleep(0.5)
        found = _first_result(ui)
        if found is None:
            continue
        title, button = found
        fresh = title != (before[0] if before else None) or any(w in title.lower() for w in words)
        if not fresh and time.time() - started < 4:
            continue
        ui.invoke(button)
        _ours_stops()
        return Result.done(f"Включаю {title.split(' ', 1)[-1].strip() or query}.")
    return Result.fail(f"Не нашла «{query}» в Яндекс Музыке.")


RESULT_KINDS = ("Трек ", "Артист ", "Альбом ", "Сингл ", "Плейлист ", "Подкаст ", "Книга ")


def _first_result(ui: _Ui):
    """(name, play button) of the top search result, or None while there is none."""
    UIA = ui.UIA
    window = ui.window()
    if window is None:
        return None
    items = ui.elements(window)
    names = [(e.CurrentName or "") for e in items]
    try:
        start = names.index("Очистить поиск")
    except ValueError:
        return None
    for i in range(start + 1, len(items)):
        if items[i].CurrentControlType == UIA.UIA_ImageControlTypeId and names[i].startswith(RESULT_KINDS):
            for j in range(i + 1, min(i + 4, len(items))):
                if names[j] == "Воспроизведение" and items[j].CurrentControlType == UIA.UIA_ButtonControlTypeId:
                    return names[i], items[j]
    return None


def my_wave() -> Result:
    if not installed():
        return Result.fail("Приложение Яндекс Музыка не установлено.")
    ui = _Ui()
    window = _ready(ui)
    if window is None:
        return Result.fail("Яндекс Музыка не открылась.")
    UIA = ui.UIA
    home = _by_name(ui, window, UIA.UIA_HyperlinkControlTypeId, "Главная")
    if home is not None:
        ui.invoke(home)
        time.sleep(1.0)
    for _ in range(10):
        items = ui.elements(ui.window())
        for i, e in enumerate(items):
            if e.CurrentControlType == UIA.UIA_ListItemControlTypeId and (e.CurrentName or "").startswith("Моя волна"):
                button = next((b for b in items[i + 1:i + 6] if (b.CurrentName or "") == "Воспроизведение"), None)
                if button is not None:
                    ui.invoke(button)
                    _ours_stops()
                    return Result.done("Включаю Мою волну.")
        time.sleep(0.5)
    return Result.fail("Не нашла Мою волну в Яндекс Музыке.")


def register(registry: Registry) -> None:
    registry.register(Tool("music.open", "Открыть приложение Яндекс Музыка", lambda: open_app()))
    registry.register(Tool("music.play", "Найти и включить трек или исполнителя в Яндекс Музыке", play,
                           {"query": Param(str)}))
    registry.register(Tool("music.wave", "Включить Мою волну в Яндекс Музыке", lambda: my_wave()))
