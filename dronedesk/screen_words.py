"""What she says when asked what is on the screen (docs/V3_PLAN.md, Part C): one plain sentence in her voice, made
from the window's program, its title and, in a browser, the page's site: "Oh, I'm seeing ChatGPT in Chrome, with the
chat called “Write Recommendation Letters” open."

Nothing in it is guessed: every name is read from the window itself (eyes.Snapshot). The list of the window's buttons
and fields (eyes.describe) is still made, for the model that plans clicks, but she never reads it out: the user asked
for this on 2026-12-25 ("I don't need those buzzwords").

English names of what the user has in Russian ("Загрузки") stay Russian, inside “…”: i18n.localize keeps such a
sentence as it is.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from . import i18n

if TYPE_CHECKING:
    from .eyes import Snapshot

MAX_NAME = 60  # letters of a page or file name said; a long one is cut at a word


@dataclass(frozen=True)
class App:
    en: str
    kind: str = "app"  # browser | folder | editor | code | player | app
    signs: tuple[str, ...] = ()  # how its windows sign their titles ("Google Chrome"): dropped from the page's name
    ru: str = ""  # its Russian name when it has one ("Блокнот"); "" = the English one
    ru_in: str = ""  # the same after "в" ("в Яндекс Браузере"); "" = unchanged ("в Chrome")

    def name(self) -> str:
        return (self.ru or self.en) if not i18n.en() else self.en

    def name_in(self) -> str:
        return (self.ru_in or self.ru or self.en) if not i18n.en() else self.en


APPS = {
    "chrome.exe": App("Chrome", "browser", ("Google Chrome",)),
    "msedge.exe": App("Edge", "browser", ("Microsoft Edge",)),
    "firefox.exe": App("Firefox", "browser", ("Mozilla Firefox", "Firefox")),
    "opera.exe": App("Opera", "browser", ("Opera",)),
    "browser.exe": App("Yandex Browser", "browser", ("Яндекс Браузер", "Yandex Browser", "Yandex"), "Яндекс Браузер",
                       "Яндекс Браузере"),
    "brave.exe": App("Brave", "browser", ("Brave",)),
    "vivaldi.exe": App("Vivaldi", "browser", ("Vivaldi",)),
    "explorer.exe": App("File Explorer", "folder", ("File Explorer", "Проводник"), "Проводник"),
    "notepad.exe": App("Notepad", "editor", ("Notepad", "Блокнот"), "Блокнот"),
    "winword.exe": App("Word", "editor", ("Word", "Microsoft Word")),
    "excel.exe": App("Excel", "editor", ("Excel", "Microsoft Excel")),
    "powerpnt.exe": App("PowerPoint", "editor", ("PowerPoint", "Microsoft PowerPoint")),
    "mspaint.exe": App("Paint", "editor", ("Paint",)),
    "acrord32.exe": App("Acrobat Reader", "editor", ("Adobe Acrobat Reader", "Adobe Acrobat Reader (64-bit)", "Adobe Acrobat Reader DC")),
    "acrobat.exe": App("Acrobat", "editor", ("Adobe Acrobat", "Adobe Acrobat Reader", "Adobe Acrobat Reader (64-bit)", "Adobe Acrobat Pro")),
    "photoshop.exe": App("Photoshop", "editor", ("Adobe Photoshop",)),
    "code.exe": App("VS Code", "code", ("Visual Studio Code",)),
    "telegram.exe": App("Telegram", "app", ("Telegram",)),
    "discord.exe": App("Discord", "app", ("Discord",)),
    "whatsapp.exe": App("WhatsApp", "app", ("WhatsApp",)),
    "steam.exe": App("Steam", "app", ("Steam",)),
    "obs64.exe": App("OBS", "app", ("OBS",)),
    "claude.exe": App("Claude", "app", ("Claude",)),
    "taskmgr.exe": App("Task Manager", "app", ("Task Manager", "Диспетчер задач"), "Диспетчер задач"),
    "windowsterminal.exe": App("Windows Terminal", "app", ("Windows Terminal", "Терминал"), "Терминал"),
    "spotify.exe": App("Spotify", "player", ("Spotify", "Spotify Premium", "Spotify Free")),
    "vlc.exe": App("VLC", "player", ("VLC media player", "Медиапроигрыватель VLC")),
}


@dataclass(frozen=True)
class Site:
    en: str
    kind: str  # chat | search | doc | sheet | slides | mail | video | music | page
    hosts: tuple[str, ...]
    signs: tuple[str, ...] = ()  # how its pages sign their titles ("YouTube")
    search: tuple[str, ...] = ()  # how its search results sign them ("Google Search"); "Яндекс:" = a part starting so
    ru: str = ""
    ru_in: str = ""

    def name(self) -> str:
        return (self.ru or self.en) if not i18n.en() else self.en

    def name_in(self) -> str:
        return (self.ru_in or self.ru or self.en) if not i18n.en() else self.en


SITES = (
    Site("ChatGPT", "chat", ("chatgpt.com", "chat.openai.com"), ("ChatGPT",)),
    Site("Claude", "chat", ("claude.ai",), ("Claude",)),
    Site("Gemini", "chat", ("gemini.google.com",), ("Gemini", "Google Gemini")),
    Site("Copilot", "chat", ("copilot.microsoft.com",), ("Microsoft Copilot", "Copilot")),
    Site("DeepSeek", "chat", ("chat.deepseek.com", "deepseek.com"), ("DeepSeek",)),
    Site("Perplexity", "chat", ("perplexity.ai",), ("Perplexity",)),
    Site("Grok", "chat", ("grok.com",), ("Grok",)),
    Site("YouTube Music", "music", ("music.youtube.com",), ("YouTube Music",)),
    Site("YouTube", "video", ("youtube.com",), ("YouTube",)),
    Site("Twitch", "video", ("twitch.tv",), ("Twitch",)),
    Site("Netflix", "video", ("netflix.com",), ("Netflix",)),
    Site("Kinopoisk", "video", ("kinopoisk.ru",), ("Кинопоиск",), ru="Кинопоиск", ru_in="Кинопоиске"),
    Site("Spotify", "music", ("open.spotify.com",), ("Spotify",)),
    Site("SoundCloud", "music", ("soundcloud.com",), ("SoundCloud",)),
    Site("Yandex Music", "music", ("music.yandex.ru", "music.yandex.com"), ("Яндекс Музыка", "Яндекс.Музыка", "Yandex Music"),
         ru="Яндекс Музыка", ru_in="Яндекс Музыке"),
    Site("Gmail", "mail", ("mail.google.com",), ("Gmail",)),
    Site("Outlook", "mail", ("outlook.live.com", "outlook.office.com", "outlook.office365.com"), ("Outlook",)),
    Site("Google Docs", "doc", ("docs.google.com",), ("Google Docs", "Google Документы")),
    Site("Google Sheets", "sheet", ("docs.google.com",), ("Google Sheets", "Google Таблицы")),
    Site("Google Slides", "slides", ("docs.google.com",), ("Google Slides", "Google Презентации")),
    Site("Google Drive", "page", ("drive.google.com",), ("Google Drive", "Google Диск")),
    Site("Google Translate", "page", ("translate.google.com",), ("Google Translate", "Google Переводчик")),
    Site("Google", "page", ("google.com", "google.ru", "google.co.uz", "google.uz", "google.kz"), ("Google",),
         ("Google Search", "Поиск в Google")),
    Site("Yandex", "page", ("ya.ru", "yandex.ru", "yandex.uz", "yandex.kz", "yandex.com"), ("Яндекс", "Yandex"),
         ("Яндекс:", "Yandex:"), ru="Яндекс", ru_in="Яндексе"),
    Site("Telegram", "page", ("web.telegram.org",), ("Telegram", "Telegram Web")),
    Site("WhatsApp", "page", ("web.whatsapp.com",), ("WhatsApp",)),
    Site("VK", "page", ("vk.com", "vk.ru"), ("ВКонтакте", "VK"), ru="ВКонтакте"),
    Site("Instagram", "page", ("instagram.com",), ("Instagram",)),
    Site("X", "page", ("x.com", "twitter.com"), ("X", "Twitter")),
    Site("Reddit", "page", ("reddit.com",), ("Reddit",)),
    Site("GitHub", "page", ("github.com",), ("GitHub",)),
    Site("Wikipedia", "page", ("wikipedia.org",), ("Wikipedia", "Википедия"), ru="Википедия", ru_in="Википедии"),
)

_SEPARATOR = re.compile(r"\s+[-—–|·/]\s+")
_INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\ufeff]")
_COUNT = re.compile(r"^\(\d+\+?\)\s*|\s*\(\d+\+?\)$")  # "(3) Cooking pasta", "Inbox (3)": unread and new counts
_MORE = re.compile(r"\s+(?:and \d+ more (?:pages?|tabs?)|и ещ[её] \d+ (?:страниц\w*|вкладк\w*))$", re.IGNORECASE)
_EMAIL = re.compile(r"^\S+@\S+\.\w+$")
_MODES = {"compatibility mode", "режим совместимости", "режим ограниченной функциональности", "read-only",
          "только для чтения", "protected view", "защищенный просмотр", "защищённый просмотр"}
_PROFILE = re.compile(r"^(?:personal|work|личный|рабочий|(?:profile|профиль|person|пользователь) \d+)$", re.IGNORECASE)
_NEW_TAB = {"new tab", "новая вкладка", "start page", "начальная страница"}
_UNTITLED = {"untitled", "безымянный", "без имени", "без названия"}
_DESKTOP = {"", "program manager"}


def _key(text: str) -> str:
    return re.sub(r"[^\w]+", "", text.lower().replace("ё", "е"))


def _parts(title: str) -> list[str]:
    """The title's pieces, each without its counts: "(3) Cooking pasta - YouTube" -> ["Cooking pasta", "YouTube"]."""
    out = []
    for part in _SEPARATOR.split(title):
        part = _MORE.sub("", part.strip())
        while True:
            shorter = _COUNT.sub("", part).strip()
            if shorter == part:
                break
            part = shorter
        if part:
            out.append(part)
    return out


def _clean(text: str) -> str:
    text = text.strip()
    if len(text) > MAX_NAME:
        text = text[:MAX_NAME].rsplit(" ", 1)[0].rstrip(" ,.;:-—–|") + "…"
    return text


def _join(parts: list[str]) -> str:
    return _clean(" - ".join(p for p in parts if p and not _EMAIL.match(p) and p.lower() not in _MODES))


def _site_by_host(host: str, parts: list[str]) -> Site | None:
    found: list[tuple[int, int, Site]] = []
    for site in SITES:
        for h in site.hosts:
            if host == h or host.endswith("." + h):
                found.append((1 if _sign_at(parts, site) is not None else 0, len(h), site))
    if not found:
        return None
    return max(found, key=lambda item: (item[0], item[1]))[2]


def _sign_at(parts: list[str], site: Site) -> tuple[int, bool] | None:
    """Where the site signs the title, from the end: (index, a search result?)."""
    for i in range(len(parts) - 1, -1, -1):
        part = parts[i]
        for sign in site.search:
            if (sign.endswith(":") and part.lower().startswith(sign.lower())) or part.lower() == sign.lower():
                return i, True
        if any(part.lower() == sign.lower() for sign in site.signs):
            return i, False
    return None


def _brand(host: str, parts: list[str]) -> tuple[str, int] | None:
    """A site we don't know that signs its titles with its own name ("Stack Overflow" on stackoverflow.com)."""
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in ("co", "com", "org", "net", "ac", "edu", "gov") and len(labels[-1]) == 2:
        main = labels[-3]
    else:
        main = labels[-2] if len(labels) >= 2 else labels[0]
    for i in range(len(parts) - 1, -1, -1):
        if len(main) >= 3 and _key(parts[i]) == _key(main):
            return parts[i], i
    return None


def _q(text: str) -> str:
    """A name inside her sentence: «...» in Russian, “...” in English."""
    return f"“{text}”" if i18n.en() else f"«{text}»"


def tell(snapshot: Snapshot, pick: Callable[[list[str]], str] | None = None) -> str:
    """Her answer to "what's on the screen?": one or two short sentences, in the language she speaks."""
    choose = pick or random.choice

    def say(ru: list[str], en: list[str]) -> str:
        return choose(en if i18n.en() else ru)

    raw = " ".join(_INVISIBLE.sub("", snapshot.title or "").split())
    app = APPS.get((snapshot.app or "").lower())
    if not raw and not snapshot.elements and app is None:
        return i18n.T("Не вижу активного окна.", "I can't see an active window.")
    if app is not None and app.kind == "folder" and raw.lower() in _DESKTOP:
        return say(["Тут просто рабочий стол, поверх ничего не открыто.", "Сейчас только рабочий стол."],
                   ["Just your desktop, nothing open on top.", "Only the desktop right now."])
    unsaved = raw.startswith(("*", "● ", "• "))
    raw = raw.lstrip("*●• ").strip()
    if app is None:
        if not raw:
            return i18n.T("Впереди какое-то окно, но без названия.", "There's a window in front, but it has no name.")
        title = _clean(raw)
        return say([f"О, вижу окно {_q(title)}.", f"Похоже, это окно {_q(title)}."],
                   [f"Oh, I'm seeing the {_q(title)} window.", f"Looks like the {_q(title)} window."])

    parts = _parts(raw)
    for i in range(len(parts) - 1, -1, -1):  # the program's own signature, from the end
        if any(_key(parts[i]) == _key(sign) for sign in app.signs):
            del parts[i]
            break
    if app.kind == "browser" and len(parts) >= 2 and _PROFILE.match(parts[-1]):
        del parts[-1]  # Edge: "Page - Personal - Microsoft Edge"
    name, name_in = app.name(), app.name_in()

    if app.kind == "browser":
        return _browser(snapshot.site, parts, name, name_in, say)
    page = _join(parts)
    if app.kind == "player" or not page:
        return say([f"О, вижу {name}.", f"Похоже, это {name}.", f"Так, тут {name}."],
                   [f"Oh, I'm seeing {name}.", f"Looks like {name}.", f"That's {name}."])
    if app.kind == "folder":
        return say([f"О, вижу {name}, папка {_q(page)}.", f"Похоже, это {name}, открыта папка {_q(page)}."],
                   [f"Oh, I'm seeing {name}, in the {_q(page)} folder.", f"Looks like {name}, open on the {_q(page)} folder."])
    not_saved = i18n.T(" Изменения ещё не сохранены.", " It isn't saved yet.") if unsaved else ""
    if app.kind == "code":
        file, project = _clean(parts[0]), (_clean(parts[-1]) if len(parts) >= 2 else "")
        if project:
            return say([f"О, вижу {name}, открыт {_q(file)} в проекте {_q(project)}."],
                       [f"Oh, I'm seeing {name}, with {_q(file)} open in the {_q(project)} project."]) + not_saved
        return say([f"О, вижу {name}, открыт {_q(file)}."], [f"Oh, I'm seeing {name}, with {_q(file)} open."]) + not_saved
    if app.kind == "editor" and page.lower() in _UNTITLED:
        return say([f"О, вижу {name}, там новый файл без названия."],
                   [f"Oh, I'm seeing {name}, with a new untitled file."]) + not_saved
    if app.kind == "editor":
        return say([f"О, вижу {name}, открыт файл {_q(page)}.", f"Похоже, это {name}, файл {_q(page)}."],
                   [f"Oh, I'm seeing {name}, with {_q(page)} open.", f"Looks like {name}, with {_q(page)} open."]) + not_saved
    return say([f"О, вижу {name}: {_q(page)}."], [f"Oh, I'm seeing {name}, on {_q(page)}."])


def _browser(host: str, parts: list[str], app: str, app_in: str, say) -> str:
    site: Site | None = _site_by_host(host, parts) if host else None
    if site is None and not host and parts:  # the address could not be read: a site that signs its titles still shows
        site = next((s for s in SITES if _sign_at(parts[-1:], s) is not None), None)
    searched = False
    if site is not None:
        signed = _sign_at(parts, site)
        if signed is not None:
            index, searched = signed
            parts = parts[:index]
        name, name_in = site.name(), site.name_in()
    elif host:
        brand = _brand(host, parts)
        if brand is not None:
            name, index = brand
            parts = parts[:index] + parts[index + 1:]
        else:
            name = host if not i18n.has_russian(host) or not i18n.en() else _q(host)
        name_in = name
    else:
        page = _join(parts)
        if not page:
            return say([f"О, вижу {app}."], [f"Oh, I'm seeing {app}."])
        if page.lower() in _NEW_TAB:
            return say([f"О, вижу {app}, там пустая новая вкладка.", f"Похоже, это {app} с пустой новой вкладкой."],
                       [f"Oh, I'm seeing {app}, on an empty new tab.", f"Looks like {app}, with just a new tab open."])
        return say([f"О, вижу {app}, открыто {_q(page)}.", f"Похоже, это {app}: {_q(page)}."],
                   [f"Oh, I'm seeing {app}, on {_q(page)}.", f"Looks like {app}, on {_q(page)}."])

    kind = site.kind if site is not None else "page"
    page = _join(parts) if kind != "music" else ""
    if searched and page:
        return say([f"О, вижу поиск в {name_in} по запросу {_q(page)}.", f"Похоже, это поиск в {name_in}: {_q(page)}."],
                   [f"Oh, I'm seeing a {name} search for {_q(page)} in {app}.", f"Looks like a {name} search for {_q(page)}."])
    if not page:
        return say([f"О, вижу {name} в {app_in}.", f"Похоже, это {name} в {app_in}.", f"Так, тут {name} в {app_in}."],
                   [f"Oh, I'm seeing {name} in {app}.", f"Looks like {name}, open in {app}.", f"That's {name} in {app}."])
    if kind == "chat":
        return say([f"О, вижу {name} в {app_in}, открыт чат {_q(page)}.", f"Похоже, это {name} в {app_in}. Открыт чат {_q(page)}.",
                    f"Так, тут {name} в {app_in}, чат {_q(page)}."],
                   [f"Oh, I'm seeing {name} in {app}, with the chat called {_q(page)} open.",
                    f"Looks like {name} in {app}. The open chat is called {_q(page)}.",
                    f"That's {name} in {app}, on the chat called {_q(page)}."])
    if kind in ("doc", "sheet", "slides"):
        noun = {"doc": "document", "sheet": "spreadsheet", "slides": "presentation"}[kind]
        opened = {"doc": "открыт документ", "sheet": "открыта таблица", "slides": "открыта презентация"}[kind]
        return say([f"О, вижу {name} в {app_in}, {opened} {_q(page)}.", f"Похоже, это {name} в {app_in}: {opened} {_q(page)}."],
                   [f"Oh, I'm seeing {name} in {app}, with the {noun} {_q(page)} open.",
                    f"Looks like {name} in {app}. The {noun} {_q(page)} is open."])
    return say([f"О, вижу {name} в {app_in}: {_q(page)}.", f"Похоже, это {name} в {app_in}, страница {_q(page)}.",
                f"Так, тут {name} в {app_in}, открыто {_q(page)}."],
               [f"Oh, I'm seeing {name} in {app}, on {_q(page)}.", f"Looks like {name} in {app}, on {_q(page)}.",
                f"That's {name} in {app}, open on {_q(page)}."])
