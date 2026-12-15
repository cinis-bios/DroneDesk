"""Spoken Russian -> the plain imperative the rules in engine.py are written against.

This is a separate stage on purpose. People do not say "открой youtube"; they say
"Нори, можешь, пожалуйста, открыть мне ютуб?". Teaching every rule about
politeness would multiply the rules, so the wrapping is peeled off here once:

  address         "нори", "эй нори", a name tacked on at the end
  modal frames    "можешь", "не мог бы ты", "хочу чтобы ты", "мне нужно"
  politeness      "пожалуйста", "будь добр(а)", "плиз"
  filler          "мне", "для меня", "сейчас", "ка", "же"
  infinitives     "открыть" -> "открой", "сделать" -> "сделай"

The core of the sentence is never touched. Filler words go only from the head
of the phrase (before the object starts). After a free-text verb ("напечатай",
"найди", "напиши ...") the rest is the user's payload: politeness is removed
only next to the verb or as the final word, and nothing else is altered.
"""

from __future__ import annotations

import re

from .normalize import normalize

# Forms of the name Vosk actually produces (measured), plus the plain greeting words.
NAMES = ("нори", "норе", "нору", "нора", "норри", "нория")
_GREETING = ("эй", "привет", "слушай", "алло", "ну")

# Verbs after which the rest of the phrase is free text typed/searched/sent verbatim.
_FREE_TEXT = re.compile(
    r"^(?:напечатай|введи|набери|впиши|напиши|отправь|запомни|найди|поищи|погугли|загугли|ищи|запиши|допиши|добавь|"
    r"напомни|напоминай|заметка|задача|запланируй)\b"
)

_POLITE = r"(?:пожалуйста|пожалуйсто|плиз|пжлст|будь добр|будь добра|будьте добры|если не сложно|если можно)"
_FILLER_WORDS = {"мне", "ка", "же", "тогда", "сейчас", "быстро", "срочно", "вот", "-ка"}

# Request frames that only wrap an infinitive: "можешь открыть", "хочу чтобы ты открыл".
_FRAMES = [
    r"(?:а\s+)?(?:ты\s+)?(?:не\s+)?(?:мог|могла|смог|смогла)\s+бы\s+(?:ты\s+)?",
    r"(?:а\s+)?(?:ты\s+)?(?:можешь|можете|сможешь|сможете|могла бы|мог бы)\s+(?:ли\s+)?(?:ты\s+)?",
    r"(?:я\s+)?(?:хочу|хотел бы|хотела бы|хотелось бы)\s+(?:чтобы\s+ты\s+|чтоб ты\s+)?",
    r"(?:мне\s+)?(?:нужно|надо|необходимо)\s+(?:чтобы\s+ты\s+|чтоб ты\s+)?",
    r"(?:а\s+)?(?:ну\s+)?(?:ты\s+)?(?:лучше\s+)?",
]

# Infinitive -> imperative for every command verb the engine knows. Explicit, so a
# noun that merely ends in -ть is never "corrected" into a verb.
INFINITIVES = {
    "открыть": "открой", "запустить": "запусти", "закрыть": "закрой", "включить": "включи",
    "выключить": "выключи", "найти": "найди", "поискать": "поищи", "поставить": "поставь",
    "сделать": "сделай", "показать": "покажи", "перейти": "перейди", "зайти": "зайди",
    "убавить": "убавь", "прибавить": "прибавь", "уменьшить": "уменьши", "увеличить": "увеличь",
    "снизить": "понизь", "понизить": "понизь", "повысить": "повысь", "приглушить": "убавь",
    "остановить": "останови", "продолжить": "продолжи", "возобновить": "возобнови",
    "перемотать": "перемотай", "промотать": "промотай", "свернуть": "сверни", "развернуть": "разверни",
    "нажать": "нажми", "напечатать": "напечатай", "набрать": "набери", "ввести": "введи",
    "написать": "напиши", "отправить": "отправь", "создать": "создай", "запомнить": "запомни",
    "забыть": "забудь", "прокрутить": "прокрути", "пролистать": "пролистай", "обновить": "обнови",
    "перезагрузить": "перезагрузи", "переключить": "переключи", "пропустить": "пропусти",
    "заблокировать": "заблокируй", "сказать": "скажи", "рассказать": "расскажи", "завершить": "заверши",
    "воспроизвести": "воспроизведи", "отмотать": "отмотай", "вернуть": "верни", "восстановить": "восстанови",
    "посчитать": "посчитай", "вычислить": "вычисли", "решить": "реши", "повторить": "повтори", "отменить": "отмени",
    "переместить": "перемести", "выбрать": "выбери", "покажешь": "покажи", "поставишь": "поставь",
}
# "открыл / открывай / откроешь" are how people soften the same request.
_SOFT_FORMS = {
    "открывай": "открой", "открываешь": "открой", "откроешь": "открой", "откроете": "открой",
    "запускай": "запусти", "запустишь": "запусти", "закрывай": "закрой", "закроешь": "закрой",
    "включай": "включи", "включишь": "включи", "выключай": "выключи", "выключишь": "выключи",
    "найдешь": "найди", "поставишь": "поставь", "сделаешь": "сделай", "покажешь": "покажи",
    # How the small Russian model mishears the verbs (measured on synthetic speech: "открой ютуб" came
    # back as "рот ... ютуб", "сделай скриншот" as "делать скриншот"/"делает скриншот").
    "рот": "открой", "открою": "открой", "открыл": "открой", "открыли": "открой", "откроет": "открой",
    "делать": "сделай", "делай": "сделай", "делает": "сделай", "сделал": "сделай",
    "включил": "включи", "включила": "включи", "запустил": "запусти", "закрыл": "закрой",
    "убавишь": "убавь", "прибавишь": "прибавь", "нажимай": "нажми", "нажмешь": "нажми",
    "посчитаем": "посчитай", "посчитаешь": "посчитай", "повторишь": "повтори",
}

# The apps people name in English inside a Russian sentence, as the recogniser writes them.
BRAND_FIXES = {"ютюб": "ютуб", "юту": "ютуб", "ютубе": "ютуб", "you tube": "youtube", "гугл хром": "chrome"}


def _drop_politeness(text: str, free_text: bool) -> str:
    pattern = re.compile(rf"\b{_POLITE}\b")
    if not free_text:
        return pattern.sub(" ", text)
    words = text.split()
    head, rest = " ".join(words[:3]), " ".join(words[3:])
    head = pattern.sub(" ", head)
    rest = pattern.sub(" ", rest) if re.search(rf"\b{_POLITE}$", rest) else rest
    return f"{head} {rest}"


def _strip_address(text: str) -> str:
    """Remove "нори"/"эй нори" at either end, repeatedly ("эй, нори, нори открой")."""
    words = text.split()
    changed = True
    while changed and words:
        changed = False
        if words[0] in _GREETING and len(words) > 1:
            words.pop(0)
            changed = True
        if words and words[0] in NAMES:
            words.pop(0)
            changed = True
        if len(words) > 1 and words[-1] in NAMES:
            words.pop()
            changed = True
    return " ".join(words)


def _strip_frames(text: str) -> str:
    for _ in range(3):
        before = text
        for frame in _FRAMES:
            text = re.sub(rf"^{frame}(?=\S)", "", text, count=1).strip()
        if text == before:
            break
    return text


def _strip_lets(text: str) -> str:
    """"давай открой ютуб" -> "открой ютуб", but "давай на 3:14" keeps its seek verb."""
    words = text.split()
    if len(words) > 1 and words[0] in ("давай", "давайте") and (
        words[1] in INFINITIVES or words[1] in INFINITIVES.values() or words[1] in _SOFT_FORMS
    ):
        return " ".join(words[1:])
    return text


def _fix_verbs(words: list[str]) -> list[str]:
    """Imperative-ize the first verb only; later words are the object and stay as said."""
    for index, word in enumerate(words[:3]):
        fixed = INFINITIVES.get(word) or _SOFT_FORMS.get(word)
        if fixed:
            words[index] = fixed
            break
    return words


def simplify(raw: str) -> str:
    """The text the engine's rules see. Idempotent: simplify(simplify(x)) == simplify(x)."""
    text = normalize(raw)
    text = _strip_address(text)
    text = _strip_frames(_drop_politeness(text, bool(_FREE_TEXT.match(text))))
    text = _strip_lets(_strip_address(re.sub(r"\s+", " ", text).strip()))
    words = text.split()
    if not words:
        return ""

    # Head filler: only while we are still before the object of the command.
    free_text = bool(_FREE_TEXT.match(text))
    limit = 2 if free_text else 4
    head, tail = words[:limit], words[limit:]
    head = [w for i, w in enumerate(head) if not (i > 0 and w in _FILLER_WORDS) and w not in ("а", "так")]
    # A leading "а", "так" is hesitation; a leading "ну" was handled with the greeting.
    words = head + tail
    if not free_text:  # "добавь задачу написать отчёт": "написать" is what was said, not a verb to fix
        words = _fix_verbs(words)
    text = " ".join(words)

    for wrong, right in BRAND_FIXES.items():
        text = re.sub(rf"\b{re.escape(wrong)}\b", right, text)
    return re.sub(r"\s+", " ", text).strip()
