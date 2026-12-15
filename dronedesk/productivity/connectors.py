"""Connectors: the services DroneDesk can use, each with its own state, so one failing never touches another.

Local connectors (reminders, files, documents, memory, the local model, the web) and the Google services (Gmail,
Calendar, Drive, Docs, Sheets: one account, each service switched on separately). A tool names its connector
(`Tool.connector`), and the registry asks `ConnectorManager.reason(name)` before it runs: a disconnected Google Drive
makes Drive tools say so, while reminders and files go on as before.

The enabled/disabled choice is the user's and lives in the settings (`productivity.disabled`). Health ("last success",
"last error") is in memory only.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

log = logging.getLogger("dronedesk.connectors")


class State(Enum):
    CONNECTED = "подключено"
    DISCONNECTED = "не подключено"
    AUTH_REQUIRED = "нужен вход"
    PERMISSION_REQUIRED = "нужно разрешение"
    OFFLINE = "нет сети"
    ERROR = "ошибка"


@dataclass
class Connector:
    name: str  # "google.drive"
    title: str  # "Google Диск"
    operations: tuple[str, ...]  # tool ids it serves
    needs_auth: bool = False
    scopes: tuple[str, ...] = ()
    state: State = State.DISCONNECTED
    enabled: bool = True
    last_ok: float | None = None
    error: str = ""
    probe: Callable[[], tuple[State, str]] | None = None  # () -> (state, error) of the live check

    def line(self) -> str:
        from .. import i18n

        if i18n.en():
            from ..i18n_en import label, translate_sentence

            state = "off" if not self.enabled else _STATE_EN.get(self.state.value, self.state.value)
            error = self.error if not i18n.has_russian(self.error or "") else (
                translate_sentence(self.error) or _ERROR_EN.get(self.error, "error"))
            return f"{label(self.title)}: {state}" + (f" ({error})" if self.error and self.enabled else "")
        state = "выключено" if not self.enabled else self.state.value
        return f"{self.title}: {state}" + (f" ({self.error})" if self.error and self.enabled else "")


_STATE_EN = {"подключено": "connected", "не подключено": "not connected", "нужен вход": "sign-in needed",
             "нужно разрешение": "permission needed", "нет сети": "offline", "ошибка": "error"}
_ERROR_EN = {"Ollama не отвечает": "Ollama doesn't answer"}


GOOGLE_SERVICES = {
    "google.gmail": ("Gmail", ("https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/gmail.compose")),
    "google.calendar": ("Google Календарь", ("https://www.googleapis.com/auth/calendar.events",)),
    "google.drive": ("Google Диск", ("https://www.googleapis.com/auth/drive",)),
    "google.docs": ("Google Документы", ("https://www.googleapis.com/auth/documents",)),
    "google.sheets": ("Google Таблицы", ("https://www.googleapis.com/auth/spreadsheets",)),
}
NAMES = {  # what the user says -> connector
    "gmail": "google.gmail", "почт": "google.gmail", "джимейл": "google.gmail", "гмейл": "google.gmail",
    "календар": "google.calendar", "диск": "google.drive", "drive": "google.drive", "драйв": "google.drive",
    "документ": "google.docs", "docs": "google.docs", "докс": "google.docs", "таблиц": "google.sheets",
    "sheets": "google.sheets", "шитс": "google.sheets", "интернет": "web", "поиск": "web", "памят": "memory",
    "модел": "llm", "нейросет": "llm",
}


def connector_of(words: str) -> str | None:
    lowered = words.lower().replace("ё", "е")
    if "гугл" in lowered or "google" in lowered:
        for stem, name in NAMES.items():
            if name.startswith("google.") and stem in lowered:
                return name
        return "google"
    if re.search(r"\b(?:gmail|джимейл|гмейл)\b", lowered):
        return "google.gmail"  # a name only Google has
    for stem, name in NAMES.items():
        if not name.startswith("google.") and stem in lowered:
            return name
    return None


class ConnectorManager:
    def __init__(self, disabled: set[str] | None = None, clock: Callable[[], float] = time.time,
                 on_change: Callable[[set[str]], None] | None = None) -> None:
        self.clock = clock
        self.items: dict[str, Connector] = {}
        self._disabled = set(disabled or ())
        self.on_change = on_change  # (disabled names) -> save the settings
        self._lock = threading.RLock()

    def add(self, connector: Connector) -> Connector:
        connector.enabled = connector.name not in self._disabled
        self.items[connector.name] = connector
        return connector

    def get(self, name: str) -> Connector | None:
        return self.items.get(name)

    def group(self, name: str) -> list[Connector]:
        """"google" -> every Google service; a full name -> that one."""
        if name in self.items:
            return [self.items[name]]
        return [c for n, c in self.items.items() if n.startswith(name + ".")]

    # ------------------------------------------------------------------ state

    def reason(self, name: str) -> str:
        """"" when the connector can be used now, else why not (for the user)."""
        connector = self.items.get(name)
        if connector is None:
            return "Этот сервис не настроен."
        if not connector.enabled:
            return f"{connector.title} отключён. Скажите «включи {connector.title}», чтобы снова пользоваться."
        if connector.state is State.CONNECTED:
            return ""
        return {
            State.DISCONNECTED: f"{connector.title} не подключён. Подключите аккаунт в меню «Подключения».",
            State.AUTH_REQUIRED: f"Нужно заново войти в аккаунт для сервиса {connector.title}: меню «Подключения».",
            State.PERMISSION_REQUIRED: f"У меня нет разрешения на {connector.title}. Выдайте его в меню «Подключения».",
            State.OFFLINE: "Нет соединения с интернетом.",
            State.ERROR: f"{connector.title} сейчас не работает{': ' + connector.error if connector.error else ''}.",
        }[connector.state]

    def set_state(self, name: str, state: State, error: str = "") -> None:
        with self._lock:
            for connector in self.group(name):
                connector.state = state
                connector.error = error
                if state is State.CONNECTED:
                    connector.last_ok = self.clock()

    def succeeded(self, name: str) -> None:
        self.set_state(name, State.CONNECTED)

    def enable(self, name: str, on: bool) -> list[Connector]:
        changed = self.group(name)
        with self._lock:
            for connector in changed:
                connector.enabled = on
                (self._disabled.discard if on else self._disabled.add)(connector.name)
        if changed and self.on_change is not None:
            self.on_change(set(self._disabled))
        return changed

    def refresh(self) -> None:
        """Runs every connector's live check (on a background thread: it may touch the network)."""
        for connector in list(self.items.values()):
            if connector.probe is None or not connector.enabled:
                continue
            try:
                state, error = connector.probe()
            except Exception as error:  # noqa: BLE001
                state, error = State.ERROR, type(error).__name__
            self.set_state(connector.name, state, error)

    def describe(self, only_connected: bool = False) -> str:
        items = [c for c in self.items.values() if not only_connected or (c.enabled and c.state is State.CONNECTED)]
        if not items:
            return "Подключённых сервисов нет."
        return "; ".join(c.line() for c in items) + "."

    def scopes(self) -> list[str]:
        """The Google scopes of the enabled services: the least that is asked for."""
        wanted = ["openid", "email"]
        for connector in self.items.values():
            if connector.name.startswith("google.") and connector.enabled:
                wanted += [s for s in connector.scopes if s not in wanted]
        return wanted


@dataclass
class Health:
    """A snapshot for the panel."""
    name: str
    title: str
    state: str
    enabled: bool
    last_ok: float | None
    error: str
    operations: list[str] = field(default_factory=list)
