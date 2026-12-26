"""Her eyes (docs/V3_PLAN.md, Part C6): what is on the screen, read through Windows UI Automation, locally.

Names, roles and rectangles of the visible controls of the window in front (buttons, fields, menu items, links, tabs),
cut to what the model needs. Nothing leaves the computer and nothing is stored: each read is made for one step and
forgotten. No screenshots: the local model reads text only, so a picture would tell it nothing.

The reading itself is `UiaBackend` (comtypes + UIAutomationCore, already installed); everything else works on a plain
list of `Element`s, so the tests use a fake tree.
"""

from __future__ import annotations

import ctypes
import difflib
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol
from urllib.parse import urlsplit

from .i18n import T

log = logging.getLogger("dronedesk.eyes")

MAX_ELEMENTS = 180  # controls read from one window; a browser page has thousands
MAX_DESCRIBED = 40  # names put into the text for the model

# UI Automation control types (UIAutomationClient.h) and what she calls them
ROLES = {
    50000: ("button", "кнопка", "button"), 50031: ("button", "кнопка", "button"),
    50002: ("checkbox", "флажок", "checkbox"), 50003: ("combobox", "список", "dropdown"),
    50004: ("field", "поле", "field"), 50005: ("link", "ссылка", "link"), 50007: ("item", "пункт списка", "list item"),
    50011: ("menuitem", "пункт меню", "menu item"), 50013: ("radio", "переключатель", "option"),
    50019: ("tab", "вкладка", "tab"), 50024: ("item", "пункт", "tree item"), 50030: ("document", "документ", "document"),
    50015: ("slider", "ползунок", "slider"),
}
WANTED = tuple(ROLES)
VALUE_PROPERTY = 30045  # UIA_ValueValuePropertyId: a browser page's address


@dataclass(frozen=True)
class Element:
    name: str
    role: str  # button | field | link | menuitem | tab | checkbox | combobox | radio | item | document | slider
    rect: tuple[int, int, int, int]  # left, top, right, bottom in screen pixels
    enabled: bool = True
    automation_id: str = ""

    @property
    def center(self) -> tuple[int, int]:
        left, top, right, bottom = self.rect
        return (left + right) // 2, (top + bottom) // 2

    @property
    def visible(self) -> bool:
        left, top, right, bottom = self.rect
        return right - left >= 2 and bottom - top >= 2


@dataclass
class Snapshot:
    title: str
    elements: list[Element] = field(default_factory=list)
    hwnd: int = 0
    taken: float = 0.0
    app: str = ""  # the window's program file, lowercased ("chrome.exe"); "" when it can't be told
    site: str = ""  # in a browser, the site of the page ("chatgpt.com"): only that, never the rest of the address


# Browsers whose page address is read (only its site is kept: screen_words.py names "ChatGPT in Chrome" from it)
BROWSERS = frozenset({"chrome.exe", "msedge.exe", "firefox.exe", "opera.exe", "browser.exe", "brave.exe", "vivaldi.exe"})


def host_of(address: str) -> str:
    """The site of a page's address, nothing else: "https://www.youtube.com/watch?v=…" -> "youtube.com". A browser's own
    pages ("chrome://newtab/"), files and anything that is not a web address give ""."""
    address = (address or "").strip()
    if not address or any(c.isspace() for c in address):
        return ""
    if "://" not in address:
        if re.match(r"[a-z][a-z0-9+.-]*:(?!\d)", address, flags=re.IGNORECASE):
            return ""  # about:blank, mailto:, data:
        address = "https://" + address  # the address bar leaves the scheme out
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").lower().rstrip(".")
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or ("." not in host and host != "localhost"):
        return ""
    for prefix in ("www.", "m."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host


def program_of(hwnd: int) -> str:
    """The program file of a window ("chrome.exe"), lowercased; "" when Windows won't say."""
    try:
        import psutil

        from .tools.winapi import pid_of

        return psutil.Process(pid_of(hwnd)).name().lower()
    except Exception:  # noqa: BLE001 - a protected process, or one that just closed: her answer goes on without it
        return ""


class Backend(Protocol):
    def read(self) -> Snapshot: ...


def role_word(role: str) -> str:
    for _id, (key, ru, en) in ROLES.items():
        if key == role:
            return T(ru, en)
    return role


def _norm(text: str) -> str:
    text = text.lower().replace("ё", "е").replace("&", "")
    return re.sub(r"[^\w\s]+", " ", text).strip()


_ROLE_WORDS = {
    "button": r"кнопк\w*|button",
    "field": r"пол[еяю]\w*|строк\w*|field|box|input",
    "link": r"ссылк\w*|link",
    "menuitem": r"пункт\w*(?: меню)?|меню|menu(?: item)?",
    "tab": r"вкладк\w*|tab",
    "checkbox": r"флаж\w*|галочк\w*|checkbox",
}


def split_role(words: str) -> tuple[str, str]:
    """"кнопку Сохранить" -> ("Сохранить", "button"); "Сохранить" -> ("Сохранить", "")."""
    words = words.strip().strip("«»\"'")
    for role, pattern in _ROLE_WORDS.items():
        m = re.match(rf"(?:{pattern})\s+(.+)$", words, flags=re.IGNORECASE) or re.match(rf"(.+?)\s+(?:{pattern})$", words, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip().strip("«»\"'"), role
    return words, ""


def find(snapshot: Snapshot, words: str, role: str = "") -> Element | None:
    """The control whose name is the one said: exactly, then starting with it, then containing it, then the closest by
    letters (a misheard word). Enabled and visible ones only; a role, when said, narrows it."""
    target = _norm(words)
    if not target:
        return None
    if role:  # "кнопку Файл" when Файл is a menu item: people call most things a button
        return _find_in([e for e in snapshot.elements if e.role == role], target) or _find_in(snapshot.elements, target)
    return _find_in(snapshot.elements, target)


def _find_in(elements: list[Element], target: str) -> Element | None:
    pool = [e for e in elements if e.enabled and e.visible and e.name.strip()]
    for test in (lambda n: n == target, lambda n: n.startswith(target), lambda n: target in n.split() or f" {target}" in f" {n}",
                 lambda n: target in n):
        hits = [e for e in pool if test(_norm(e.name))]
        if hits:
            return min(hits, key=lambda e: (len(e.name), e.rect[1], e.rect[0]))
    names = {_norm(e.name): e for e in pool}
    close = difflib.get_close_matches(target, list(names), n=1, cutoff=0.72)
    return names[close[0]] if close else None


def describe(snapshot: Snapshot, limit: int = MAX_DESCRIBED) -> str:
    """What is on the screen in a few lines: the window, then its controls by kind. For the model that plans clicks;
    she never reads this list out (her answer is screen_words.tell: "Oh, I'm seeing ChatGPT in Chrome...")."""
    if not snapshot.title and not snapshot.elements:
        return T("Не вижу активного окна.", "I can't see an active window.")
    groups: dict[str, list[str]] = {}
    seen: set[tuple[str, str]] = set()
    count = 0
    for e in snapshot.elements:
        name = " ".join(e.name.split())[:60]
        if not name or (e.role, name.lower()) in seen or not e.visible:
            continue
        seen.add((e.role, name.lower()))
        groups.setdefault(e.role, []).append(name)
        count += 1
        if count >= limit:
            break
    titles = {"button": T("Кнопки", "Buttons"), "menuitem": T("Меню", "Menu"), "field": T("Поля", "Fields"),
              "link": T("Ссылки", "Links"), "tab": T("Вкладки", "Tabs"), "checkbox": T("Флажки", "Checkboxes"),
              "combobox": T("Списки", "Dropdowns"), "item": T("Пункты", "Items"), "document": T("Документ", "Document"),
              "radio": T("Переключатели", "Options"), "slider": T("Ползунки", "Sliders")}
    lines = [T(f"Окно: {snapshot.title}.", f"Window: {snapshot.title}.") if snapshot.title else ""]
    for role in ("menuitem", "tab", "button", "field", "link", "checkbox", "combobox", "radio", "item", "document", "slider"):
        names = groups.get(role)
        if names:
            lines.append(f"{titles[role]}: {', '.join(names[:12])}" + (T(f" и ещё {len(names) - 12}", f" and {len(names) - 12} more") if len(names) > 12 else "") + ".")
    if len(lines) == 1:
        lines.append(T("Кнопок и полей с названиями в нём не видно.", "No named buttons or fields are visible in it."))
    return " ".join(line for line in lines if line)


class UiaBackend:
    """The real reading: the foreground window's visible controls through UIAutomationCore (comtypes)."""

    def __init__(self) -> None:
        self._local = threading.local()

    def _uia(self):
        uia = getattr(self._local, "uia", None)
        if uia is None:
            import comtypes
            import comtypes.client

            if threading.current_thread() is not threading.main_thread():
                try:  # once per thread; a worker joins the multithreaded apartment, as UI Automation clients should
                    comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
                except OSError:
                    pass  # this thread already has its apartment
            module = comtypes.client.GetModule("UIAutomationCore.dll")
            uia = comtypes.client.CreateObject(module.CUIAutomation, interface=module.IUIAutomation)
            self._local.uia, self._local.module = uia, module
        return uia, self._local.module

    def read(self) -> Snapshot:
        from .tools.winapi import front_window

        started = time.perf_counter()
        hwnd = front_window()  # never her own chat or bubble: the window the user works in
        if not hwnd:
            return Snapshot("")
        uia, m = self._uia()
        root = uia.ElementFromHandle(hwnd)
        title = (root.CurrentName or "").strip()
        cache = uia.CreateCacheRequest()
        for prop in (m.UIA_NamePropertyId, m.UIA_ControlTypePropertyId, m.UIA_BoundingRectanglePropertyId,
                     m.UIA_IsEnabledPropertyId, m.UIA_AutomationIdPropertyId):
            cache.AddProperty(prop)
        onscreen = uia.CreatePropertyCondition(m.UIA_IsOffscreenPropertyId, False)
        kinds = [uia.CreatePropertyCondition(m.UIA_ControlTypePropertyId, kind) for kind in WANTED]
        any_kind = kinds[0]
        for kind in kinds[1:]:
            any_kind = uia.CreateOrCondition(any_kind, kind)
        found = root.FindAllBuildCache(m.TreeScope_Descendants, uia.CreateAndCondition(onscreen, any_kind), cache)
        app = program_of(hwnd)
        site = ""
        elements: list[Element] = []
        for i in range(min(found.Length, MAX_ELEMENTS)):
            item = found.GetElement(i)
            try:
                kind = int(item.CachedControlType)
                box = item.CachedBoundingRectangle
                elements.append(Element((item.CachedName or "").strip(), ROLES.get(kind, ("", "", ""))[0] or "other",
                                        (int(box.left), int(box.top), int(box.right), int(box.bottom)),
                                        bool(item.CachedIsEnabled), (item.CachedAutomationId or "")[:80]))
                if kind == 50030 and not site and app in BROWSERS:  # the page: its address says which site it is
                    site = host_of(str(item.GetCurrentPropertyValue(VALUE_PROPERTY) or "")) or "-"
            except Exception:  # noqa: BLE001 - one odd control must not lose the rest
                continue
        log.info("screen read: %d controls in %.0f ms", len(elements), (time.perf_counter() - started) * 1000)
        return Snapshot(title, elements, int(hwnd), time.time(), app, "" if site == "-" else site)


class Eyes:
    """One read at a time, made for the step that asks and then forgotten (nothing is kept between steps)."""

    def __init__(self, backend: Backend | None = None) -> None:
        self.backend = backend or UiaBackend()

    def look(self) -> Snapshot:
        try:
            return self.backend.read()
        except Exception:  # noqa: BLE001 - UI Automation refused (a protected window): she says she can't see it
            log.exception("UI Automation read failed")
            return Snapshot("")

