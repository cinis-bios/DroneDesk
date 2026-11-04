"""Reusable parameter parsers: one implementation per kind of value.

Every media-seek phrasing ("на 3:14", "три минуты четырнадцать секунд",
"194 секунду", "с двадцать седьмой минуты", "на три четырнадцать") goes
through parse_timestamp; there is no per-phrase special case anywhere.

Parsers return None when they are not sure. The engine turns that into a
short clarifying question rather than guessing a number.
"""

from __future__ import annotations

import re

from .normalize import Token, as_int, normalize, tokenize

_HOUR = re.compile(r"^час(а|ов|у)?$")
_MINUTE = re.compile(r"^мин(ут[аыуе]?|\.)?$|^минут$")
_SECOND = re.compile(r"^сек(унд[аыуе]?|\.)?$|^секунд$")
_COLON = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")


def _unit(word: str) -> int | None:
    if _HOUR.match(word):
        return 3600
    if _MINUTE.match(word):
        return 60
    if _SECOND.match(word):
        return 1
    return None


def parse_timestamp(text: str) -> int | None:
    """A position in a media timeline, in seconds, or None if none is clearly stated."""
    norm = normalize(text)
    colon = _COLON.search(norm)
    if colon:
        a, b, c = colon.groups()
        if c is not None:
            return int(a) * 3600 + int(b) * 60 + int(c)
        return int(a) * 60 + int(b)

    tokens = tokenize(norm)
    total = 0.0
    found_unit = False
    bare: list[Token] = []
    for index, token in enumerate(tokens):
        unit = _unit(token.text)
        if unit is not None:
            previous = tokens[index - 1] if index > 0 else None
            if previous is not None and previous.is_number:
                total += (previous.number or 0) * unit
                if previous in bare:
                    bare.remove(previous)
            else:
                total += unit  # "на минуту" - one of the unit
            found_unit = True
        elif token.is_number:
            bare.append(token)

    if found_unit:
        return int(round(total)) if not bare else None
    # "на три четырнадцать": minutes then seconds, seconds under 60.
    if len(bare) == 2:
        minutes, seconds = as_int(bare[0].number), as_int(bare[1].number)
        if minutes is not None and seconds is not None and 0 <= seconds < 60:
            return minutes * 60 + seconds
    return None


def parse_duration(text: str) -> int | None:
    """A length of time ("на 10 секунд", "на полминуты") - same rules, but a bare
    single number with no unit is still ambiguous and returns None."""
    norm = normalize(text)
    if re.search(r"\bполминуты\b", norm):
        return 30
    return parse_timestamp(norm)


_HALVES = {"полчаса": 1800, "полминуты": 30}
_LEAD_PREP = {"через", "на", "за"}
_DAY_PART = {"утра": 0, "дня": 12, "вечера": 12, "ночи": 0}


def split_duration(text: str) -> tuple[int | None, str]:
    """A length of time and what is left of the phrase: "через 10 минут позвонить маме" -> (600, "позвонить маме"),
    "на пять минут" -> (300, ""). The length is a run of "<число> <единица>" pairs ("час тридцать минут" is not one:
    only "1 час 30 минут"), "полчаса", or a bare unit after через/на/за ("через час"). The words before and after the
    length are the rest, in the order said. (None, text) when no length is said."""
    tokens = tokenize(text)
    count = len(tokens)

    def step(i: int, bare_ok: bool) -> tuple[float, int] | None:
        if i >= count:
            return None
        token = tokens[i]
        if token.text in _HALVES:
            return float(_HALVES[token.text]), 1
        if token.is_number and i + 1 < count and _unit(tokens[i + 1].text) is not None:
            return (token.number or 0) * _unit(tokens[i + 1].text), 2  # type: ignore[operator]
        if bare_ok and _unit(token.text) is not None and i > 0 and tokens[i - 1].text in _LEAD_PREP:
            return float(_unit(token.text)), 1  # type: ignore[arg-type]
        return None

    for start in range(count):
        first = step(start, True)
        if first is None:
            continue
        total, end = first[0], start + first[1]
        while True:
            after = end + 1 if end < count and tokens[end].text == "и" else end
            more = step(after, False)
            if more is None:
                break
            total, end = total + more[0], after + more[1]
        cut_from = start - 1 if start > 0 and tokens[start - 1].text in _LEAD_PREP else start
        rest = [t.text for t in tokens[:cut_from] + tokens[end:]]
        return int(round(total)), " ".join(rest)
    return None, " ".join(t.text for t in tokens)


def clock_time(text: str) -> tuple[int, int, str] | None:
    """A time of day inside a phrase and what is left of it: "в 18:30 позвонить маме" -> (18, 30, "позвонить маме"),
    "на семь утра" -> (7, 0, ""), "в шесть тридцать вечера" -> (18, 30, ""). Only a form that cannot be anything else
    counts: with a colon, or with утра/дня/вечера/ночи after it ("в 5 раз" is not a time)."""
    norm = normalize(text)
    colon = re.search(r"(?:\b(?:в|на|к)\s+)?\b(\d{1,2}):(\d{2})\b(?:\s+(утра|дня|вечера|ночи))?", norm)
    if colon:
        hour, minute, part = int(colon.group(1)), int(colon.group(2)), colon.group(3)
        span, rest = colon.span(), norm
    else:
        tokens = tokenize(norm)
        found = None
        for i, token in enumerate(tokens):
            if not token.is_number or as_int(token.number) is None or i == 0 or tokens[i - 1].text not in ("в", "на", "к"):
                continue
            j = i + 1
            minute_token = tokens[j] if j < len(tokens) else None
            has_minute = minute_token is not None and minute_token.is_number and as_int(minute_token.number) is not None
            after = tokens[j + 1] if has_minute and j + 1 < len(tokens) else (tokens[j] if j < len(tokens) else None)
            if after is not None and after.text in _DAY_PART:
                found = (i, j + (2 if has_minute else 1), int(token.number), int(minute_token.number) if has_minute else 0,
                         after.text)
                break
        if found is None:
            return None
        first, last, hour, minute, part = found
        words = [t.text for t in tokens[:first - 1] + tokens[last:]]
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            return None
        return _with_day_part(hour, minute, part), minute, " ".join(words)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    rest = (norm[:span[0]] + " " + norm[span[1]:]).split()
    return _with_day_part(hour, minute, part), minute, " ".join(rest)


def _with_day_part(hour: int, minute: int, part: str | None) -> int:
    if part in ("вечера", "дня") and hour < 12:
        return hour + 12
    if part == "ночи" and hour == 12:
        return 0
    return hour


def format_number(value: float) -> str:
    """A result as it is read aloud: whole numbers as digits, fractions as "3 целых 5 десятых" (a voice reads that
    correctly; "3,5" it may read as "три запятая пять"), two decimal places at most."""
    if abs(value) >= 1e12:
        return "слишком большое число"
    value = round(value, 2)
    sign = "минус " if value < 0 else ""
    value = abs(value)
    whole = int(value)
    cents = round((value - whole) * 100)
    if cents == 0:
        return f"{sign}{whole}"
    tenths = cents % 10 == 0
    fraction = cents // 10 if tenths else cents
    unit = "десят" if tenths else "сот"
    one = fraction % 10 == 1 and fraction % 100 != 11
    whole_word = "целая" if whole % 10 == 1 and whole % 100 != 11 else "целых"
    return f"{sign}{whole} {whole_word} {fraction} {unit}{'ая' if one else 'ых'}"


def seconds_until(hour: int, minute: int, now: float) -> int:
    """From `now` (epoch seconds) to the next time the clock shows hour:minute: today if still ahead, else tomorrow."""
    import datetime as dt

    here = dt.datetime.fromtimestamp(now)
    target = here.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= here:
        target += dt.timedelta(days=1)
    return int((target - here).total_seconds())


def parse_level(text: str) -> int | None:
    """A 0..100 level ("на 30", "50 процентов", "тридцать"). First number wins."""
    for token in tokenize(text):
        value = as_int(token.number)
        if value is not None and 0 <= value <= 100:
            return value
    return None


# ----------------------------------------------------------------- keys

# How key names get spoken - Vosk writes them in Cyrillic, Whisper often in
# Latin. Coverage informed by Capricorn's list (MIT, see THIRD_PARTY_NOTICES.md).
_KEY_WORDS: dict[str, tuple[str, ...]] = {
    "win": ("вин", "винд", "винда", "виндовс", "виндоус", "виндоуз", "виндус", "win", "windows", "винды"),
    "ctrl": ("контрол", "контроль", "контрл", "ктрл", "ctrl", "control"),
    "alt": ("альт", "алт", "alt"),
    "shift": ("шифт", "shift"),
    "tab": ("таб", "табуляция", "tab"),
    "enter": ("энтер", "ентер", "enter", "ввод"),
    "esc": ("эскейп", "искейп", "эскейф", "эск", "esc", "escape"),
    "space": ("пробел", "space", "спейс"),
    "backspace": ("бэкспейс", "бекспейс", "backspace"),
    "delete": ("делит", "дилит", "делейт", "delete", "del"),
    "home": ("хоум", "home"),
    "end": ("энд", "end"),
    "pageup": ("пейджап",),
    "pagedown": ("пейдждаун",),
    "printscreen": ("принтскрин", "printscreen"),
    "left": ("влево", "лево", "налево", "left"),
    "right": ("вправо", "право", "направо", "right"),
    "up": ("вверх", "наверх", "up"),
    "down": ("вниз", "down"),
}
_WORD_TO_KEY = {word: key for key, words in _KEY_WORDS.items() for word in words}
_LETTERS = {
    "эй": "a", "а": "a", "би": "b", "бэ": "b", "си": "c", "цэ": "c", "ди": "d", "дэ": "d",
    "и": "e", "е": "e", "эф": "f", "джи": "g", "гэ": "g", "эйч": "h", "ха": "h", "ай": "i",
    "джей": "j", "кей": "k", "ка": "k", "эл": "l", "эль": "l", "эм": "m", "эн": "n", "оу": "o",
    "о": "o", "пи": "p", "пэ": "p", "кью": "q", "ар": "r", "эр": "r", "эс": "s", "ти": "t",
    "тэ": "t", "ю": "u", "у": "u", "ви": "v", "вэ": "v", "дабл": "w", "экс": "x", "икс": "x",
    "уай": "y", "игрек": "y", "зед": "z", "зет": "z", "зэ": "z",
    # The recogniser often keeps only the consonant of a spelled letter: "контрол ц" for "контрол цэ".
    "ц": "c", "в": "v", "з": "z", "б": "b", "д": "d",
}
_FILLER = {
    "нажми", "нажать", "зажми", "клавишу", "клавиши", "клавиша", "кнопку", "кнопки", "кнопка",
    "сочетание", "комбинацию", "плюс", "и", "на", "мне", "пожалуйста", "одновременно", "plus",
}


def parse_keys(text: str) -> list[str] | None:
    """["ctrl", "shift", "esc"] from "контрол шифт эскейп"; None if any word is not a key.

    Strict on purpose: pressing a combination the user did not say is worse
    than asking again.
    """
    tokens = tokenize(text)
    keys: list[str] = []
    i = 0
    while i < len(tokens):
        word = tokens[i].text
        if word in _FILLER:
            i += 1
            continue
        if word in _WORD_TO_KEY:
            keys.append(_WORD_TO_KEY[word])
        elif re.fullmatch(r"f\d{1,2}", word) and 1 <= int(word[1:]) <= 12:
            keys.append(word)
        elif word in _LETTERS:
            letter = _LETTERS[word]
            nxt = tokens[i + 1] if i + 1 < len(tokens) else None
            number = as_int(nxt.number) if nxt is not None else None
            if letter == "f" and number is not None and 1 <= number <= 12:
                keys.append(f"f{number}")  # "эф четыре" -> F4
                i += 1
            else:
                keys.append(letter)
        elif re.fullmatch(r"[a-z]", word):
            keys.append(word)
        elif tokens[i].is_number and as_int(tokens[i].number) is not None and 0 <= (as_int(tokens[i].number) or 0) <= 9:
            keys.append(str(as_int(tokens[i].number)))
        else:
            return None
        i += 1
    return keys or None
