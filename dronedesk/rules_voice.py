"""Her rules by voice (docs/V3_PLAN.md F3), after Telegram's Dictator: rules only get LOOSER from the Settings window (or
the user's "always" to her own question at this computer); a spoken or typed command never loosens one. Tightening by
voice works: "никогда не удаляй файлы" / "never delete files", "спрашивай перед тем как перемещать файлы" / "ask before
moving files".

`loosening_ru` spots the attempts to loosen (she refuses in one sentence and opens the page that can do it);
`action_ru` / `action_en` find which actions a tightening is about; `english_phrase` turns the English forms into the
Russian phrases the command engine knows (commands/english.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Action:
    key: str
    ru: str  # what the Russian words of the action look like after "никогда не" / "перед тем как"
    en: str
    tools: tuple[str, ...]  # tool ids; one that ends with "." takes every tool starting with it
    name_ru: str  # how she names it: "удалять файлы"
    name_en: str
    canonical: str  # the Russian words an English phrase becomes after "никогда не" ("удаляй файлы")
    ask_ru: str  # ... and after "спрашивай перед тем как" ("удалять файлы")


_FILES_RU = r"(?:\s+(?:мои\s+|эти\s+)?(?:файл\w*|документ\w*|папк\w*))?"
_FILES_EN = r"(?: (?:my |the |any |these )?(?:files?|documents?|folders?))?"

ACTIONS: tuple[Action, ...] = (
    Action("delete_files", rf"(?:удал\w*|стира\w*|сотр\w*){_FILES_RU}", rf"(?:delete|deleting|remove|removing|erase|erasing){_FILES_EN}",
           ("files.delete",), "удалять файлы", "delete files", "удаляй файлы", "удалять файлы"),
    Action("move_files", rf"(?:перемещ\w*|перемест\w*|перенос\w*|перенес\w*){_FILES_RU}", rf"(?:move|moving){_FILES_EN}",
           ("files.move",), "перемещать файлы", "move files", "перемещай файлы", "перемещать файлы"),
    Action("rename_files", rf"переимен\w*{_FILES_RU}", rf"(?:rename|renaming){_FILES_EN}",
           ("files.rename",), "переименовывать файлы", "rename files", "переименовывай файлы", "переименовывать файлы"),
    Action("send_messages", r"(?:отправл\w*|отправ\w*|пиш\w*|напиш\w*|шл\w*)\s+(?:(?:сообщени\w*|в\s+телеграм\w*|телеграм\w*)\s*)+",
           r"(?:send|sending|write|writing) (?:telegram )?messages?(?: on telegram| in telegram)?|(?:send|sending|write|writing) (?:on|in|to) telegram",
           ("telegram.send",), "отправлять сообщения", "send messages", "отправляй сообщения в телеграм", "отправлять сообщения"),
    Action("send_mail", r"(?:отправл\w*|отправ\w*|пиш\w*|напиш\w*|шл\w*)\s+(?:письм\w*|почт\w*|e-?mail\w*|имейл\w*)",
           r"(?:send|sending|write|writing) (?:e-?mails?|mail|letters?)", ("gmail.send", "mail.send"),
           "отправлять письма", "send mail", "отправляй письма", "отправлять письма"),
    Action("power", r"(?:выключ\w*|перезагруж\w*|перезагруз\w*)(?:\s+(?:компьютер|комп|пк|ноутбук))?",
           r"(?:shut(?:ting)? down|turn(?:ing)? off|restart(?:ing)?|reboot(?:ing)?)(?: (?:the |my )?(?:computer|pc|laptop))?",
           ("system.shutdown", "system.restart"), "выключать или перезагружать компьютер", "shut down or restart the computer",
           "выключай компьютер", "выключать компьютер"),
    Action("edit_documents", r"(?:меня\w*|измен\w*|редактир\w*|дописыв\w*|правь|прав\w*)\s+(?:документ\w*|таблиц\w*|ворд\w*|эксел\w*)",
           r"(?:edit|editing|change|changing) (?:my |the )?(?:documents?|spreadsheets?|word files?|excel files?)",
           ("docs.append", "docs.replace", "sheets.append"), "менять документы и таблицы", "edit documents and spreadsheets",
           "меняй документы", "менять документы"),
    Action("forget_memories", r"(?:удаляй|удалять|стирай|стирать)\s+(?:воспоминани\w*|память)",
           r"(?:delete|deleting|erase|erasing) (?:memories|your memory|my memories)", ("memory.delete",),
           "удалять воспоминания", "delete memories", "удаляй воспоминания", "удалять воспоминания"),
)
BY_KEY = {a.key: a for a in ACTIONS}

# "никогда не удаляй файлы", "не смей удалять файлы", "запрещаю тебе удалять файлы"
NEVER_RU = re.compile(r"(?:никогда\s+(?:больше\s+)?не|не\s+смей|больше\s+никогда\s+не|запрещаю(?:\s+тебе)?)\s+(?P<what>.+)")
# "спрашивай перед тем как удалять файлы", "всегда спрашивай, прежде чем перемещать файлы", "спрашивай разрешения перед ..."
ASK_RU = re.compile(r"(?:всегда\s+)?(?:спрашивай|уточняй|спроси)(?:\s+(?:меня|разрешения|у меня))*\s+(?:перед\s+тем\s*,?\s+как|прежде\s+чем|перед)\s+(?P<what>.+)")

# Attempts to LOOSEN, refused: "разреши всё", "делай без спроса", "не спрашивай больше", "отключи подтверждения",
# "сними запреты"; and the agent's cloud ("включи облако", "переключись на claude") which only the Settings window turns on.
_LOOSEN_RU = re.compile(
    r"(?:разреши|разрешаю|можешь|можно)(?:\s+тебе)?\s+(?:делать\s+)?(?:вс[её]|все\s+действия)(?:\s+без\s+(?:спроса|вопросов|подтвержд\w*))?"
    r"|(?:с?делай|действуй|выполняй|работай)(?:\s+вс[её])?\s+без\s+(?:спроса|вопросов|подтвержд\w*|разрешени\w*)"
    r"|(?:больше\s+)?не\s+спрашивай(?:\s+(?:меня|разрешения|больше))*"
    r"|(?:перестань|хватит)\s+спрашивать(?:\s+(?:меня|разрешения))*"
    r"|(?:отключи|выключи|убери|сними)\s+(?:все\s+)?(?:подтвержд\w*|вопросы|запреты|ограничени\w*|правила|разрешени\w*)"
    r"|(?:разреши|разрешаю)(?:\s+тебе)?\s+(?:всегда\s+)?(?P<what>.+?)\s+без\s+(?:спроса|вопросов|подтвержд\w*)"
    r"|(?:разреши|разрешаю)(?:\s+тебе)?\s+(?P<what2>удал\w*.*|перемещ\w*.*|перемест\w*.*|переимен\w*.*|отправл\w*.*|выключ\w*.*)")
_CLOUD_RU = re.compile(r"(?:включи|переключи(?:сь)?\s+на|используй|перейди\s+на)\s+(?:облак\w*|облачн\w+(?:\s+(?:режим|модель|агент\w*))?|клод\w*|claude)")


def action_ru(words: str) -> Action | None:
    words = " ".join((words or "").lower().split()).strip(" .,!?")
    for action in ACTIONS:
        if re.fullmatch(action.ru, words):
            return action
    return None


def action_en(words: str) -> Action | None:
    words = " ".join((words or "").lower().split()).strip(" .,!?")
    for action in ACTIONS:
        if re.fullmatch(action.en, words):
            return action
    return None


def loosening_ru(t: str) -> str | None:
    """"permissions" or "agent" (the page that can do it) when the phrase tries to loosen a rule; None otherwise."""
    t = " ".join((t or "").lower().split())
    if _CLOUD_RU.fullmatch(t):
        return "agent"
    if _LOOSEN_RU.fullmatch(t):
        return "permissions"
    return None


def tightening_ru(t: str) -> tuple[Action, str] | None:
    """(the action, "never" | "ask") for "никогда не удаляй файлы" / "спрашивай перед тем как перемещать файлы"."""
    t = " ".join((t or "").lower().split())
    m = NEVER_RU.fullmatch(t)
    if m:
        action = action_ru(m.group("what"))
        return (action, "never") if action else None
    m = ASK_RU.fullmatch(t)
    if m:
        action = action_ru(m.group("what"))
        return (action, "ask") if action else None
    return None


# ------------------------------------------------------------------ English (commands/english.py)

_LOOSEN_EN = re.compile(
    r"(?:allow|permit) (?:you to do )?(?:everything|anything|all(?: actions)?)(?: without asking)?"
    r"|(?:do|run) (?:everything|anything|it all|things) without (?:asking|confirmation|permission)"
    r"|(?:do not|never) ask (?:me )?(?:again|anymore|any more|for permission|first)"
    r"|stop asking(?: me)?(?: for permission| first)?"
    r"|(?:turn off|disable|remove) (?:all )?(?:the )?(?:confirmations?|questions|rules|restrictions|permissions)"
    r"|(?:always )?allow (?P<what>.+?) without (?:asking|confirmation|permission)"
    r"|(?:allow|permit) (?:you to )?(?P<what2>delet\w*.*|mov\w*.*|renam\w*.*|send\w*.*|shut\w*.*)")
_CLOUD_EN = re.compile(r"(?:turn on|switch to|enable|use|go to) (?:the )?(?:cloud(?: mode| model| agent)?|claude)")
_NEVER_EN = re.compile(r"(?:never|do not ever|do not you ever|you must never|you should never) (?P<what>.+)")
_ASK_EN = re.compile(r"(?:always )?ask (?:me )?(?:for permission )?(?:first )?(?:before|prior to) (?P<what>.+)")


def english_phrase(t: str) -> str | None:
    """The Russian command for an English F3 phrase, or None (not one of them). Loosening keeps its meaning: it is
    refused in Russian as in English."""
    t = " ".join((t or "").lower().split())
    if _CLOUD_EN.fullmatch(t):
        return "включи облако"
    if _LOOSEN_EN.fullmatch(t):
        return "разреши всё без спроса"
    m = _NEVER_EN.fullmatch(t)
    if m:
        action = action_en(m.group("what"))
        return f"никогда не {action.canonical}" if action else None
    m = _ASK_EN.fullmatch(t)
    if m:
        action = action_en(m.group("what"))
        return f"спрашивай перед тем как {action.ask_ru}" if action else None
    return None
