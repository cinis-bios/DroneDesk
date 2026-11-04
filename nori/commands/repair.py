"""A phrase the recogniser garbled by a letter or two: she tries a repaired reading before giving up on it.

Used only when a phrase addressed to her matched no command ("выплучи компьютер", "поставь пудинг на семь тридцать"), and
only the first words change, where the verb and its object are: what follows is the user's own text. The repair is an offer:
it counts only if the engine then recognises a command, and anything dangerous still asks for "да". The forms in the
tables were measured: Qwen3-ASR on synthetic voices (scripts in the notes of the overnight report), not on the user's voice.
"""

from __future__ import annotations

import difflib
import re

from .normalize import normalize

# Whole readings: (what was written at the start of the phrase, what was said)
_READINGS = (
    (r"^(?:вставь|оставь|ставь|постарт|постав)\s+(таймер|будильник|напоминание|встречу)\b", r"поставь \1"),
    (r"^(?:поставь\s+|оставь\s+)?(?:по\s+)?(?:пудинг|пуддинг|пудиник|позденник|поздерник|поздненик|дневник|водительник|удельник|"
     r"водитель|воскресенье|будильника)(?=\s+на\s)", "поставь будильник"),
    (r"^(?:только|корка|колько|сколька|скока)\s+будет\b", "сколько будет"),
    (r"^(?:колько|стоек|скока)\s+(заряда|осталось)", r"сколько \1"),
    (r"^(?:сколько\s+ставишь|какая\s+ставишь|какой\s+кост\w+)$", "сколько осталось"),
    (r"^напомнив\s+", "напомни в "),
    (r"^(?:ты\s+пиши|типиши)\b", "запиши"),
    (r"^(?:до\s+бах|давах|давал|добавил\w*)\b", "добавь"),
    (r"^(?:от\s+мини|от\s+меня|от\s+мени)\b", "отмени"),
    (r"^что\s+меня\b", "что у меня"),
    (r"^сдать\s+", "создай "),
    (r"\bгугу\b", "гугл"),
    (r"^(?:тифли\s*режим|тифлижим|тихо\s+режим)$", "тихий режим"),
    (r"^(?:кто|кого)\s+ты\s+сказал", "что ты сказал"),
    (r"^(?:кого|какова)\s+заряд", "какой заряд"),
    (r"^где\s+загрузить\b", "перезагрузи"),
    (r"^выплучи\b", "выключи"),
    (r"^про\s+читай\b", "прочитай"),
    (r"\bза\s+метк", "заметк"),
    (r"\bгугл\s*к\w*мен\w*", "гугл документ"),
    (r"^админи\s*таймер\b", "отмени таймер"),
    (r"^(?:отмена|отмене|отменя)\s+выключени[яеи]\b", "отмени выключение"),
    (r"^(?:отмена|отмене|отменя)\s+перезагрузк[иеу]\b", "отмени перезагрузку"),
    (r"^(?:напомнив|напомнишь|напомнила|напоминаю)\b", "напомни"),
    (r"^(?:посчитает|посчитав|посчитала)\b", "посчитай"),
    (r"^(?:повторим|повторила)$", "повтори"),
)

# The words commands start with. A close misspelling of one of them, among the first words, may be repaired to it.
_VOCABULARY = frozenset("""
поставь таймер будильник напомни отмени сколько будет посчитай умножить разделить заряд батареи повтори выключи перезагрузи
компьютер запиши заметку заметки задачу задачи добавь встречу создай документ таблицу секундомер запусти открой закрой найди
включи убавь прибавь громкость яркость сделай скриншот сверни разверни заблокируй расписание прочитай допиши запомни забудь
тихий режим выключение перезагрузку выключения перезагрузка
""".split())
_FIRST_WORDS = 3
_CUTOFF = 0.78


def repair(text: str) -> str | None:
    """A likelier reading of the phrase, or None when there is nothing to offer."""
    norm = normalize(text)
    if not norm:
        return None
    fixed = norm
    for pattern, replacement in _READINGS:
        fixed = re.sub(pattern, replacement, fixed, count=1)
    words = fixed.split()
    for index, word in enumerate(words[:_FIRST_WORDS]):
        if word in _VOCABULARY or len(word) < 5 or word[0].isdigit():
            continue
        close = difflib.get_close_matches(word, _VOCABULARY, n=1, cutoff=_CUTOFF)
        if close:
            words[index] = close[0]
    fixed = " ".join(words)
    return fixed if fixed != norm else None
