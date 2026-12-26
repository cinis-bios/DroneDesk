"""The drones' own lines, one file per drone, written for her and only her (no template with the name swapped in).

Every line is original Russian, written in the manner the character documents establish (see dronedesk/profiles.py for the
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
    # the hidden events (voicelines/hidden.py, dronedesk/hidden.py decides when)
    "about": "whole",  # "что ты думаешь о N?": about@<who>, only where the documents give her a relation to them
    "about_unknown": "whole",  # ...and where they do not: she claims nothing
    "world": "whole",  # world@humans | copper9 | colony | company | drones
    "topic": "whole",  # topic@dogs | pen | glasses | basement | railgun | handshake | sun | oil | manga | prom | gala | plan
    "unusual": "whole",  # unusual@fly | food | selfdestruct | meaning: an odd request, answered in her manner
    "explain": "lead",  # before a plain explanation ("что такое таймер?")
    "chain": "whole",  # chain@<name>.1/.2/.3/.no: a short dialogue of two or three steps
    "repeat_many": "tail",  # the same command a third time in ten minutes
    "app_again": "tail",  # the same program opened a third time this session
    "streak": "tail",  # five commands in a row without a failure
    "welcome_back": "tail",  # the first command after half an hour of quiet
    "called_often": "tail",  # called by her name ten times in half an hour
    "night_first": "tail",  # the first command after one at night
    "time": "tail",  # time@morning | day | evening | night: after "Сейчас 14:05."
    "startup_morning": "whole", "startup_night": "whole", "startup_rare": "whole",
    "rare": "replace",  # once in a long while, instead of "Готово."
    "report_end": "tail",  # after the day's summary
    "usage_week": "lead",  # before the weekly count of what was opened (only when the count is switched on)
    "glance": "whole",  # a window title says a game or a video started (docs/IDEAS_PLAN.md item 10): "glance@game"
    "shift_start": "whole", "shift_end": "whole",  # J's working day
    "switch_spam": "whole",  # chosen again after many switches in a few minutes
    "switch_back": "whole",  # chosen again soon after she was left
    "switch_midwork": "whole",  # chosen in the middle of the work
    # docs/V3_PLAN.md Part F (voicelines/v3.py): the assistant's own sentence is always kept whole
    "always_on": "tail",  # after "ответ «всегда»": she will not ask about that again
    "rules_locked": "lead",  # before "Правила становятся мягче только в окне настроек…"
    "journal": "lead",  # before the day's summary from the activity log
    "memory_review": "lead",  # before "Я помню N вещей…"
    "watch_set": "tail",  # after "Хорошо, скажу, когда…" / "Хорошо, каждые 10 минут…"
    "watch_fired": "lead",  # before "Новый файл в папке «Загрузки»: …"
    "watch_stopped": "tail",  # after "Готово, больше не слежу…"
    "phone_sent": "tail",  # after "Спросила на телефоне." (the question went to the phone)
}

SLOTS = {"app_launch": "{label}", "web_search": "{where}"}

_DRONES = ("uzi", "n", "v", "j", "cyn")
_cache: dict[str, dict[str, tuple[str, ...]]] = {}


def lines_for(character_id: str, lang: str = "ru") -> dict[str, tuple[str, ...]]:
    """Her whole library (empty for a drone that has none yet). Loaded once, then kept. `lang` "en": her English library
    (en_<id>.py) and the hidden events (en_hidden.py), written in English from the documents, not translated."""
    if lang == "en":
        key = f"en:{character_id}"
        if key not in _cache:
            if character_id not in _DRONES:
                return {}
            module = importlib.import_module(f"{__name__}.en_{character_id}")
            merged = {k: tuple(v) for k, v in module.LINES.items()}
            for k, v in importlib.import_module(f"{__name__}.en_hidden").LINES.get(character_id, {}).items():
                merged[k] = merged.get(k, ()) + tuple(line for line in v if line not in merged.get(k, ()))
            for k, v in importlib.import_module(f"{__name__}.v3").EN_LINES.get(character_id, {}).items():
                merged[k] = merged.get(k, ()) + tuple(line for line in v if line not in merged.get(k, ()))
            _cache[key] = merged
        return _cache[key]
    if character_id not in _cache:
        if character_id not in _DRONES:
            return {}
        module = importlib.import_module(f"{__name__}.{character_id}")
        merged: dict[str, tuple[str, ...]] = {k: tuple(v) for k, v in module.LINES.items()}
        for extra in ("work", "hidden", "v3"):  # more lines for a category add to hers, never replace them
            for k, v in importlib.import_module(f"{__name__}.{extra}").LINES.get(character_id, {}).items():
                merged[k] = merged.get(k, ()) + tuple(line for line in v if line not in merged.get(k, ()))
        _cache[character_id] = merged
    return _cache[character_id]


def base(category: str) -> str:
    """"avatar_switch@n" -> "avatar_switch"; a mood-tagged variant, "success~warm" -> "success" (reactions.LastingMood)."""
    return category.split("@", 1)[0].split("~", 1)[0]
