"""The drones' own lines, one file per drone, written for her and only her (no template with the name swapped in).

Every line is original Russian, written in the manner the character documents establish (see nori/profiles.py for the
evidence); short catchphrases aside, nothing is quoted from the show.

How a line is used depends on its category (CATEGORIES below):

- "whole": the line is everything she says (a greeting, an idle remark, the answer to "спасибо").
- "replace": the line stands in for a generic confirmation ("Готово.", "Включаю."), which carries no fact of its own.
- "slot": the line keeps the fact through a placeholder that MUST be in it: {label} (what is being opened) or {where}
  (" на YouTube" or "").
- "tail": said right AFTER the tool's own sentence, which is kept word for word ("Громкость 40 процентов. Так лучше?").
- "lead": said right BEFORE it (a clarifying question, an explanation of what went wrong).

So a character can never change a fact: either the fact is said as the tool wrote it, or the tool's text had none.

A category may have variants: "<category>@<other drone id>" for the drone she replaces ("avatar_switch@n": Uzi taking over
from N). A missing category is simply not used: the plain wording stays.
"""

from __future__ import annotations

import importlib

CATEGORIES: dict[str, str] = {
    "startup": "whole",  # the application starts
    "greeting": "whole",  # the user says hello
    "wake": "whole",  # called by her name, nothing else said yet (shown in the bubble)
    "success": "replace",  # instead of "Готово." and the like
    "failure": "tail",  # after a failed command's own message
    "failure_again": "tail",  # after the second failure in a row
    "unknown": "replace",  # instead of "Не поняла команду."
    "app_launch": "slot",  # {label}: instead of "Открываю {label}."
    "web_search": "slot",  # {where}: instead of "Ищу." / "Ищу на YouTube."
    "music": "replace",  # instead of "Включаю."
    "volume": "tail",  # after "Громкость 40 процентов."
    "system_status": "tail",  # after the time, the date, the battery
    "idle": "whole",  # now and then, when nothing is happening (can be switched off)
    "compliment": "whole",
    "criticism": "whole",
    "thanks": "whole",
    "who": "whole",  # "ты кто?"
    "boredom": "whole",  # "мне скучно"
    "frustration": "lead",  # "почему не работает?": before the explanation of what went wrong
    "confusion": "lead",  # before a clarifying question
    "repeat": "tail",  # the same command again within a minute
    "conversation": "whole",  # "расскажи что-нибудь интересное" when the local model is not there
    "farewell": "whole",  # "пока"
    "avatar_switch": "whole",  # she has just been chosen
    # the moments the assistant had before (assistant.py, app.py)
    "listening": "whole", "processing": "whole", "delay": "whole", "sleep": "whole", "timer": "lead", "alarm": "lead",
    "reminder": "lead", "battery_low": "lead", "battery_ok": "lead", "quiet_on": "whole", "quiet_off": "whole",
    # the productivity work (voicelines/work.py): the tool's sentence is always kept whole
    "reminder_set": "tail",  # after "Хорошо, напомню завтра в 9:00: …"
    "task_done": "tail",  # after "Отмечено как выполненное: …"
    "briefing": "lead",  # before the day's summary
    "confirm": "lead",  # before a permission question ("Удалить в корзину «отчёт.docx»?")
    "file_found": "tail",  # after "Нашла: …"
    "document_made": "tail",  # after "Создала документ «…» в папке …"
    "connector_missing": "tail",  # after "Google Диск не подключён. …"
    "memory_saved": "tail",  # after "Запомнила проект …"
}

SLOTS = {"app_launch": "{label}", "web_search": "{where}"}

_DRONES = ("uzi", "n", "v", "j", "cyn")
_cache: dict[str, dict[str, tuple[str, ...]]] = {}


def lines_for(character_id: str) -> dict[str, tuple[str, ...]]:
    """Her whole library (empty for a drone that has none yet). Loaded once, then kept."""
    if character_id not in _cache:
        if character_id not in _DRONES:
            return {}
        module = importlib.import_module(f"{__name__}.{character_id}")
        work = importlib.import_module(f"{__name__}.work").LINES.get(character_id, {})
        _cache[character_id] = {k: tuple(v) for k, v in {**module.LINES, **work}.items()}
    return _cache[character_id]


def base(category: str) -> str:
    """"avatar_switch@n" -> "avatar_switch"."""
    return category.split("@", 1)[0]
