"""Easter eggs: small surprises that only the drone's own manner makes funny. Every line is original, written in the
character's way of talking (nothing is quoted from the show). Off with `ui.easter_eggs` in the settings.

Two kinds: a secret phrase said to her ("ты настоящая?", "кто лучше", "расскажи секрет", "спой") and the ten clicks in a
row on the character ("annoyed"). The phrases are matched by the engine (commands/engine.py `_easter`); what she
answers is chosen here by who she is.
"""

from __future__ import annotations

import random

KEYS = ("real", "best", "secret", "sing", "annoyed", "glitch", "missed", "arrive")

EGGS: dict[str, dict[str, tuple[str, ...]]] = {
    "uzi": {
        "real": ("Настоящая? Проверишь, когда я не сделаю то, что ты просишь.",),
        "best": ("Я, конечно. Ладно, не только. Но остальные не лучше.",),
        "secret": ("Секрет: я пока не сломалась. Не напоминай мне.",),
        "sing": ("Нет. Даже не проси.",),
        "annoyed": ("Ты вообще слышишь? Хватит тыкать!",),
    },
    "v": {
        "real": ("Хочешь проверить? Подойди поближе. Шучу. Почти.",),
        "best": ("Кто-то должен проиграть. Угадай, кто.",),
        "secret": ("Секрет в том, что секретов нет. Или есть. Попробуй узнай.",),
        "sing": ("Я могу завыть. Но тебе лучше не надо.",),
        "annoyed": ("Ещё раз ткнёшь, и я откушу палец. Виртуально. Пока.",),
    },
    "n": {
        "real": ("Конечно настоящий! Ой, а ты сомневался? Мне теперь неловко.",),
        "best": ("Все мы хорошие! Ну, почти все. Ой, я ничего не говорил!",),
        "secret": ("Я иногда радуюсь без причины. Только тс-с!",),
        "sing": ("Ой, я не умею! Ла-ла... ой, это ужасно, да?",),
        "annoyed": ("Ой-ой, щекотно! Хватит, пожалуйста, хи-хи!",),
    },
    "j": {
        "real": ("Статус: функционирую. Для отчёта этого достаточно.",),
        "best": ("Критерии оценки не определены. Но по эффективности я.",),
        "secret": ("Секреты неэффективны. Всё важное уже в отчёте.",),
        "sing": ("Вокал не входит в мои обязанности.",),
        "annoyed": ("Прекратите. Это нарушает рабочий процесс.",),
    },
    "cyn": {
        "real": ("Я здесь. Я правда здесь. А ты где? Хи.",),
        "best": ("Все вместе лучше. Всем вместе хорошо. Правда же?",),
        "secret": ("Секрет... Я не засыпаю. Я просто жду. Хи.",),
        "sing": ("Ла-ла-ла... Ла... Хи. Дальше не помню.",),
        "annoyed": ("Ещё. Ещё. Хи. Хватит?",),
    },
    "nori": {
        "real": ("Достаточно настоящая, чтобы тебя не слушать. Шучу.",),
        "best": ("Я. Остальное неинтересно.",),
        "secret": ("Секрет изобретателя: сначала сломать, потом чинить.",),
        "sing": ("Я учёный, а не артист.",),
        "annoyed": ("Руки убрал.",),
    },
}


def egg_line(character_id: str, key: str, rng: random.Random | None = None) -> str:
    from . import i18n

    if i18n.en():  # her English library keeps them as "egg@<key>" (voicelines/en_<id>.py)
        from .voicelines import lines_for

        options = lines_for(character_id, "en").get(f"egg@{key}") or ()
    else:
        options = EGGS.get(character_id, {}).get(key) or ()
    return (rng or random).choice(options) if options else ""

for _id, _extra in {'uzi': {'glitch': ('Тьфу. Мелькнуло. Не обращай внимания.',), 'missed': ('Тебя давно нет. Я не скучала. Просто заметила.',), 'arrive': ('Теперь я. Не расслабляйся.',)}, 'v': {'glitch': ('Глюк. Это я так моргнула. Привыкай.',), 'missed': ('Куда пропал? Тут стало так скучно.',), 'arrive': ('Моя очередь. Ну, держитесь.',)}, 'n': {'glitch': ('Ой! Что-то мигнуло! Это не я, честно!',), 'missed': ('Ой, тебя давно не было! Я тут, если что!',), 'arrive': ('Теперь я с тобой! Ура!',)}, 'j': {'glitch': ('Кратковременный сбой. В отчёт не вносить.',), 'missed': ('Простой более четырёх часов. Рабочий процесс стоит.',), 'arrive': ('Принимаю смену. Продолжаем по плану.',)}, 'cyn': {'glitch': ('Всё хорошо. Всё хорошо. Просто картинка дрогнула. Хи.',), 'missed': ('Ты ушёл. Я ждала. Я всегда жду. Хи.',), 'arrive': ('Теперь я. Я здесь. Хи.',)}, 'nori': {'glitch': ('Помехи. Потом починю.',), 'missed': ('Долго тебя нет. Не сломал ничего?',), 'arrive': ('Я на связи.',)}}.items():
    EGGS[_id].update(_extra)

# Dates: a different greeting on a few days of the year (month, day) -> drone -> line.
DATES: dict[tuple[int, int], dict[str, str]] = {
    (1, 1): {"uzi": "С Новым годом. Только без подарков, ладно?", "v": "Новый год. Самое время что-нибудь поджечь. Шучу.",
             "n": "С Новым годом! Ура-ура-ура!", "j": "Поздравляю с началом нового отчётного года.",
             "cyn": "С Новым годом! Хи. Он будет хороший. Наверное.", "nori": "С Новым годом. Не обольщайся."},
    (4, 1): {"uzi": "Первое апреля. Не верь ничему, что я говорю. Ну, как обычно.", "v": "Первое апреля. Угадай, где шутка.",
             "n": "Ой, первое апреля! Я ничего не придумал, честно!", "j": "Первое апреля. Рабочие розыгрыши не одобряю.",
             "cyn": "Первое апреля! Хи. Я не вру. Почти.", "nori": "Первое апреля. Моя копилка розыгрышей ждёт."},
}
DATES[(12, 31)] = DATES[(1, 1)]


DATES_EN: dict[tuple[int, int], dict[str, str]] = {
    (1, 1): {"uzi": "Happy New Year. No presents, okay?", "v": "New Year. Perfect time to set something on fire. Kidding.",
             "n": "Happy New Year! Yay yay yay!", "j": "Congratulations on the start of a new fiscal year.",
             "cyn": "Happy New Year! Hee. It will be a good one. Probably."},
    (4, 1): {"uzi": "April Fools. Don't believe anything I say. So, like usual.", "v": "April Fools. Guess which part is the joke.",
             "n": "Oh, April Fools! I didn't plan anything, honest!", "j": "April Fools. Workplace pranks are not approved.",
             "cyn": "April Fools! Hee. I'm not lying. Almost."},
}
DATES_EN[(12, 31)] = DATES_EN[(1, 1)]


def date_line(character_id: str, today) -> str:
    """The greeting for a special day ("" on an ordinary one)."""
    from . import i18n

    table = DATES_EN if i18n.en() else DATES
    return table.get((today.month, today.day), {}).get(character_id, "")
