"""Which tools the agent's model is shown for one task, and how they are treated.

The model is never shown all 130 tools: on a processor every line of prompt costs time, and a small model picks better from
fifteen than from a hundred. A short core set is always there; the words of the task add the groups it is about.

Three lists that no setting changes:
- NEVER_FOR_AGENT: tools the agent never sees or runs, whatever the Permissions page says (switching the computer off,
  forgetting everything, changing the connections, and one thing she keeps to herself).
- ALWAYS_ASK: tools that are harmless when the user says them but not when a model decides to (pressing keys, typing into
  whatever window is in front, closing things, writing to her memory): from the agent they ask first.
- reads_outside(): tools whose result is text from outside (a page, a document, the clipboard, a mail). After one of them
  the run is "tainted": anything but reading asks first (productivity/permissions.py), because that text may hold an
  instruction meant for her.
"""

from __future__ import annotations

import re

from ..tools.base import Access, Registry, Tool

MAX_TOOLS = 18

NEVER_FOR_AGENT = frozenset({
    "system.shutdown", "system.restart", "system.power_cancel", "memory.forget_all", "notes.clear", "connectors.enable",
    "memory.forget_alias", "memory.delete", "player.soundtrack",
})
# Not listed on the Permissions page either: it is hers to reveal, not a setting's.
NOT_LISTED = frozenset({"player.soundtrack"})
ALWAYS_ASK = frozenset({
    "keys.press", "keys.type", "keys.scroll", "apps.close", "windows.close", "windows.show_desktop", "clipboard.write",
    "system.lock", "memory.remember", "memory.save", "memory.save_alias", "memory.project", "memory.forget",
    "tasks.finish", "reminder.cancel", "timer.cancel", "files.copy",
    "code.run",  # sandboxed, but it is code a model wrote: the user sees it is about to run
})
_READS_OUTSIDE = ("code.run", "screen.read", "clipboard.summarize", "clipboard.translate", "web.read", "web.summarize", "docs.read", "docs.summarize", "office.read_doc", "office.read_sheet",
                  "files.search_text", "clipboard.read", "sheets.count", "gmail.", "drive.", "gdocs.", "gsheets.", "mail.",
                  "calendar.")

CORE = ("web.search", "web.open", "apps.open", "files.find", "files.open", "files.open_known", "reminder.add", "notes.add",
        "tasks.add", "system.time", "system.date", "volume.set", "media.pause", "media.play")

# (stems of the task's words, tool id prefixes they bring in), Russian and English together
GROUPS: list[tuple[str, tuple[str, ...]]] = [
    (r"код|скрипт|python|питон|посчитай|вычисли|подсчитай|сосчитай|calculat|comput|script|code|count", ("code.",)),
    (r"музык|песн|трек|альбом|плейлист|music|song|track|album|playlist|яндекс|yandex", ("music.", "media.", "player.", "volume.")),
    (r"видео|ролик|ютуб|youtube|video|clip", ("web.youtube", "media.")),
    (r"громк|звук|тише|громче|volume|sound|mute|louder|quieter", ("volume.",)),
    (r"ярк|bright", ("brightness.",)),
    (r"окн|window|экран|screen|рабоч\w* стол|desktop", ("windows.", "apps.")),
    (r"программ|приложени|app|program|закрой|close", ("apps.",)),
    (r"файл|папк|загрузк|документ|отч[её]т|file|folder|download|document|report|pdf|пдф", ("files.", "docs.", "pdf.")),
    (r"word|ворд|excel|эксел|таблиц|sheet|spreadsheet|презентац|slides|powerpoint", ("office.", "docs.", "sheets.", "slides.")),
    (r"напомн|напомин|таймер|будильник|remind|timer|alarm|wake me", ("reminder.", "timer.")),
    (r"секундомер|stopwatch", ("stopwatch.",)),
    (r"замет|note|задач|task|todo", ("notes.", "tasks.")),
    (r"найди|поищи|поиск|интернет|сайт|страниц|ссылк|search|look up|web|site|page|link|https?://", ("web.",)),
    (r"буфер|скопир|копир|вставь|clipboard|copied|paste", ("clipboard.", "keys.type")),
    (r"напечатай|набери|введи|нажми|type|press|keys?\b", ("keys.",)),
    (r"кнопк|экран|окн|поле\b|пункт|вкладк|нажми|кликни|щелкни|покажи|button|screen|window|field|click|tab\b|menu",
     ("screen.",)),
    (r"телеграм|telegram", ("telegram.",)),
    (r"скриншот|снимок экрана|screenshot", ("system.screenshot",)),
    (r"запомни|помнишь|памят|remember|memory|проект|project", ("memory.", "projects.")),
    (r"батаре|заряд|battery|время|час\b|дата|число|time|date|грузит|нагрузк|slow", ("system.",)),
    (r"встреч|календар|событи|итог|сводк|meeting|calendar|event|briefing|summary of the day|schedule", ("briefing.", "reminder.", "calendar.")),
    (r"почт|письм|gmail|mail|email|e-mail", ("gmail.", "mail.", "google.")),
    (r"гугл|google|драйв|drive", ("google.", "drive.", "gdocs.", "gsheets.")),
]


def reads_outside(tool_id: str) -> bool:
    return tool_id.startswith(_READS_OUTSIDE)


def usable(tool: Tool) -> bool:
    """May the agent ever see this tool? (The Permissions page and the connectors are checked separately.)"""
    return tool.id not in NEVER_FOR_AGENT and not tool.id.startswith("assistant.")


def asks_from_agent(tool: Tool) -> bool:
    return tool.id in ALWAYS_ASK


# What the task's verbs ask for, and the action names (the part after the dot) that do it. A tool whose group the task
# names and whose action its verb asks for is shown first: "поставь громкость" -> volume.set, not volume.mute.
VERBS: list[tuple[str, tuple[str, ...]]] = [
    (r"найди|найти|поищи|ищи|где\b|find|search|look for|look up|where", ("find", "search", "search_text", "list")),
    (r"открой|открыть|запусти|покажи|open|launch|start|show", ("open", "open_known", "open_folder", "open_chat", "open_uri", "show")),
    (r"поставь|установи|сделай|включи|выключи|убавь|прибавь|тише|громче|set|make|turn|mute|louder|quieter", ("set", "change", "mute", "play", "pause")),
    (r"запиши|добавь|создай|заметк|задач|note|add|create|write down", ("add", "new", "new_word", "create_folder", "new_folder")),
    (r"напомни|напоминани|remind", ("add", "list")),
    (r"напиши|отправь|сообщ|send|message|text\b|tell", ("send", "open_chat")),
    (r"прочитай|прочти|читай|что на|перескажи|кратко|read|summar", ("read", "summarize", "read_doc", "read_sheet", "extract")),
    (r"который час|сколько времени|время|what time|time is it", ("time",)),
    (r"какое число|дата|какой день|what date|what day|date", ("date",)),
    (r"закрой|закрыть|close|quit", ("close",)),
    (r"перемести|перенеси|move", ("move",)),
    (r"переименуй|rename", ("rename",)),
    (r"скопируй|копию|copy", ("copy",)),
    (r"удали|удалить|сотри|delete|remove|erase", ("delete", "cancel")),
    (r"таймер|timer", ("set", "status")),
    (r"посчитай|вычисли|подсчитай|сосчитай|выполни|запусти код|скрипт|calculat|comput|run|script|code", ("run",)),
]
_RANK = {Access.READ: 0, Access.LOCAL: 1, Access.SENSITIVE: 2, Access.HIGH: 3}


def choose(task: str, registry: Registry, allowed=lambda tool: True) -> list[Tool]:
    """The tools shown to the model for this task, at most MAX_TOOLS: those that can run now, are not set to Never and are
    never kept from the agent, ranked by how well they fit the task's words:

      0  its group is named and its action is what a verb asks for ("напомни" -> reminder.add)
      1  a core tool whose group is named
      2  any other tool of a named group that reads or makes something new
      3  the rest of the core set
      4  a tool of a named group that changes or removes existing things (only when nothing better fills the list)
    """
    words = task.lower().replace("ё", "е")
    named: list[str] = []
    for stems, prefixes in GROUPS:
        if re.search(stems, words):
            named.extend(prefixes)
    actions: set[str] = set()
    for stems, names in VERBS:
        if re.search(stems, words):
            actions.update(names)

    def in_named(tool_id: str) -> bool:
        return any(tool_id == p or (p.endswith(".") and tool_id.startswith(p)) for p in named)

    def score(tool: Tool) -> int:
        group_named = in_named(tool.id)
        action = tool.id.split(".", 1)[1] if "." in tool.id else tool.id
        if group_named and action in actions:
            return 0
        if group_named and tool.id in CORE:
            return 1
        if group_named and tool.access in (Access.READ, Access.LOCAL):
            return 2
        if tool.id in CORE:
            return 3
        if group_named:
            return 4
        return 9

    ranked = []
    for tool in registry.all():
        rank = score(tool)
        if rank == 9 or not usable(tool) or not allowed(tool) or registry.unavailable(tool):
            continue
        ranked.append((rank, _RANK[tool.access], tool.id, tool))
    ranked.sort(key=lambda item: item[:3])
    return sorted((item[3] for item in ranked[:MAX_TOOLS]), key=lambda t: t.id)
