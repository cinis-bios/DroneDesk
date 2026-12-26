"""Her answer to "what's on the screen?" (dronedesk/screen_words.py): one plain sentence built from the window's program,
title and site, never the list of buttons and links (the user, 2026-12-25: "I don't need those buzzwords. Something
like: Oh, I'm seeing the ChatGPT window with the open chat called ...")."""

from __future__ import annotations

import random

import pytest

from dronedesk import i18n
from dronedesk.characters import BY_ID
from dronedesk.eyes import Element, Eyes, Snapshot, host_of
from dronedesk.reactions import Reactions
from dronedesk.screen_words import MAX_NAME, tell
from dronedesk.tools import screen
from dronedesk.tools.base import Registry

CONTROLS = [Element("Skip to content", "link", (0, 0, 80, 20)), Element("Plugins", "link", (0, 30, 80, 50)),
            Element("Pinned chatAli uni", "item", (0, 60, 80, 80)), Element("Send", "button", (300, 300, 340, 320)),
            Element("Write Recommendation Letters", "document", (100, 0, 900, 700))]
CHAT = Snapshot("Write Recommendation Letters - Google Chrome", CONTROLS, 7, 0.0, "chrome.exe", "chatgpt.com")
LIST_WORDS = ("Window:", "Links:", "Items:", "Buttons:", "Document:", "Окно:", "Ссылки:", "Пункты:", "Кнопки:")


def first(options):
    return options[0]


def every(snapshot: Snapshot) -> list[str]:
    """Each way she can put it (the variants are chosen at random)."""
    out, n = [], 0
    while True:
        said = tell(snapshot, pick=lambda options: options[min(n, len(options) - 1)])
        if said in out:
            return out
        out.append(said)
        n += 1


def english():
    i18n.set_language("en", "auto")


# ---------------------------------------------------------------- the user's own case

def test_the_chatgpt_window_is_said_the_way_the_user_asked():
    english()
    assert tell(CHAT, pick=first) == ("Oh, I'm seeing ChatGPT in Chrome, with the chat called “Write Recommendation Letters” "
                                      "open.")
    for said in every(CHAT):
        assert "ChatGPT" in said and "Chrome" in said and "“Write Recommendation Letters”" in said
        assert not any(word in said for word in LIST_WORDS) and "Ali uni" not in said and "Again" not in said


def test_the_same_in_russian():
    assert tell(CHAT, pick=first) == "О, вижу ChatGPT в Chrome, открыт чат «Write Recommendation Letters»."
    for said in every(CHAT):
        assert "ChatGPT" in said and "«Write Recommendation Letters»" in said and not any(w in said for w in LIST_WORDS)


def test_she_varies_how_she_puts_it():
    english()
    assert len(every(CHAT)) == 3
    assert len({tell(CHAT, pick=random.Random(seed).choice) for seed in range(30)}) == 3


def test_the_chatgpt_start_page_has_no_chat_name():
    english()
    start = Snapshot("ChatGPT - Google Chrome", CONTROLS, app="chrome.exe", site="chatgpt.com")
    assert tell(start, pick=first) == "Oh, I'm seeing ChatGPT in Chrome."


# ---------------------------------------------------------------- sites

@pytest.mark.parametrize("title, app, site, wanted, unwanted", [
    ("(3) Cooking pasta at home - YouTube - Google Chrome", "chrome.exe", "youtube.com",
     ("YouTube", "“Cooking pasta at home”"), ("(3)",)),
    ("cats - Google Search - Google Chrome", "chrome.exe", "google.com", ("Google search for “cats”",), ("Google Search",)),
    ("котики - Поиск в Google - Google Chrome", "chrome.exe", "google.com", ("Google search for “котики”",), ("Поиск в",)),
    ("котики — Яндекс: нашлось 5 млн результатов - Google Chrome", "chrome.exe", "ya.ru", ("Yandex search for “котики”",),
     ("нашлось",)),
    ("Inbox (3) - someone@example.com - Gmail - Personal - Microsoft\u200b Edge", "msedge.exe", "mail.google.com",
     ("Gmail", "Edge", "“Inbox”"), ("@", "Personal", "(3)", "Microsoft")),
    ("Budget 2027 - Google Sheets - Google Chrome", "chrome.exe", "docs.google.com",
     ("Google Sheets", "spreadsheet “Budget 2027”"), ()),
    ("Plan - Google Docs - Google Chrome", "chrome.exe", "docs.google.com", ("Google Docs", "document “Plan”"), ()),
    ("DroneDesk — your desktop drone - Google Chrome", "chrome.exe", "dronedesk.one",
     ("DroneDesk in Chrome", "“your desktop drone”"), ("dronedesk.one",)),
    ("Some page title - Google Chrome", "chrome.exe", "example.org", ("example.org in Chrome", "“Some page title”"), ()),
    ("Новая вкладка - Google Chrome", "chrome.exe", "", ("new tab",), ("Новая",)),
    ("Lo-fi beats - YouTube - Mozilla Firefox", "firefox.exe", "", ("YouTube in Firefox", "“Lo-fi beats”"), ()),
    ("Song name - YouTube Music - Google Chrome", "chrome.exe", "music.youtube.com", ("YouTube Music",), ("Song name",)),
])
def test_sites_are_named_and_their_pages_said_plainly(title, app, site, wanted, unwanted):
    english()
    snapshot = Snapshot(title, CONTROLS, app=app, site=site)
    for said in every(snapshot):
        assert all(w in said for w in wanted), said
        assert not any(u in said for u in unwanted), said
        assert said.count(".") <= 3 and len(said) < 160


def test_music_is_never_read_out():
    english()
    for snapshot in (Snapshot("Artist - Song", CONTROLS, app="spotify.exe"),
                     Snapshot("Song name - YouTube Music - Google Chrome", CONTROLS, app="chrome.exe", site="music.youtube.com")):
        assert all("Song" not in said for said in every(snapshot))


# ---------------------------------------------------------------- programs

@pytest.mark.parametrize("title, app, ru, en", [
    ("*Безымянный — Блокнот", "notepad.exe", "О, вижу Блокнот, там новый файл без названия. Изменения ещё не сохранены.",
     "Oh, I'm seeing Notepad, with a new untitled file. It isn't saved yet."),
    ("заметки.txt - Блокнот", "notepad.exe", "О, вижу Блокнот, открыт файл «заметки.txt».",
     "Oh, I'm seeing Notepad, with “заметки.txt” open."),
    ("Отчёт - Word", "winword.exe", "О, вижу Word, открыт файл «Отчёт».", "Oh, I'm seeing Word, with “Отчёт” open."),
    ("Загрузки и ещё 2 вкладки - Проводник", "explorer.exe", "О, вижу Проводник, папка «Загрузки».",
     "Oh, I'm seeing File Explorer, in the “Загрузки” folder."),
    ("Program Manager", "explorer.exe", "Тут просто рабочий стол, поверх ничего не открыто.",
     "Just your desktop, nothing open on top."),
    ("● app.py - dronedesk - Visual Studio Code", "code.exe",
     "О, вижу VS Code, открыт «app.py» в проекте «dronedesk». Изменения ещё не сохранены.",
     "Oh, I'm seeing VS Code, with “app.py” open in the “dronedesk” project. It isn't saved yet."),
    ("Telegram (5)", "telegram.exe", "О, вижу Telegram.", "Oh, I'm seeing Telegram."),
    ("Калькулятор", "applicationframehost.exe", "О, вижу окно «Калькулятор».", "Oh, I'm seeing the “Калькулятор” window."),
    ("", "unknown.exe", "Впереди какое-то окно, но без названия.", "There's a window in front, but it has no name."),
])
def test_programs_in_both_languages(title, app, ru, en):
    snapshot = Snapshot(title, CONTROLS, app=app)
    assert tell(snapshot, pick=first) == ru
    english()
    assert tell(snapshot, pick=first) == en


def test_nothing_in_front():
    assert tell(Snapshot("")) == "Не вижу активного окна."
    english()
    assert tell(Snapshot("")) == "I can't see an active window."


def test_a_long_name_is_cut_at_a_word():
    english()
    long_title = "A very long chat name that goes on and on about recommendation letters for three universities"
    said = tell(Snapshot(f"{long_title} - Google Chrome", CONTROLS, app="chrome.exe", site="chatgpt.com"), pick=first)
    name = said.split("“")[1].split("”")[0]
    assert name.endswith("…") and len(name) <= MAX_NAME + 1 and long_title.startswith(name[:-1])


# ---------------------------------------------------------------- English with the user's Russian names

def test_english_answers_with_russian_names_are_kept_whole():
    english()
    for snapshot in (Snapshot("Загрузки", CONTROLS, app="explorer.exe"),
                     Snapshot("Рекомендательные письма - Google Chrome", CONTROLS, app="chrome.exe", site="chatgpt.com"),
                     Snapshot("Калькулятор", CONTROLS, app="applicationframehost.exe")):
        for said in every(snapshot):
            assert i18n.has_russian(said) and i18n.localize(said) == said


def test_clicking_a_russian_named_button_is_answered_in_english_too():
    """Found while making this: "Clicked “Файл”." became "I can't say that in English yet."."""
    english()
    assert i18n.localize("Clicked “Файл”.") == "Clicked “Файл”."
    assert i18n.localize("Here: the button “Сохранить”. Clicked “Файл”.") == "Here: the button “Сохранить”. Clicked “Файл”."
    assert i18n.english_with_names("Clicked “Файл”.")
    assert not i18n.english_with_names("Нажала «Файл».") and not i18n.english_with_names("Нажала “Файл”.")
    assert not i18n.english_with_names("“Файл”")  # nothing English around it


# ---------------------------------------------------------------- the tool, her manner, the address

def test_the_tool_says_the_sentence_and_keeps_the_list_for_the_model():
    english()
    registry = Registry()
    screen.register(registry, Eyes(type("B", (), {"read": lambda self: CHAT})()), hands=None)
    result = registry.execute("screen.read", {})
    assert result.ok and result.say.startswith(("Oh, I'm seeing ChatGPT", "Looks like ChatGPT", "That's ChatGPT"))
    assert "Links:" in result.detail and "Skip to content" in result.detail  # the model still gets every name
    assert result.data["app"] == "chrome.exe" and result.data["site"] == "chatgpt.com"


def test_asking_twice_gets_no_again_remark():
    r = Reactions(lambda: 1000.0, rng=random.Random(7), tail_chance=1.0)
    r.set_character(BY_ID["uzi"])
    r.intensity = 1.0
    said = "О, вижу ChatGPT в Chrome, открыт чат «Write Recommendation Letters»."
    assert r.present("screen.read", {}, True, said) == said
    assert r.present("screen.read", {}, True, said) == said  # asked again: what is there now, not "Again? Okay."
    first_time = r.present("apps.open", {"label": "Telegram"}, True, "Открываю Telegram.")
    again = r.present("apps.open", {"label": "Telegram"}, True, "Открываю Telegram.")
    assert again != first_time and again.startswith("Открываю Telegram.")  # other commands still get her remark


@pytest.mark.parametrize("address, host", [
    ("https://chatgpt.com/c/6763-abc", "chatgpt.com"),
    ("chatgpt.com/c/6763-abc", "chatgpt.com"),
    ("https://www.youtube.com/watch?v=x&t=3", "youtube.com"),
    ("https://m.vk.com/feed", "vk.com"),
    ("http://localhost:5190/admin", "localhost"),
    ("chrome://newtab/", ""), ("about:blank", ""), ("file:///C:/Users/x/report.pdf", ""), ("edge://settings", ""),
    ("not an address", ""), ("", ""), ("newtab", ""),
])
def test_only_the_site_of_an_address_is_kept(address, host):
    assert host_of(address) == host
