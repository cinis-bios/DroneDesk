"""Assembles the productivity layer: the store, reminders, files, memory, connectors and (when configured) Google.

`build(...)` is called once by the application; tests call it with `data=None` for an in-memory store and their own
folders. Nothing here touches the network: Google is only set up, and its connection state is checked later on a
background thread (`refresh_connectors`).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .connectors import GOOGLE_SERVICES, Connector, ConnectorManager, State
from .context import Context
from .credentials import default_vault
from .files import FileManager, known_folder
from .memory import ProjectMemory
from .reminders import ReminderBook
from .store import Store

log = logging.getLogger("dronedesk.productivity")

LOCAL = {
    "reminders": ("Напоминания", ("reminder.add", "reminder.list", "reminder.cancel")),
    "files": ("Файлы на компьютере", ("files.find", "files.open")),
    "documents": ("Документы Office и PDF", ("docs.read", "docs.new_word", "docs.summarize")),
    "memory": ("Память", ("memory.project", "memory.list")),
    "web": ("Интернет", ("web.search", "web.read")),
    "llm": ("Локальная модель", ("docs.summarize", "web.summarize")),
}


@dataclass
class Bundle:
    store: Store
    reminders: ReminderBook
    files: FileManager
    memory: ProjectMemory
    connectors: ConnectorManager
    context: Context
    auth: object | None = None  # google_auth.GoogleAuth
    google: object | None = None  # tools.google_tools.GoogleSuite


def build(settings, data: Path | None, clock: Callable[[], float] = time.time, roots: dict[str, Path] | None = None,
          vault=None, opener=None, save_settings: Callable[[], None] | None = None, llm_check: Callable[[], str] | None = None) -> Bundle:
    p = settings.productivity
    store = Store(data / "productivity.db" if data is not None else None)
    reminders = ReminderBook(store, clock, p.timezone or None, p.missed)
    memory = ProjectMemory(store, lambda: settings.memory_enabled, clock)
    files = FileManager(p.folders, memory.project_paths, opener=opener, roots=roots, clock=clock)

    def on_change(disabled: set[str]) -> None:
        p.disabled = sorted(disabled)
        if save_settings is not None:
            save_settings()

    connectors = ConnectorManager(set(p.disabled), clock, on_change)
    for name, (title, operations) in LOCAL.items():
        connectors.add(Connector(name, title, operations, state=State.CONNECTED))
    if llm_check is not None:
        connectors.get("llm").probe = lambda: (State.CONNECTED, "") if llm_check() == "ready" else (State.ERROR, "Ollama не отвечает")
    bundle = Bundle(store, reminders, files, memory, connectors, Context(clock))

    from .google_auth import GoogleAuth

    vault = vault if vault is not None else default_vault()
    auth = GoogleAuth(lambda: p.google_client_file, vault, clock=clock)
    bundle.auth = auth
    for name, (title, scopes) in GOOGLE_SERVICES.items():
        connectors.add(Connector(name, title, (), needs_auth=True, scopes=scopes))  # operations filled in by build_registry
    _google_states(bundle)
    return bundle


def _google_states(bundle: Bundle) -> None:
    """Connected, or what is missing, judged from what is stored (no network)."""
    auth, connectors = bundle.auth, bundle.connectors
    account = auth.account() if auth is not None else None
    for name, (_title, scopes) in GOOGLE_SERVICES.items():
        if account is None:
            connectors.set_state(name, State.DISCONNECTED)
        elif not all(s in account["scopes"] for s in scopes):
            connectors.set_state(name, State.PERMISSION_REQUIRED)
        else:
            connectors.set_state(name, State.CONNECTED)


def google_suite(bundle: Bundle, settings, downloads: Callable[[], Path] | None = None):
    """The Google tools' services (no network until a tool runs)."""
    from ..tools.google_tools import GoogleSuite, draft_with_model
    from .google_api import Calendar, Docs, Drive, Gmail, GoogleApi, Sheets

    api = GoogleApi(bundle.auth, bundle.connectors)  # type: ignore[arg-type]
    book = bundle.reminders
    suite = GoogleSuite(Gmail(api), Calendar(api, book.zone, settings.productivity.timezone), Drive(api), Docs(api), Sheets(api),
                        bundle.context, downloads or (lambda: known_folder("downloads")), book.local, book.epoch, book.clock,
                        drafter=draft_with_model(settings.ai.url, settings.ai.model),
                        llm={"url": settings.ai.url, "model": settings.ai.model})
    bundle.google = suite
    return suite


def connect_google(bundle: Bundle) -> str:
    """Sign in with the scopes of the enabled Google services. Blocking (browser round trip): call off the UI thread.
    Returns what to say."""
    from .google_auth import AuthError

    try:
        account = bundle.auth.sign_in(bundle.connectors.scopes())  # type: ignore[union-attr]
    except AuthError as error:
        return str(error)
    _google_states(bundle)
    granted = [c.title for c in bundle.connectors.group("google") if c.state is State.CONNECTED]
    return f"Аккаунт {account.get('email') or 'Google'} подключён: {', '.join(granted) or 'ни одного сервиса'}."


def disconnect_google(bundle: Bundle) -> str:
    had = bundle.auth.sign_out()  # type: ignore[union-attr]
    _google_states(bundle)
    return "Аккаунт Google отключён, доступ отозван." if had else "Аккаунт Google не был подключён."
