"""English phrases -> the Russian command phrase the engine already knows.

The command engine (engine.py, workspace.py, productivity.py) is one tested piece of Russian grammar: which tool runs, its
arguments, its questions, its safety. The English version does not get a second engine that could drift from it: an
English phrase is rewritten into the canonical Russian phrase of the same command ("set a timer for five minutes" ->
"поставь таймер на 5 минут") and the engine does the rest. What the user says in their own words (what to remind about,
what to search for, the text to type) is passed through untouched.

Only whole phrases are rewritten: a phrase none of the rules below claims is no command (`to_russian` returns None) and
goes to the language model, in English. No word-by-word translation, no guessing.
"""

from __future__ import annotations

import re
from typing import Callable

# ---------------------------------------------------------------- normalising what the recogniser wrote

_CONTRACTIONS = (
    (r"\bwhat's\b", "what is"), (r"\bit's\b", "it is"), (r"\bthat's\b", "that is"), (r"\bwho's\b", "who is"),
    (r"\bi'm\b", "i am"), (r"\byou're\b", "you are"), (r"\bdon't\b", "do not"), (r"\bdoesn't\b", "does not"),
    (r"\bcan't\b", "cannot"), (r"\bwon't\b", "will not"), (r"\blet's\b", "let us"), (r"\bhow's\b", "how is"),
    (r"\bwhere's\b", "where is"), (r"\bthere's\b", "there is"), (r"\bi'd\b", "i would"), (r"\bi've\b", "i have"),
    (r"\bo'clock\b", "oclock"), (r"\btoday's\b", "today"), (r"\bp\.m\.", "pm"), (r"\ba\.m\.", "am"),
    # the same without the apostrophe: the assistant's own normalising (commands/normalize.py) drops it first
    (r"\bwhats\b", "what is"), (r"\bthats\b", "that is"), (r"\bwhos\b", "who is"), (r"\bim\b", "i am"),
    (r"\byoure\b", "you are"), (r"\bdont\b", "do not"), (r"\bdoesnt\b", "does not"), (r"\bcant\b", "cannot"),
    (r"\bwont\b", "will not"), (r"\blets\b", "let us"), (r"\bhows\b", "how is"), (r"\bwheres\b", "where is"),
    (r"\btheres\b", "there is"), (r"\bive\b", "i have"), (r"\bisnt\b", "is not"), (r"\boclock\b", "oclock"),
)
_FILLERS = re.compile(r"^(?:(?:hey|hi|ok|okay|so|um|uh|well|please|could you|can you|would you|will you|i want you to|"
                      r"i need you to|i would like you to|go ahead and|just)\s+)+")
_TAIL_FILLERS = re.compile(r"(?:\s+(?:please|for me|now|right now|thanks|thank you))+$")

_UNITS = {"zero": 0, "oh": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
          "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
          "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_ORDINAL_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
                  "ninth": 9, "tenth": 10, "twentieth": 20, "thirtieth": 30}
_NUMBER_WORD = "|".join(sorted([*_UNITS, *_TENS, "hundred", "thousand"], key=len, reverse=True))
_NUMBER_RUN = re.compile(rf"\b(?:(?:{_NUMBER_WORD})(?:[\s-]+(?:and[\s-]+)?(?={_NUMBER_WORD}))?)+\b")


def _run_value(words: list[str]) -> int | None:
    total, current = 0, 0
    for w in words:
        if w in _UNITS:
            current += _UNITS[w]
        elif w in _TENS:
            current += _TENS[w]
        elif w == "hundred":
            current = (current or 1) * 100
        elif w == "thousand":
            total += (current or 1) * 1000
            current = 0
        else:
            return None
    return total + current


def numbers_to_digits(text: str) -> str:
    """"twenty five minutes" -> "25 minutes", "seven thirty" -> "7 30" (two runs: a clock reading stays two numbers)."""
    def swap(m: re.Match[str]) -> str:
        words = [w for w in re.split(r"[\s-]+", m.group(0)) if w and w != "and"]
        # "seven thirty" / "nine fifteen": a unit followed by tens is a clock reading, not 37
        out, run = [], []
        for w in words:
            if run and w in _TENS and run[-1] in _UNITS and _UNITS[run[-1]] < 13 and len(run) == 1:
                out.append(run)
                run = []
            if run and w in _UNITS and run[-1] in _UNITS:
                out.append(run)
                run = []
            run.append(w)
        if run:
            out.append(run)
        values = [_run_value(r) for r in out]
        if any(v is None for v in values):
            return m.group(0)
        return " ".join(str(v) for v in values)
    # "the next one", "this one", "the second one": a pronoun, not the number 1
    text = re.sub(r"\b(next|this|that|the|which|last|previous|first|second|third|another|any|no|every|some|other) one\b",
                  "\\1 o\x00ne", text)  # split inside the word, so the number pattern cannot see it
    return _NUMBER_RUN.sub(swap, text).replace("o\x00ne", "one")


def normalize_en(text: str) -> str:
    t = text.lower().strip()
    t = t.replace("’", "'").replace("‘", "'")
    # the apostrophe turned into a space by an earlier normalising ("what s the date", "don t"): put it back
    t = re.sub(r"\b(what|that|who|it|there|here|how|where|let|today) s\b", r"\1's", t)
    t = re.sub(r"\b(don|doesn|can|won|isn|aren|didn|wasn|couldn|shouldn|wouldn) t\b", r"\1't", t)
    t = re.sub(r"\bi m\b", "i'm", t)
    t = re.sub(r"\b(you|we|they) re\b", r"\1're", t)
    t = re.sub(r"\b(i|you|we|they) (ve|ll|d)\b", r"\1'\2", t)
    t = re.sub(r"\bo clock\b", "o'clock", t)
    for pattern, repl in _CONTRACTIONS:
        t = re.sub(pattern, repl, t)
    t = re.sub(r"(\d)\s*%", r"\1 percent", t)
    t = re.sub(r"[^\w\s:'.,-]+", " ", t)
    t = re.sub(r"(?<!\d)[.,]|[.,](?!\d)", " ", t)
    t = re.sub(r"(?<!\d)-|-(?!\d)", " ", t)
    t = re.sub(r"(?<!\d):|:(?!\d)", " ", t)
    t = t.replace("'", "")
    t = re.sub(r"\s+", " ", t).strip()
    t = numbers_to_digits(t)
    t = re.sub(r"\b(\d+) (\d+)(?= ?(?:am|pm)\b)", r"\1:\2", t)  # "7 30 pm"
    for _ in range(3):
        t = _FILLERS.sub("", t)
        t = _TAIL_FILLERS.sub("", t)
    return re.sub(r"\s+", " ", t).strip()


# ---------------------------------------------------------------- durations, clock times, days

_UNIT_RU = (
    (r"seconds?|secs?", "секунд"), (r"minutes?|mins?", "минут"), (r"hours?|hrs?", "часов"), (r"days?", "дней"),
)
_UNIT = r"(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)"
DURATION = rf"(?:(?:an? )?(?:half an hour|quarter of an hour|hour and a half|minute and a half)|" \
           rf"\d+(?:[.,]\d+)? and a half {_UNIT}|(?:(?:an?|\d+(?:[.,]\d+)?) {_UNIT}(?: (?:and )?)?)+)"


def duration_ru(text: str) -> str | None:
    """"5 minutes" -> "5 минут", "an hour and a half" -> "90 минут", "1 hour 30 minutes" -> "1 часов 30 минут" (the engine
    reads the number and the stem, not the case)."""
    t = text.strip()
    fixed = {"half an hour": "30 минут", "a half an hour": "30 минут", "quarter of an hour": "15 минут",
             "a quarter of an hour": "15 минут", "an hour and a half": "90 минут", "hour and a half": "90 минут",
             "a minute and a half": "90 секунд", "minute and a half": "90 секунд"}
    if t in fixed:
        return fixed[t]
    m = re.fullmatch(rf"(\d+) and a half ({_UNIT})", t)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        if unit.startswith("h"):
            return f"{n * 60 + 30} минут"
        if unit.startswith("m"):
            return f"{n * 60 + 30} секунд"
        return None
    parts = re.findall(rf"(an?|\d+(?:[.,]\d+)?) ({_UNIT})", t)
    if not parts or re.sub(rf"(?:an?|\d+(?:[.,]\d+)?) {_UNIT}|\band\b|\s", "", t):
        return None
    out = []
    for number, unit in parts:
        n = "1" if number in ("a", "an") else number.replace(".", ",")
        for pattern, ru in _UNIT_RU:
            if re.fullmatch(pattern, unit):
                out.append(f"{n} {ru}")
    return " ".join(out)


_PART = r"(?:in the morning|in the afternoon|in the evening|at night|tonight|this morning|this afternoon|this evening)"
CLOCK = rf"(?:noon|midday|midnight|half past \d+|(?:a )?quarter (?:past|to) \d+|\d+ (?:past|to) \d+|" \
        rf"\d{{1,2}}(?::\d{{2}})?(?: ?(?:am|pm))?(?: oclock)?(?: {_PART})?)"


def clock_24(text: str) -> str | None:
    """"7:30 pm" -> "19:30", "seven in the morning" -> "7:00", "half past six" -> "6:30", "noon" -> "12:00"."""
    t = text.strip()
    if t in ("noon", "midday"):
        return "12:00"
    if t == "midnight":
        return "0:00"
    m = re.fullmatch(r"half past (\d+)", t)
    if m:
        h, mm = int(m.group(1)), 30
    else:
        m = re.fullmatch(r"(?:a )?quarter (past|to) (\d+)", t) or re.fullmatch(r"(\d+) (past|to) (\d+)", t)
        if m and len(m.groups()) == 2:
            direction, h = m.group(1), int(m.group(2))
            mm = 15 if direction == "past" else 45
            h = h if direction == "past" else h - 1
        elif m:
            minutes, direction, h = int(m.group(1)), m.group(2), int(m.group(3))
            if minutes >= 60:
                return None
            mm = minutes if direction == "past" else 60 - minutes
            h = h if direction == "past" else h - 1
        else:
            m = re.fullmatch(rf"(\d{{1,2}})(?::(\d{{2}}))?(?: ?(am|pm))?(?: oclock)?(?: ({_PART}))?", t)
            if not m:
                return None
            h, mm = int(m.group(1)), int(m.group(2) or 0)
            ampm, part = m.group(3), m.group(4) or ""
            if ampm == "pm" or (not ampm and ("afternoon" in part or "evening" in part)):
                h += 12 if h < 12 else 0
            elif not ampm and ("night" in part) and 6 <= h < 12:
                h += 12  # "nine at night" is 21:00, "two at night" stays 2:00
            elif ampm == "am" and h == 12:
                h = 0
            if mm >= 60:
                return None
    h %= 24
    if not 0 <= h <= 23:
        return None
    return f"{h}:{mm:02d}"


_WEEKDAYS = {"monday": "в понедельник", "tuesday": "во вторник", "wednesday": "в среду", "thursday": "в четверг",
             "friday": "в пятницу", "saturday": "в субботу", "sunday": "в воскресенье"}
_WEEKDAYS_FOR = {"monday": "понедельник", "tuesday": "вторник", "wednesday": "среду", "thursday": "четверг",
                 "friday": "пятницу", "saturday": "субботу", "sunday": "воскресенье"}
_EVERY = {"monday": "каждый понедельник", "tuesday": "каждый вторник", "wednesday": "каждую среду",
          "thursday": "каждый четверг", "friday": "каждую пятницу", "saturday": "каждую субботу",
          "sunday": "каждое воскресенье"}
DAY = r"(?:today|tomorrow|the day after tomorrow|(?:on |this |next )?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))"


def day_ru(text: str) -> str | None:
    t = text.strip()
    if t == "today":
        return "сегодня"
    if t == "tomorrow":
        return "завтра"
    if t == "the day after tomorrow":
        return "послезавтра"
    m = re.fullmatch(r"(?:on |this |next )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)", t)
    return _WEEKDAYS[m.group(1)] if m else None


def when_ru(text: str) -> str | None:
    """"tomorrow at 7 pm" -> "завтра в 19:00", "at 6:30" -> "в 6:30", "on friday at 10" -> "в пятницу в 10:00"."""
    t = text.strip()
    m = re.fullmatch(rf"(?:({DAY}) )?(?:at |by )?({CLOCK})(?: ({DAY}))?", t)
    if m and (m.group(1) or m.group(3) or t.startswith(("at ", "by ")) or re.search(r"am|pm|oclock|noon|midnight|past|to|:", t)):
        clock = clock_24(m.group(2))
        if clock is None:
            return None
        day = m.group(1) or m.group(3)
        day_text = day_ru(day) if day else ""
        if day and day_text is None:
            return None
        return f"{day_text} в {clock}".strip()
    day = day_ru(t)
    return day


# ---------------------------------------------------------------- names

NAMES_EN: dict[str, tuple[str, ...]] = {
    "uzi": ("uzi", "oozie", "oozi", "uzzi", "uzzy", "uzy", "oozy", "uzi doorman", "woozy"),
    "n": ("n", "en", "enn", "serial designation n", "hey n"),
    "v": ("v", "vee", "vi", "serial designation v", "hey v"),
    "j": ("j", "jay", "jey", "serial designation j", "hey j"),
    "cyn": ("cyn", "cin", "sin", "sinn", "cynn", "cynthia", "seen"),
}
_NAME_RU = {"uzi": "узи", "n": "эн", "v": "ви", "j": "джей", "cyn": "син"}


def drone_of(name: str) -> str | None:
    n = name.strip()
    for drone, forms in NAMES_EN.items():
        if n in forms:
            return drone
    return None


# ---------------------------------------------------------------- places the user names in English

_PLACES = {
    "the browser": "браузер", "browser": "браузер", "my browser": "браузер", "the internet": "браузер",
    "downloads": "папку загрузок", "the downloads": "папку загрузок", "downloads folder": "папку загрузок",
    "the downloads folder": "папку загрузок", "my downloads": "папку загрузок",
    "documents": "папку документы", "my documents": "папку документы", "documents folder": "папку документы",
    "the documents folder": "папку документы",
    "desktop folder": "папку рабочий стол", "the desktop folder": "папку рабочий стол",
    "pictures": "папку изображения", "pictures folder": "папку изображения", "my pictures": "папку изображения",
    "music folder": "папку музыка", "videos folder": "папку видео",
    "settings": "параметры", "the settings": "параметры", "windows settings": "параметры",
    "recycle bin": "корзину", "the recycle bin": "корзину", "trash": "корзину", "the trash": "корзину",
    "file explorer": "проводник", "explorer": "проводник", "the file explorer": "проводник", "my computer": "проводник",
    "calculator": "калькулятор", "the calculator": "калькулятор", "notepad": "блокнот", "task manager": "диспетчер задач",
    "the task manager": "диспетчер задач", "control panel": "панель управления", "paint": "paint",
    "yandex music": "яндекс музыку",
}


def place_ru(name: str) -> str:
    """A place the user names in English that the catalog knows by its Russian name ("the downloads folder" -> "папку
    загрузок"); any other name (an app, a site) is passed as it is: the catalog knows "telegram", "youtube", "discord"."""
    n = name.strip()
    if n in _PLACES:
        return _PLACES[n]
    bare = re.sub(r"^(?:the|my|a|an) ", "", n)
    return _PLACES.get(bare, bare)


# ---------------------------------------------------------------- the rules

def _calc(expr: str) -> str | None:
    t = f" {expr.strip()} "
    for en, ru in ((" plus ", " плюс "), (" minus ", " минус "), (" times ", " умножить на "),
                   (" multiplied by ", " умножить на "), (" divided by ", " разделить на "), (" over ", " разделить на "),
                   (" x ", " умножить на ")):
        while en in t:
            t = t.replace(en, ru)
    t = t.strip()
    if re.search(r"[a-z]", t) or not re.search(r"\d", t) or not re.search(r"плюс|минус|умножить|разделить", t):
        return None
    return f"сколько будет {t}"


def _seek(amount: str) -> str | None:
    """"3:14" / "3 minutes 14 seconds" / "minute 27" after "go to"."""
    a = amount.strip()
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", a):
        return f"поставь на {a}"
    m = re.fullmatch(r"(?:the )?(\d+)(?:st|nd|rd|th)? minute|minute (\d+)", a)
    if m:
        return f"начни с {m.group(1) or m.group(2)} минуты"
    d = duration_ru(a)
    return f"перемотай на {d}" if d else None


_KEYS = {"control": "ctrl", "ctrl": "ctrl", "shift": "shift", "alt": "alt", "escape": "esc", "esc": "esc",
         "windows": "win", "win": "win", "tab": "tab", "enter": "enter", "return": "enter", "space": "space",
         "spacebar": "space", "delete": "delete", "backspace": "backspace", "up": "up", "down": "down", "left": "left",
         "right": "right", "home": "home", "end": "end", "pageup": "pageup", "pagedown": "pagedown"}


def _press(keys: str) -> str | None:
    keys = keys.replace("page up", "pageup").replace("page down", "pagedown")
    out = []
    for w in re.sub(r"\b(?:and|plus|then|key|keys|the)\b", " ", keys).split():
        if w in _KEYS:
            out.append(_KEYS[w])
        elif re.fullmatch(r"f\d{1,2}|[a-z0-9]", w):
            out.append(w)
        else:
            return None
    return f"нажми {' '.join(out)}" if out else None


def _alarm(when: str) -> str | None:
    w = when_ru(when)
    if not w:
        return None
    return "поставь будильник на " + (w[2:] if w.startswith("в ") else w.replace(" в ", " на ", 1))


def _every(when: str | None, clock: str, what: str) -> str | None:
    c = clock_24(clock)
    if not c or not what.strip():
        return None
    if when is None or when in ("weekday", "workday", "working day"):
        lead = "по будням"
    elif when in ("day", "single day"):
        lead = "каждый день"
    else:
        lead = _EVERY[when]
    return f"{lead} в {c} напоминай {what.strip()}"


def _meeting(kind: str, when: str, who: str | None) -> str | None:
    w = when_ru(when)
    if not w:
        return None
    what = "созвон" if kind == "call" else "встречу"
    return f"добавь {what} {w}" + (f" с {who.strip()}" if who else "")


def _agenda(d: str) -> str | None:
    if d in ("today", "tomorrow", "the day after tomorrow"):
        return f"что у меня {day_ru(d)}"
    m = re.fullmatch(r"(?:on |this |next )?(monday|tuesday|wednesday|thursday|friday|saturday|sunday)", d)
    return f"расписание на {_WEEKDAYS_FOR[m.group(1)]}" if m else None


def _switch(who: str | None) -> str | None:
    if who is None:
        return "смени персонажа"
    drone = drone_of(re.sub(r"^(?:to |the )", "", who.strip()))
    return f"переключись на {_NAME_RU[drone]}" if drone else None


def _rules_phrase(text: str | None) -> str | None:
    """"never delete files" -> "никогда не удаляй файлы"; an attempt to loosen keeps its meaning (it is refused)."""
    from ..rules_voice import english_phrase

    return english_phrase(text or "")


_NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10, "fifteen": 15,
                 "twenty": 20, "thirty": 30, "forty": 40, "forty five": 45, "sixty": 60, "ninety": 90}


def _repeat_ru(g) -> str | None:
    """"every 10 minutes take a screenshot" -> "каждые 10 минут сделай скриншот"; "every half hour remind me to drink water"
    -> "каждые полчаса напоминай drink water" (the user's own words of a reminder stay as they were said)."""
    unit, rest = (g["unit"], g["rest"]) if g["unit"] else (g["unit1"], g["rest1"])
    if not unit or not rest:
        return None
    if g["unit"]:
        n = g["n"] or "1"
        count = int(n) if n.isdigit() else _NUMBER_WORDS.get(n, 0)
        if not count:
            return None
        every = f"{count} " + {"m": "минут", "h": "часов", "s": "секунд"}[unit[0]]
    else:
        every = {"minute": "минуту", "hour": "час"}.get(unit, "полчаса")
    remind = re.fullmatch(r"remind me (?:to |about |of |that )?(?P<what>.+)", rest)
    if remind:
        return f"каждые {every} напоминай {remind.group('what')}"
    ru = _command_ru(rest)
    return f"каждые {every} {ru}" if ru else None


def _with(prefix: str, value: str | None, suffix: str = "") -> str | None:
    return f"{prefix}{value.strip()}{suffix}" if value and value.strip() else None


def _pair(template: str, a: str | None, b: str | None) -> str | None:
    return template.format(a.strip(), b.strip()) if a and b and a.strip() and b.strip() else None


_GOOGLE_RU = {"google drive": "гугл диск", "drive": "гугл диск", "gmail": "gmail", "mail": "gmail", "email": "gmail",
              "google calendar": "гугл календарь", "calendar": "гугл календарь", "google docs": "гугл документы",
              "docs": "гугл документы", "google sheets": "гугл таблицы", "sheets": "гугл таблицы", "google": "гугл",
              "the internet": "интернет", "web search": "интернет", "memory": "память", "the local model": "нейросеть",
              "the language model": "нейросеть"}
_FILE_RU = {"document": "документ", "doc": "документ", "file": "файл", "pdf": "pdf", "presentation": "презентацию",
            "spreadsheet": "таблицу", "table": "таблицу", "report": "отчет", "word document": "документ word",
            "excel file": "таблицу", "excel spreadsheet": "таблицу"}
_FILE = r"(?:word document|excel (?:file|spreadsheet)|document|doc|file|pdf|presentation|spreadsheet|table|report)"


def _service(name: str | None) -> str | None:
    n = re.sub(r"^(?:the|my) ", "", (name or "").strip())
    return _GOOGLE_RU.get(n)


def _toggle(verb: str, what: str | None) -> str | None:
    service = _service(what)
    if service is None:
        return None
    ru = {"turn on": "включи", "enable": "включи", "switch on": "включи", "connect": "подключи",
          "turn off": "отключи", "disable": "отключи", "switch off": "отключи", "disconnect": "отключи"}[verb]
    return f"{ru} {service}"


def _find_file(last: str | None, kind: str, what: str | None) -> str:
    word = _FILE_RU[kind]
    lead = "последний " if last and kind not in ("presentation", "spreadsheet", "table", "excel file", "excel spreadsheet") \
        else "последнюю " if last else ""
    return f"найди {lead}{word}" + (f" {what.strip()}" if what and what.strip() else "")


class _G:
    """The match's groups by name, None for one that took no part; first(a, b) is the first that did."""

    def __init__(self, m: re.Match[str]) -> None:
        self.d = m.groupdict()
        self.whole = m.group(0)

    def __getitem__(self, name: str) -> str | None:
        return self.d.get(name)

    def first(self, *names: str) -> str | None:
        for n in names:
            if self.d.get(n):
                return self.d[n]
        return None


Builder = Callable[[_G], "str | None"]
_APP_VERB = r"(?:open|launch|start|run|go to|show me|show|bring up|pull up|fire up)"
_CLOSE_VERB = r"(?:close|quit|exit|kill)"
_RAW_RULES: tuple[tuple[str, "str | Builder"], ...] = (
    # assistant
    (r"(?:stop|enough|shut up|be quiet|quiet|hush|stop talking|never mind|nevermind|cancel that|that is enough)", "стоп"),
    (r"(?:good ?bye|bye|bye bye|see you|see you later|see ya|good night)", "пока"),
    (r"(?:go to sleep|sleep|stop listening|take a rest|rest|go rest|nap)", "спи"),
    # docs/V3_PLAN.md Part F: the journal in words (F6) and rules by voice (F3, dronedesk/rules_voice.py)
    (r"(?:what (?:did|have) you (?:do|done|get done|been doing)|what did you run)(?: today| so far(?: today)?| today so far)?|"
     r"(?:show|open|read)(?: me)? (?:your |the |my )?(?:activity(?: log)?|journal|action log)", "что ты сегодня сделала"),
    (r"(?P<all>(?:allow|permit|do|run|never|stop|turn|disable|remove|always|ask|switch|enable|use|go|you)\b.*)",
     lambda g: _rules_phrase(g["all"])),
    # F4: watches and repeats (dronedesk/watches.py)
    (r"(?:what are you (?:watching|keeping an eye on|repeating|tracking)|(?:list|show)(?: me)? (?:your |my |the )?(?:watches|repeats))",
     "что ты отслеживаешь"),
    (r"(?:stop|quit) (?:watching|tracking)(?: (?P<w>.+))?|(?:stop|cancel|remove) (?:all )?(?:the |my )?(?:watch(?:es)?|repeats?)"
     r"(?: (?:for |on )?(?P<w2>.+))?|stop reminding me (?:to |about |of )?(?P<w3>.+)",
     lambda g: "перестань следить" + (f" за {g.first('w', 'w2', 'w3')}" if g.first("w", "w2", "w3") else "")),
    (r"(?:tell|let) me (?:know )?when (?:the |my |a |this )?downloads? (?:finishes|is (?:done|finished|complete|over)|completes|ends)"
     r"|(?:tell|let) me (?:know )?when (?:it|the file) (?:finishes|is done) downloading", "скажи когда закончится загрузка"),
    (r"(?:tell|let) me (?:know )?when (?:a |any )?(?:new )?file (?:appears|shows up|lands|arrives|comes) in (?:the |my )?(?P<w>.+?)(?: folder)?",
     lambda g: _with("скажи когда в папке ", g["w"], " появится файл")),
    (r"(?:watch|monitor|keep an eye on) (?:the |my )?(?:folder (?P<w>.+)|(?P<w2>.+?) folder|"
     r"(?P<w3>downloads|desktop|documents|pictures|music|videos))",
     lambda g: _with("следи за папкой ", g.first("w", "w2", "w3"))),
    (r"every (?P<n>\d+|a|an|one|two|three|four|five|six|ten|fifteen|twenty|thirty|forty|forty five|sixty|ninety) "
     r"(?P<unit>minutes?|hours?|seconds?) (?P<rest>.+)|every (?P<unit1>minute|hour|half hour|half an hour) (?P<rest1>.+)",
     lambda g: _repeat_ru(g)),
    (r"(?:help|what can you do|what do you do|list (?:of |the )?commands|what commands (?:are there|do you know|do you have)|"
     r"what are your commands)", "что ты умеешь"),
    (r"(?:what time is it(?: now)?|what is the time|tell me the time|time|do you have the time|the time)", "который час"),
    (r"(?:what is the date|what is (?:the date )?today|what day is it(?: today)?|what is today date|what date is it|"
     r"tell me the date|the date|today date|date)", "какое сегодня число"),
    (r"(?:switch|change|swap)(?: (?:the )?(?:character|drone|avatar))?(?: to (?P<who>.+))?", lambda g: _switch(g["who"])),
    (r"(?:become|summon|let me talk to|give me|i want to talk to|bring me|bring back) (?P<who>.+)",
     lambda g: _switch(g["who"]) if drone_of(g["who"]) else None),
    (r"(?:repeat|repeat that|say that again|say it again|what did you say|come again|pardon|sorry what)", "повтори"),
    (r"(?:quiet mode|silent mode|text only|text mode|answer in text(?: only)?|no voice|mute yourself|stop speaking out loud|"
     r"be silent|reply in text)", "тихий режим"),
    (r"(?:speak out loud|talk out loud|speak aloud|voice mode|use your voice|talk again|speak again|voice on|unmute yourself)",
     "говори вслух"),
    (r"(?:speak|talk) (?:louder|up)|louder voice", "говори громче"),
    (r"(?:speak|talk) (?:quieter|softer|more quietly|more softly|lower)|quieter voice", "говори тише"),
    (r"(?:are you real|are you a real (?:drone|robot)|are you even real)", "ты настоящая"),
    (r"(?:who is (?:the )?best|who is better|who is the best drone|which drone is (?:the )?best)", "кто лучше"),
    (r"(?:tell me a secret|tell me your secret|do you have a secret|any secrets)", "расскажи секрет"),
    (r"(?:sing|sing a song|sing something|sing for me|sing me a song)", "спой"),
    (r"forget (?:our|this|the) (?:conversation|chat|talk)", "забудь наш разговор"),
    # productivity (commands/productivity.py): before the plainer "remember", "find" and "open" rules below
    (r"(?:what|which|show|list|read)(?: are)?(?: me)?(?: all)?(?: my| the)? reminders(?: do i have)?(?: (?:for )?(?P<d>today|tomorrow))?",
     lambda g: "какие у меня напоминания" + (f" {day_ru(g['d'])}" if g["d"] else "")),
    (r"(?:do i have |are there )?(?:any )?overdue (?:reminders|tasks)", "какие у меня просроченные напоминания"),
    (r"(?:cancel|delete|remove) (?:the |my )?(?P<which>last|next|latest) reminder",
     lambda g: f"отмени {'ближайшее' if g['which'] == 'next' else 'последнее'} напоминание"),
    (rf"snooze(?: it| that| the reminder)?(?: (?:for|by) (?P<d>{DURATION}))?|remind me later",
     lambda g: "отложи напоминание" + (f" на {duration_ru(g['d'])}" if g["d"] and duration_ru(g["d"]) else "")),
    (r"(?:i did it|i have done it|mark (?:it |that )?(?:as )?(?:done|complete|completed)|it is done)", "отметь как выполненное"),
    (r"(?:what are my tasks|what do i have to do|what is on my plate) (?:for )?(?P<d>today|tomorrow)",
     lambda g: f"какие у меня задачи {day_ru(g['d'])}"),
    (r"(?:good morning|morning)(?: to you| everyone)?|(?:give me |read me |tell me )?(?:the |my )?morning (?:brief|briefing|summary|report)",
     "утренняя сводка"),
    (r"(?:sum up|summari[sz]e|wrap up) (?:the |my )?day|(?:the |my )?daily summary|what did i do today|end of day summary",
     "подведи итоги дня"),
    (r"(?:check|show|open)(?: me)? (?:my |the )?(?:calendar|schedule)(?: for (?P<d>today|tomorrow))?",
     lambda g: "проверь мой календарь" + (f" на {day_ru(g['d'])}" if g["d"] else "")),
    (r"(?:do i have|is there|find)(?: any| some)? free time(?: (?P<w>today|tomorrow|this afternoon|in the morning|in the evening))?|"
     r"when am i free(?: (?P<w2>today|tomorrow))?",
     lambda g: "есть свободное время" + {None: "", "today": " сегодня", "tomorrow": " завтра", "this afternoon": " после обеда",
                                          "in the morning": " утром", "in the evening": " вечером"}[g.first("w", "w2")]),
    (r"(?:what|which|show|list)(?: me)?(?: are)?(?: my| the)? (?:connected )?(?:services|connections|integrations)(?: are connected)?",
     "покажи подключенные сервисы"),
    (r"(?P<verb>turn on|enable|switch on|connect|turn off|disable|switch off|disconnect) (?P<what>.+)",
     lambda g: _toggle(g["verb"], g["what"])),
    (r"(?:do i have|are there|did i get|any)(?: any)?(?: new| unread)? (?:emails|email|mail|messages in my mail)|"
     r"check (?:my )?(?:email|mail|inbox)|(?:any )?new (?:emails|mail)", "есть ли у меня новые письма"),
    (r"(?:find|show|search for)(?: me)?(?: the)?(?: last| latest)? (?:email|mail|message)s? from (?P<who>.+)",
     lambda g: _with("найди письмо от ", g["who"])),
    (r"(?:find|show)(?: me)?(?: the)?(?: last| latest)? (?:email|mail)s? with (?:an? )?(?P<k>pdf|attachment|file|spreadsheet|document)",
     lambda g: "найди письмо с " + {"pdf": "pdf", "attachment": "вложением", "file": "файлом", "spreadsheet": "таблицей",
                                     "document": "документом"}[g["k"]]),
    (r"(?:draft|write|prepare)(?: me)?(?: a)? (?:reply|answer|response)(?: to (?:this|the|that|the last) (?:email|mail|letter))?|"
     r"reply to (?:this|the|that|the last) (?:email|mail)", "подготовь ответ на письмо"),
    (r"send (?:the|this|my) (?:draft|reply|email|answer)", "отправь черновик"),
    (r"(?:read|open|show)(?: me)?(?: the| this)?(?: last| latest)? (?:email|mail|letter)", "прочитай последнее письмо"),
    (r"(?:summari[sz]e|sum up) (?:the|this|that|the last) (?:email|mail|letter)|what is (?:the|this|that) (?:email|mail) about",
     "перескажи письмо"),
    (r"remember (?:that )?(?P<name>[\w\- ]{2,40}?) is my project(?: (?:about|for) (?P<about>.+))?",
     lambda g: f"запомни что {g['name']} мой проект" + (f" {g['about']}" if g["about"] else "")),
    (r"(?:open|show|launch) (?:my |the )?project (?P<name>.+)", lambda g: _with("открой проект ", g["name"])),
    (r"(?:what do you remember|show (?:me )?(?:your|my) memory|what is (?:in your memory|saved))", "что ты помнишь"),
    (r"(?:delete|forget|erase) (?:the )?last (?:saved )?memory", "удали последнее воспоминание"),
    (r"(?:delete|erase) (?:the )?memory (?:about|of) (?P<about>.+)", lambda g: _with("удали воспоминание про ", g["about"])),
    (rf"(?:find|search for|look for|where is)(?: me)?(?: my)?(?: the)?(?P<last> last| latest| newest)? (?P<kind>{_FILE})"
     rf"(?: (?:called|named|about))?(?: (?P<what>.+))?", lambda g: _find_file(g["last"], g["kind"], g["what"])),
    (rf"open (?:the |my )?(?P<kind>{_FILE}) about (?P<what>.+)", lambda g: f"открой {_FILE_RU[g['kind']]} про {g['what']}"),
    (r"show (?:it|me|the file|that file|this file)(?: to me)? in (?:the |its )?folder|show (?:it )?in (?:the )?folder|"
     r"open (?:the |its )?folder(?: (?:with it|where it is))?|where is (?:it|the file|that file)(?: saved)?", "покажи в папке"),
    (r"(?:summari[sz]e|sum up) (?:the|this|that|my) (?:document|file)|what is (?:the|this) (?:document|file) about",
     "перескажи документ"),
    # power
    (r"(?:shut ?down|turn off|power off|switch off) (?:the |my )?(?:computer|pc|laptop)|shut ?down", "выключи компьютер"),
    (r"(?:restart|reboot) (?:the |my )?(?:computer|pc|laptop)|restart|reboot", "перезагрузи компьютер"),
    (r"(?:cancel|abort|stop) (?:the )?(?:shut ?down|power off)", "отмени выключение"),
    (r"(?:cancel|abort|stop) (?:the )?(?:restart|reboot)", "отмени перезагрузку"),
    # timers, alarms, reminders
    (rf"(?:(?:set|start|put|make|create|run) )?(?:a |the |an )?timer (?:for |of )?(?P<d>{DURATION})|"
     rf"(?:(?:set|start) )?(?:a )?(?P<d2>{DURATION}) timer",
     lambda g: _with("поставь таймер на ", duration_ru(g.first("d", "d2") or ""))),
    (r"(?:set|start|put|make|create) (?:a |the )?timer|timer", "поставь таймер"),
    (rf"(?:remind me|set a reminder) in (?P<d>{DURATION}) (?:to |about |that )?(?P<what>.+)|"
     rf"in (?P<d2>{DURATION}) remind me (?:to |about |that )?(?P<what2>.+)|"
     rf"remind me (?:to |about |that )?(?P<what3>.+?) in (?P<d3>{DURATION})",
     lambda g: _pair("напомни через {} {}", duration_ru(g.first("d", "d2", "d3") or ""), g.first("what", "what2", "what3"))),
    (rf"(?:remind me|set a reminder) (?P<w>(?:{DAY} )?(?:at |by )?{CLOCK}(?: {DAY})?|{DAY}) (?:to |about |that )?(?P<what>.+)|"
     rf"remind me (?:to |about |that )?(?P<what2>.+?) (?P<w2>(?:{DAY} )?(?:at |by ){CLOCK}(?: {DAY})?|{DAY}(?: at {CLOCK})?)",
     lambda g: _pair("напомни {} {}", when_ru(g.first("w", "w2") or ""), g.first("what", "what2"))),
    (r"remind me(?: something)?|set a reminder|make a reminder", "напомни"),
    (r"(?:(?:set|put|make|create) )?(?:an |the |my )?alarm (?:for |at |on )?(?P<w>.+)|wake me(?: up)? (?:at |by |on )?(?P<w2>.+)",
     lambda g: _alarm(g.first("w", "w2") or "")),
    (r"(?:set|put|make|create) (?:an |the )?alarm|alarm|wake me up", "поставь будильник"),
    (rf"every (?P<when>day|single day|weekday|workday|working day|monday|tuesday|wednesday|thursday|friday|saturday|sunday)"
     rf" at (?P<t>{CLOCK}) remind me (?:to |about )?(?P<what>.+)|"
     rf"(?:on weekdays|on workdays) at (?P<t2>{CLOCK}) remind me (?:to |about )?(?P<what2>.+)",
     lambda g: _every(g["when"], g.first("t", "t2") or "", g.first("what", "what2") or "")),
    (r"(?:how much time is left|how much time left|how long is left|how long left|time left|how much longer|"
     r"how long until the timer|how much is left|what is left on the timer)", "сколько осталось"),
    (r"(?:what timers|which timers|list (?:my |the )?timers|my timers|show (?:me )?(?:my )?timers|"
     r"what timers do i have|what timers are (?:running|set)|any timers)", "какие таймеры"),
    (r"(?:cancel|delete|remove|stop|clear) (?:all|all of the|all the|all my) timers", "отмени все таймеры"),
    (r"(?:cancel|delete|remove|stop|turn off) (?:the |my )?timer", "отмени таймер"),
    (r"(?:cancel|delete|remove|stop|turn off) (?:the |my )?alarm", "отмени будильник"),
    (r"(?:cancel|delete|remove) (?:the |my )?reminder(?: (?:about|for|to) (?P<what>.+))?",
     lambda g: _with("отмени напоминание про ", g["what"]) or "отмени напоминание"),
    # stopwatch
    (r"(?:start|run|begin) (?:a |the )?stopwatch|stopwatch", "запусти секундомер"),
    (r"(?:stop|pause|end) (?:the )?stopwatch", "останови секундомер"),
    (r"(?:how much|how long|what) (?:is )?on the stopwatch|(?:check|read) the stopwatch|stopwatch time", "сколько на секундомере"),
    # battery, calculator
    (r"(?:battery|battery level|battery status|how much battery(?: is left| do i have| left)?|what is the battery(?: level)?|"
     r"how much charge(?: is left| left| do i have)?|what is my battery(?: level)?|how is the battery|charge level)", "сколько заряда"),
    (r"(?:(?:what is|how much is|calculate|compute|what does) )?(?P<n>\d+(?:[.,]\d+)?) percent of (?P<m>\d+(?:[.,]\d+)?)"
     r"(?: make| equal)?", lambda g: f"посчитай {g['n']} процентов от {g['m']}"),
    (r"(?:(?:what is|how much is|calculate|compute) )?(?P<n>\d+(?:[.,]\d+)?) (?P<p>squared|cubed)",
     lambda g: f"сколько будет {g['n']} в {'квадрате' if g['p'] == 'squared' else 'кубе'}"),
    (r"(?:what is|how much is|calculate|compute|what does) (?P<e>\d[\d.,]*(?: (?:plus|minus|times|multiplied by|divided by|over|x) "
     r"\d[\d.,]*)+)(?: make| equal| equals)?", lambda g: _calc(g["e"])),
    # The desktop player: explicit local requests must precede the generic play/open rules.
    (r"play (?:my |the )?playlist (?P<q>.+)", lambda g: _with("включи плейлист ", g["q"])),
    (r"play (?:my |the )?(?:whole |entire )?(?:playlist|soundtrack|ost)", "включи плейлист"),
    (r"play (?:the )?pilot(?: album)?|play (?:the )?album pilot", "включи пилот"),
    (r"play (?:the )?(?P<n>first|second|third) (?:album|volume)",
     lambda g: "включи " + {"first": "первый", "second": "второй", "third": "третий"}[g["n"]] + " альбом"),
    (r"save (?:the |my )?(?:current )?queue as (?:a )?playlist (?P<q>.+)|save (?:a |the )?playlist (?P<q2>.+)",
     lambda g: _with("сохрани плейлист ", g.first("q", "q2"))),
    (r"(?:what|which) playlists (?:do i have|are there)|(?:show|list)(?: me)?(?: my| the)? playlists|my playlists",
     "покажи мои плейлисты"),
    (r"(?:what|which) albums (?:do i have|are there)|(?:show|list)(?: me)?(?: my| the)? albums|my albums",
     "покажи мои альбомы"),
    (r"play (?:my |the )?album (?P<q>.+)", lambda g: _with("включи альбом ", g["q"])),
    (r"play (?P<q>volume .+)", lambda g: _with("включи ", g["q"])),
    (r"play (?:my|local|downloaded) music|play music (?:from|on) (?:my |the )?(?:computer|pc)", "включи мою музыку"),
    (r"play (?:my|local) (?:song|track) (?P<q>.+)|play (?P<q2>.+?) from (?:my music|my files|my computer)",
     lambda g: _with("включи мою песню ", g.first("q", "q2"))),
    (r"(?:show|open) (?:the |my )?player", "покажи плеер"),
    (r"(?:hide|close) (?:the |my )?player", "скрой плеер"),
    (r"(?:collapse|minimi[sz]e) (?:the |my )?player", "сверни плеер"),
    (r"(?:show|open) (?:the |my )?playlist", "покажи плейлист"),
    (r"(?:shuffle|shuffle on|enable shuffle|turn on shuffle)", "перемешай"),
    (r"(?:shuffle off|disable shuffle|turn off shuffle)", "выключи перемешивание"),
    (r"repeat (?:this|the) (?:song|track)|repeat (?:one|1)", "повтори эту песню"),
    (r"repeat (?:all|the album)", "повторяй все"),
    (r"(?:repeat off|disable repeat|turn off repeat)", "выключи повтор"),
    # media
    (r"(?:pause|pause it|pause (?:the )?(?:music|video|song|track|playback|movie)|stop (?:the )?(?:music|video|song|playback))",
     "поставь на паузу"),
    (r"(?:resume|continue|unpause|play|keep playing|resume (?:the )?(?:music|video|song|playback)|"
     r"continue (?:the )?(?:music|video|song|playback)|play (?:the )?(?:music|video) again)", "продолжи"),
    (r"(?:next|next (?:track|song|video|one)|skip|skip (?:this|it)|skip (?:this |the )?(?:track|song|video)|"
     r"play the next (?:track|song|video|one))", "следующий трек"),
    (r"(?:previous|previous (?:track|song|video|one)|last (?:track|song)|go back a (?:track|song)|"
     r"play the previous (?:track|song|video))", "предыдущий трек"),
    (r"(?:what is playing(?: now| right now)?|what song is (?:this|playing)|what is this song|what am i listening to|"
     r"what track is this|which song is this)", "что сейчас играет"),
    (r"play (?:me )?(?:something |some )?(?:calm|relaxing|chill|slow|quiet|soft)(?: music| songs)?", "включи что-нибудь спокойное"),
    (r"play (?:me )?(?:something |some )?(?:energetic|upbeat|fast|lively|cheerful|workout|dance|danceable)(?: music| songs)?"
     r"|play something for (?:a |my )?workout", "включи что-нибудь энергичное"),
    (r"what was (?:that|the (?:last|previous)) (?:song|track)|what (?:was|played) (?:before (?:this|that)|just now)|"
     r"what was playing before|what song was (?:that|playing before)", "что это была за песня"),
    (r"what (?:songs|tracks) (?:played|were playing) (?:today|lately|recently)|(?:show me )?(?:the )?recently played"
     r"(?: songs| tracks)?|(?:my )?last (?:songs|tracks)|what did i listen to (?:today|lately)", "последние песни"),
    (rf"(?:rewind|go back|skip back|jump back|back) (?:by )?(?P<d>{DURATION})",
     lambda g: _with("перемотай назад на ", duration_ru(g["d"]))),
    (rf"(?:fast forward|skip ahead|skip forward|jump ahead|jump forward|forward|go forward) (?:by )?(?P<d>{DURATION})",
     lambda g: _with("перемотай вперед на ", duration_ru(g["d"]))),
    (r"(?:go to|skip to|jump to|seek to|rewind to|start (?:from|at)|play from|put it (?:on|at)|set it to|move to) (?P<a>.+)",
     lambda g: _seek(g["a"])),
    # volume, brightness
    (r"(?:set )?(?:the )?volume (?:to |at )?(?P<n>\d{1,3})(?: percent)?|(?:put|turn) (?:the )?volume (?:to|at) (?P<n2>\d{1,3})"
     r"(?: percent)?", lambda g: f"громкость на {g.first('n', 'n2')}"),
    (r"(?:volume up|turn (?:it|the volume|the sound) up|turn up (?:the )?(?:volume|sound)|louder|increase (?:the )?volume|"
     r"raise (?:the )?volume|make it louder|more volume|turn it up)", "прибавь громкость"),
    (r"(?:volume down|turn (?:it|the volume|the sound) down|turn down (?:the )?(?:volume|sound)|quieter|decrease (?:the )?volume|"
     r"lower (?:the )?volume|make it quieter|less volume|turn it down|softer)", "убавь громкость"),
    (r"(?:mute|mute (?:the )?(?:sound|volume|audio|computer)|turn off (?:the )?sound|sound off)", "выключи звук"),
    (r"(?:unmute|unmute (?:the )?(?:sound|volume|audio)|turn on (?:the )?sound|sound on)", "включи звук"),
    (r"(?:set )?(?:the )?(?:screen )?brightness (?:to |at )?(?P<n>\d{1,3})(?: percent)?", lambda g: f"яркость на {g['n']}"),
    (r"(?:brightness up|increase (?:the )?brightness|raise (?:the )?brightness|make (?:the )?screen brighter|brighter|"
     r"turn up (?:the )?brightness)", "прибавь яркость"),
    (r"(?:brightness down|decrease (?:the )?brightness|lower (?:the )?brightness|make (?:the )?screen darker|darker|dimmer|"
     r"dim (?:the )?screen|turn down (?:the )?brightness)", "убавь яркость"),
    # windows, keys, editing
    # the screen (docs/V3_PLAN.md Part C): the control's own name is passed through as it is
    (r"(?:what is|what do you see|what can you see) (?:on )?(?:the |my |this )?screen|what do you see|"
     r"(?:read|describe|look at) (?:the |my |this )?screen", "что на экране"),
    (r"(?:show me|point (?:at|to)|where is) (?:the )?(?P<n>.+?) (?:button|field|box|link|tab)",
     lambda g: _with("покажи кнопку ", g["n"])),
    (r"(?:click|press|hit|tap|push) (?:on )?(?:the )?(?P<n>.+?) (?:button|link|tab|menu item)",
     lambda g: _with("нажми кнопку ", g["n"])),
    (r"(?:type|enter|write) (?P<t>.+?) (?:in|into) (?:the )?(?P<n>.+?) (?:field|box)",
     lambda g: _pair("напечатай {0} в поле {1}", g["t"], g["n"])),
    (r"(?:click|tap) (?:on )?(?:the )?(?P<n>.+)", lambda g: _with("кликни ", g["n"])),
    (r"(?:press|hit|push) (?P<k>.+)", lambda g: _press(g["k"])),
    (r"minimi[sz]e(?: (?:the|this) window)?|minimi[sz]e window", "сверни окно"),
    (r"maximi[sz]e(?: (?:the|this) window)?|maximi[sz]e window", "разверни окно"),
    (r"(?:minimi[sz]e (?:all|everything|all windows)|show (?:me )?the desktop)", "сверни все"),
    (r"close (?:the |this )?window", "закрой окно"),
    (r"(?:switch|go|change) to (?:the )?(?:next|other|another) window|next window|switch windows?|other window",
     "переключись на следующее окно"),
    (r"(?:new tab|open (?:a )?new tab)", "новая вкладка"),
    (r"close (?:the |this )?tab", "закрой вкладку"),
    (r"(?:next tab|switch tabs?|go to the next tab)", "следующая вкладка"),
    (r"(?:move|put) (?:the |this )?window (?:to|on) (?:the )?(?:other|another|next|second) (?:screen|monitor|display)",
     "перенеси окно на другой экран"),
    (r"(?:(?:move|snap|put) )?(?:the |this )?window (?:to the )?left", "окно влево"),
    (r"(?:(?:move|snap|put) )?(?:the |this )?window (?:to the )?right", "окно вправо"),
    # focus mode (dronedesk/focus.py)
    (r"(?:stop|end|turn off|cancel|finish) (?:the )?focus(?: mode| session)?", "выключи фокус"),
    (r"how (?:much|long) (?:focus )?(?:time )?is left(?: (?:of|in) (?:the )?focus(?: session)?)?|how long until the focus ends",
     "сколько осталось фокуса"),
    (rf"(?:start )?(?:a )?focus(?: mode| session)?(?: for (?P<d>{DURATION}))?|(?:let us )?focus for (?P<d2>{DURATION})",
     lambda g: "фокус" + (" на " + duration_ru(g.first("d", "d2")) if g.first("d", "d2") else "")),
    (r"(?:pin|keep) (?:the |this )?window(?: on top| always on top| above everything)?|always on top", "закрепи окно поверх всех"),
    (r"unpin (?:the |this )?window", "открепи окно"),
    (r"save(?: (?:it|this|the file))?", "сохрани"),
    (r"copy(?: (?:it|this|that))?", "скопируй"),
    (r"paste(?: (?:it|this|that))?", "вставь"),
    (r"select all|select everything", "выдели все"),
    (r"undo(?: that)?", "отмени действие"),
    (r"(?:read|what is (?:in|on)) (?:the |my )?clipboard|read (?:me )?the clipboard|read (?:me )?what i (?:just )?copied",
     "прочитай буфер обмена"),
    (r"(?:summari[sz]e|sum up) (?:what i (?:just )?copied|the clipboard|my clipboard|the copied text)",
     "перескажи что я скопировал"),
    (r"translate (?:what i (?:just )?copied|the clipboard|my clipboard|the copied text)(?: (?:into|to) (?P<to>english|russian))?",
     lambda g: "переведи что я скопировал" + ({"english": " на английский", "russian": " на русский"}.get(g["to"] or "", ""))),
    (r"copy (?:the )?text (?P<t>.+)", lambda g: _with("скопируй текст ", g["t"])),
    (r"(?:type|type out) (?P<t>.+)", lambda g: _with("напечатай ", g["t"])),
    # system
    (r"(?:(?:take|make|grab) a )?(?:screenshot|screen shot|screen capture)|capture (?:the )?screen", "сделай скриншот"),
    (r"lock (?:the |my )?(?:computer|pc|screen|laptop)|lock", "заблокируй компьютер"),
    (r"(?:what is (?:slowing|loading|using|eating)(?: down)? (?:the |my )?(?:computer|pc|cpu|laptop)(?: down)?|"
     r"(?:cpu|system|computer) (?:usage|load)|how busy is (?:the |my )?(?:computer|pc)|what is using (?:the )?cpu)",
     "что грузит компьютер"),
    # notes, tasks, memory
    (r"(?:take|make|write|add|create) (?:a )?note(?: that| to)? (?P<t>.+)|note (?:that )?(?P<t2>.+)",
     lambda g: _with("запиши заметку ", g.first("t", "t2"))),
    (r"(?:read|show|list) (?:me )?(?:my |the |all )?(?:my )?notes", "прочитай заметки"),
    (r"(?:show|find|read) (?:me )?(?:my |the )?notes (?:about|on|for) (?P<t>.+)", lambda g: _with("покажи заметки про ", g["t"])),
    (r"(?:delete|remove|clear|erase) (?:all )?(?:of )?(?:my |the )?notes", "удали все заметки"),
    (r"(?:add|create|make) (?:a )?task(?: to)? (?P<t>.+)", lambda g: _with("добавь задачу ", g["t"])),
    (r"(?:what are my tasks|what tasks do i have|list (?:my )?tasks|show (?:me )?(?:my )?tasks|my tasks|my to ?do list|"
     r"what is on my to ?do list)", "какие у меня задачи"),
    (r"(?:what is my (?:current|next) task|what am i (?:doing|working on)(?: now)?|current task)", "какая сейчас задача"),
    (r"(?:mark )?(?:the )?task (?P<t>.+?) (?:as )?(?:done|finished|complete|completed)|(?:complete|finish) (?:the )?task (?P<t2>.+)",
     lambda g: _with("задача ", g.first("t", "t2"), " выполнена")),
    (r"my name is (?P<t>.+)|call me (?P<t2>.+)", lambda g: _with("меня зовут ", g.first("t", "t2"))),
    (r"(?:what is my name|do you (?:know|remember) my name|do you (?:know|remember) what my name is)", "как меня зовут"),
    (r"(?:what do you know about me|what do you remember about me|what have you remembered)", "что ты обо мне знаешь"),
    (r"forget everything(?: about me)?|forget all about me", "забудь все обо мне"),
    (r"forget (?:that|it|this|about (?:that|it))|don'?t remember (?:that|it|this)|(?:never mind|scratch) that note", "забудь это"),
    (r"forget (?:about |that )?(?P<t>.+)", lambda g: _with("забудь про ", g["t"])),
    (r"remember (?P<what>.+?) as (?P<alias>.+)",
     lambda g: _pair("запомни {} под названием {}", place_ru(g["what"] or ""), g["alias"])),
    (r"remember (?:that )?(?P<t>.+)", lambda g: _with("запомни что ", g["t"])),
    # schedule
    (rf"(?:add|schedule|create|set up|book|plan) (?:a |an )?(?P<kind>meeting|call|event|appointment) "
     rf"(?P<w>(?:{DAY} )?(?:at )?{CLOCK}(?: {DAY})?)(?: with (?P<who>.+))?",
     lambda g: _meeting(g["kind"] or "", g["w"] or "", g["who"])),
    (rf"(?:what do i have|what is on|what is my schedule|what is on my schedule|schedule|my schedule|what is planned)(?: for)? "
     rf"(?P<d>{DAY})", lambda g: _agenda(g["d"] or "")),
    (r"(?:when is|what is) (?:my |the )?next (?:meeting|event|appointment|call)", "когда следующая встреча"),
    (r"(?:cancel|delete|remove) (?:the |my )?(?:meeting|call|appointment) with (?P<who>.+)",
     lambda g: _with("отмени встречу с ", g["who"])),
    # documents and google
    (r"(?:create|make|new) (?:a )?(?:word )?document(?: called| named)? (?P<t>.+?) with (?:the )?text (?P<x>.+)",
     lambda g: _pair("создай документ {} с текстом {}", g["t"], g["x"])),
    (r"(?:create|make|new) (?:a )?(?:word )?document(?: called| named)? (?P<t>.+)", lambda g: _with("создай документ ", g["t"])),
    (r"(?:create|make|new) (?:a )?(?:excel )?(?:spreadsheet|table)(?: called| named)? (?P<t>.+)",
     lambda g: _with("создай таблицу ", g["t"])),
    (r"read (?:the |my )?document", "прочитай документ"),
    (r"read (?:the |my )?(?:spreadsheet|table)", "прочитай таблицу"),
    (r"(?:(?:create|make|open|start) )?(?:a )?new google doc(?:ument)?|(?:create|make) (?:a )?google doc(?:ument)?",
     "создай гугл документ"),
    (r"(?:(?:create|make|open|start) )?(?:a )?new google (?:sheet|spreadsheet)|(?:create|make) (?:a )?google (?:sheet|spreadsheet)",
     "новая гугл таблица"),
    (r"(?:(?:create|make|open|start) )?(?:a )?(?:new )?google (?:slides|presentation)", "создай гугл презентацию"),
    (r"(?:start|create) (?:a )?google meet(?:ing)?", "создай встречу в гугл мит"),
    (r"open (?:my |the )?google drive", "открой гугл диск"),
    # search, music, telegram
    (r"(?:search|look) (?:on |in )?youtube for (?P<q>.+)|(?:find|search for|look up|search) (?P<q2>.+) on youtube|"
     r"youtube search (?:for )?(?P<q3>.+)", lambda g: _with("найди на ютубе ", g.first("q", "q2", "q3"))),
    (r"(?:search|look) (?:the web|the internet|online|google) for (?P<q>.+)|"
     r"(?:google|look up|search for|search|find) (?P<q2>.+?)(?: online| on the internet| on the web| on google)?",
     lambda g: _with("найди в интернете ", g.first("q", "q2"))),
    (r"(?:send|write)(?: a)?(?: telegram)? message to (?P<to>.+?) (?:saying|that|with the text) (?P<msg>.+)|"
     r"(?:send|write)(?: a)?(?: telegram)? message to (?P<to2>\S+) (?P<msg2>.+)|"
     r"(?:message|text|telegram) (?P<to3>.+?) on telegram (?:saying |that )?(?P<msg3>.+)|"
     r"tell (?P<to4>\S+) on telegram (?:that )?(?P<msg4>.+)",
     lambda g: _pair("напиши в телеграм {} {}", g.first("to", "to2", "to3", "to4"), g.first("msg", "msg2", "msg3", "msg4"))),
    (r"play (?P<q>.+?) on youtube", lambda g: _with("включи на ютубе ", g["q"])),
    (r"play (?P<q>.+)", lambda g: _with("включи ", g["q"])),
    # apps, sites, folders
    (rf"{_APP_VERB} (?P<x>.+)", lambda g: _with("открой ", place_ru(g["x"] or ""))),
    (rf"{_CLOSE_VERB} (?P<x>.+)", lambda g: _with("закрой ", place_ru(g["x"] or ""))),
)
_RULES: tuple[tuple[re.Pattern[str], "str | Builder"], ...] = tuple((re.compile(p), out) for p, out in _RAW_RULES)
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z0-9']*")


def _restore_case(ru: str, original: str) -> str:
    """The rules work on lower case; what the user said in their own words keeps its capitals ("my name is Sardor")."""
    spelled = {w.lower(): w for w in _LATIN_WORD.findall(original)}
    return _LATIN_WORD.sub(lambda m: spelled.get(m.group(0), m.group(0)), ru)


def to_russian(text: str) -> str | None:
    """The Russian command phrase for an English one; None: not a command (the language model answers it)."""
    t = normalize_en(text)
    if not t:
        return None
    # Keep explicit references to the previous action; a plain search never acquires context.
    first = re.fullmatch(r"(?:(?:and )?(?:now|then) )?(?:play|open|start|show) (?:the )?first"
                         r"(?: (?:one|1|result|video))?", t)
    if first:
        return "включи первый результат"
    prefix = re.match(r"^(?:and )?(?:now|then)\s+", t)
    plain = t[prefix.end():] if prefix else t
    search = re.fullmatch(r"(?:search for|search|find|look for|look up) (?P<q>.+)", plain)
    if prefix and search and not re.search(r"\b(?:google|youtube|internet|web|files?|folders?|documents?|emails?)\b", search.group("q")):
        return _restore_case("теперь найди " + search.group("q"), text)
    there = re.fullmatch(r"(?P<v>search for|search|find|look for|play|open|show) "
                         r"(?:there (?P<q>.+)|(?P<q2>.+?) there)", plain)
    if there:
        verb = {"search for": "найди", "search": "найди", "find": "найди", "look for": "найди",
                "play": "включи", "open": "открой", "show": "покажи"}[there.group("v")]
        query = there.group("q") or there.group("q2")
        return _restore_case(f"{verb} там {query}", text)
    built = _command_ru(plain)
    if built is None:
        return None
    return _restore_case(("теперь " if prefix else "") + built, text)


def _command_ru(t: str) -> str | None:
    """Translate one independent command; contextual markers are handled by to_russian."""
    for pattern, out in _RULES:
        m = pattern.fullmatch(t)
        if not m:
            continue
        built = out if isinstance(out, str) else out(_G(m))
        if built is not None:
            return built
    return None


# ---------------------------------------------------------------- answers to her questions

YES = re.compile(r"^(?:yes|yeah|yep|yup|sure|of course|ok|okay|do it|go ahead|confirm|confirmed|correct|right|send it|"
                 r"please do|absolutely|definitely|affirmative)\b")
NO = re.compile(r"^(?:no|nope|nah|cancel|do not|dont|stop|not now|not|never mind|nevermind|negative|abort|wait)\b")
_ORDINAL_ANSWER = re.compile(r"(?:the )?(first|second|third|fourth|last)(?: one| 1)?")


def answer_ru(text: str) -> str:
    """What the user answered to one of her questions, in the words the waiting Russian rule expects: "yes" -> "да",
    "five minutes" -> "5 минут", "7:30 pm" -> "19:30", "the second one" -> "второй". Anything else (what to remind about,
    which file) is kept as it was said."""
    t = normalize_en(text)
    if not t:
        return text
    if YES.match(t) and len(t.split()) <= 4 and not re.search(r"\b(?:not|no)\b", t[3:]):
        return "да"
    if NO.match(t):
        return "нет"
    m = _ORDINAL_ANSWER.fullmatch(t)
    if m:
        return {"first": "первый", "second": "второй", "third": "третий", "fourth": "четвертый", "last": "последний"}[m.group(1)]
    d = duration_ru(re.sub(r"^(?:for|in) ", "", t))
    if d:
        return d
    w = when_ru(t)
    if w:
        return w
    drone = drone_of(t)
    if drone:
        return _NAME_RU[drone]
    if re.fullmatch(r"(?:\d+ )?(?:minutes|seconds)", t):
        return "минуты" if "minute" in t else "секунды"
    return text.strip()
