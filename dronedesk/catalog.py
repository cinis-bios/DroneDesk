"""What "открой X" can mean: a user alias, a website, a program, or a folder.

Programs come from Windows itself (Get-StartApps lists every Start-menu entry,
classic and Store apps alike) and are cached, so startup never waits on
PowerShell. Lookup order is fixed: the user's own aliases first, then
built-in sites and programs, then folders, then the discovered program list,
and only last a conservative fuzzy match against program names.
"""

from __future__ import annotations

import difflib
import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from .commands.engine import Target
from .commands.names import candidates
from .commands.normalize import normalize
from .memory import AliasStore

log = logging.getLogger("dronedesk.catalog")

SITES: dict[str, tuple[str, tuple[str, ...]]] = {
    "YouTube": ("https://www.youtube.com", ("ютуб", "ютюб", "youtube", "ютубе")),
    "YouTube Music": ("https://music.youtube.com", ("ютуб музыка", "ютуб музыку", "youtube music")),
    "Google": ("https://www.google.com", ("гугл", "google", "гугол")),
    "Яндекс": ("https://ya.ru", ("яндекс", "yandex")),
    "Яндекс Музыка": ("https://music.yandex.ru", ("яндекс музыка", "яндекс музыку", "яндекс музыке", "яндекс музыки")),
    "ВКонтакте": ("https://vk.com", ("вк", "вконтакте", "контакт", "vk")),
    "GitHub": ("https://github.com", ("гитхаб", "github", "гит хаб")),
    "Википедия": ("https://ru.wikipedia.org", ("википедия", "википедию", "вики", "wikipedia")),
    "Gmail": ("https://mail.google.com", ("почта", "почту", "gmail", "джимейл")),
    "Переводчик": ("https://translate.google.com", ("переводчик", "гугл переводчик", "translate")),
    "Карты": ("https://yandex.ru/maps", ("карты", "яндекс карты")),
    "Кинопоиск": ("https://www.kinopoisk.ru", ("кинопоиск",)),
    "Twitch": ("https://www.twitch.tv", ("твич", "twitch")),
    "Хабр": ("https://habr.com", ("хабр", "habr")),
    "Ozon": ("https://www.ozon.ru", ("озон", "ozon")),
    "Wildberries": ("https://www.wildberries.ru", ("вайлдберриз", "валберис", "wildberries")),
    "Авито": ("https://www.avito.ru", ("авито", "avito")),
}

# Spoken names -> a substring of the Start-menu entry name. Only used when such
# an entry actually exists on this machine.
APP_NAMES: dict[str, tuple[str, ...]] = {
    "telegram": ("телеграм", "телеграмм", "телега", "телегу", "тг", "telegram"),
    "яндекс музыка": ("яндекс музыка", "яндекс музыку", "яндекс музыке", "яндекс музыки", "музыку яндекс"),
    "google chrome": ("хром", "гугл хром", "chrome", "хрома"),
    "microsoft edge": ("эдж", "edge", "майкрософт эдж"),
    "firefox": ("файрфокс", "фаерфокс", "firefox", "мозилла", "мозиллу"),
    "yandex": ("яндекс браузер",),
    "discord": ("дискорд", "discord"),
    "steam": ("стим", "steam"),
    "spotify": ("спотифай", "spotify"),
    "word": ("ворд", "word"),
    "excel": ("эксель", "excel"),
    "powerpoint": ("пауэрпоинт", "повер поинт", "powerpoint"),
    "visual studio code": ("вс код", "визуал студио код", "vs code", "вскод"),
    "obs studio": ("обс", "obs"),
    "zoom": ("зум", "zoom"),
    "whatsapp": ("ватсап", "вотсап", "whatsapp"),
    "vlc": ("влс", "vlc"),
}
BROWSER_ORDER = ("google chrome", "yandex", "firefox", "microsoft edge")

# Programs Windows always has; launched directly rather than via the Start list.
SYSTEM_APPS: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "notepad": ("exe:notepad.exe", "Блокнот", ("блокнот", "notepad")),
    "calc": ("exe:calc.exe", "Калькулятор", ("калькулятор", "calculator")),
    "explorer": ("exe:explorer.exe", "Проводник", ("проводник", "explorer")),
    "taskmgr": ("exe:taskmgr.exe", "Диспетчер задач", ("диспетчер задач", "диспетчер")),
    "paint": ("exe:mspaint.exe", "Paint", ("паинт", "пэйнт", "paint")),
    "control": ("exe:control.exe", "Панель управления", ("панель управления",)),
}
URIS: dict[str, tuple[str, tuple[str, ...]]] = {
    "Параметры Windows": ("ms-settings:", ("настройки", "параметры", "настройки windows", "параметры windows")),
    "Параметры звука": ("ms-settings:sound", ("настройки звука", "параметры звука")),
    "Параметры Bluetooth": ("ms-settings:bluetooth", ("блютуз", "bluetooth", "настройки блютуз")),
    "Параметры сети": ("ms-settings:network", ("настройки сети", "вайфай", "wifi")),
    "Корзина": ("shell:RecycleBinFolder", ("корзина", "корзину")),
    "Этот компьютер": ("shell:MyComputerFolder", ("этот компьютер", "мой компьютер", "компьютер")),
}


def _known_folder(key: str) -> str | None:
    home = Path.home()
    if key == "downloads":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            ) as reg:
                value, _ = winreg.QueryValueEx(reg, "{374DE290-123F-4565-9164-39C4925E467B}")
                return os.path.expandvars(value)
        except OSError:
            return str(home / "Downloads")
    names = {"documents": "Personal", "desktop": "Desktop", "pictures": "My Pictures", "videos": "My Video",
             "music": "My Music"}
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        ) as reg:
            value, _ = winreg.QueryValueEx(reg, names[key])
            return os.path.expandvars(value)
    except (OSError, KeyError):
        fallback = {"documents": "Documents", "desktop": "Desktop", "pictures": "Pictures", "videos": "Videos",
                    "music": "Music"}.get(key)
        return str(home / fallback) if fallback else None


FOLDERS: dict[str, tuple[str, tuple[str, ...]]] = {
    "downloads": ("Загрузки", ("загрузки", "загрузок", "загрузка", "скачанное", "закачки")),
    "documents": ("Документы", ("документы", "документов", "мои документы")),
    "desktop": ("Рабочий стол", ("рабочий стол", "рабочего стола")),
    "pictures": ("Изображения", ("изображения", "картинки", "фото", "фотографии", "фотки")),
    "videos": ("Видео", ("папка видео", "видео папка", "мои видео")),
}


class Catalog:
    """Resolver used by the command engine."""

    def __init__(self, aliases: AliasStore, cache_path: Path, screenshot_dir: Path) -> None:
        self.aliases = aliases
        self.cache_path = cache_path
        self.screenshot_dir = screenshot_dir
        self._apps: list[tuple[str, str]] = []  # (display name, AppID)
        self._index: dict[str, Target] = {}
        self._lock = threading.Lock()
        self._load_cache()
        self._build_index()

    # --------------------------------------------------------- discovery

    def _load_cache(self) -> None:
        try:
            self._apps = [tuple(x) for x in json.loads(self.cache_path.read_text(encoding="utf-8"))]
        except (OSError, json.JSONDecodeError, TypeError):
            self._apps = []

    def refresh_apps(self) -> int:
        """Ask Windows for the Start-menu program list. Blocking (~1-3 s): call off the UI thread."""
        script = (
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
            "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"
        )
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        data = json.loads(out.stdout.decode("utf-8", "replace") or "[]")
        if isinstance(data, dict):
            data = [data]
        apps = [(item["Name"], item["AppID"]) for item in data if item.get("Name") and item.get("AppID")]
        with self._lock:
            self._apps = apps
            self.cache_path.write_text(json.dumps(apps, ensure_ascii=False), encoding="utf-8")
            self._build_index()
        log.info("discovered %d programs", len(apps))
        return len(apps)

    def _find_app(self, needle: str) -> tuple[str, str] | None:
        needle = needle.lower()
        # A whole word: "word" must not open 1Password when Word is not installed.
        hits = [a for a in self._apps if re.search(rf"(?<![^\W\d_]){re.escape(needle)}(?![^\W\d_])", a[0].lower())]
        if not hits:
            return None
        # Prefer the shortest name: "Telegram" over "Telegram Desktop Uninstall".
        hits = [a for a in hits if not any(w in a[0].lower() for w in ("uninstall", "удален", "readme", "help"))] or hits
        return min(hits, key=lambda a: len(a[0]))

    def _build_index(self) -> None:
        index: dict[str, Target] = {}

        def put(names, target):
            for name in names:
                index.setdefault(normalize(name), target)

        # Installed programs first: "яндекс музыка" is the app on this PC when there is one,
        # the website only when there is not (put() keeps the first target for a name).
        for needle, names in APP_NAMES.items():
            app = self._find_app(needle)
            if app:
                put(names, Target("app", app[1], app[0]))
        for label, (url, names) in SITES.items():
            put(names, Target("url", url, label))
        for label, (uri, names) in URIS.items():
            put(names, Target("uri", uri, label))
        for value, label, names in SYSTEM_APPS.values():
            put(names, Target("app", value, label))
        for needle in BROWSER_ORDER:
            app = self._find_app(needle)
            if app:
                put(("браузер", "браузеры", "интернет"), Target("app", app[1], app[0]))
                break
        for key, (label, names) in FOLDERS.items():
            path = _known_folder(key)
            if path:
                put(names, Target("folder", path, label))
        put(("скриншоты", "папку скриншотов", "скриншотов"), Target("folder", str(self.screenshot_dir), "Скриншоты"))
        for name, app_id in self._apps:
            put((name,), Target("app", app_id, name))
        self._index = index

    # ---------------------------------------------------------- Resolver

    def resolve(self, name: str) -> Target | None:
        alias = self.aliases.find(name)
        if alias:
            return Target(alias.kind, alias.value, alias.label)
        for candidate in candidates(name):
            hit = self._index.get(candidate)
            if hit:
                return hit
        # Last resort: a close spelling of a known name ("ютю" -> "ютуб", "телеграма" -> "телеграм").
        # The recogniser often gets a name slightly wrong; this accepts it only when exactly one
        # known name is that close, so a near-miss between two programs is never guessed.
        keys = list(self._index)
        for candidate in candidates(name)[:3]:
            close = difflib.get_close_matches(candidate, keys, n=2, cutoff=0.82)
            if len(close) == 1 or (len(close) == 2 and self._index[close[0]] == self._index[close[1]]):
                return self._index[close[0]]
        return None

    def has_app(self, needle: str) -> bool:
        return self._find_app(needle) is not None

    def has_alias(self, name: str) -> bool:
        return self.aliases.find(name) is not None

    def program_names(self) -> list[str]:
        return [n for n, _ in self._apps]
