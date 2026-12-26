"""Remembers your day (docs/IDEAS_PLAN.md item 8).

"У меня в пятницу экзамен" said in conversation becomes a short dated note in her memory (`knowledge.json`, beside the
facts): an event from a short list and the day it is on. Nothing else of the sentence is kept. Later, rarely and only in
a quiet moment, she brings it up once: on the day ("Сегодня экзамен. Удачи!") if she heard of it earlier, and the day
after ("Как прошёл экзамен?"). "Забудь это" wipes the last one; "забудь про экзамен" the ones about the exam. Nothing
is noted, kept or said while memory is off (settings.memory_enabled).

No language model: a fixed list of events and day words, in Russian and English, so nothing invented gets in.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

KEEP_DAYS = 2  # a note goes away this many days after its date
MAX_DAYS = 20
AHEAD_DAYS = 60  # "15 марта" said in December is a note for March; further than this is not a day of this kind

# (Russian pattern, English pattern, Russian name, its gender for "прошёл / прошла / прошло / прошли", English name)
EVENTS: tuple[tuple[str, str, str, str, str], ...] = (
    (r"экзамен(?!ы|ов|ам)\w*", r"exam\b", "экзамен", "m", "the exam"),
    (r"экзамен(?:ы|ов|ам)", r"exams\b|finals\b", "экзамены", "p", "the exams"),
    (r"контрольн\w+", r"\btest\b|\bquiz\b", "контрольная", "f", "the test"),
    (r"зач[её]т\w*", r"", "зачёт", "m", "the credit test"),
    (r"сесси[яю]", r"", "сессия", "f", "the exam session"),
    (r"собеседовани\w+", r"(?:job )?interview\b", "собеседование", "n", "the interview"),
    (r"встреч[аеуи]\b", r"\bmeeting\b", "встреча", "f", "the meeting"),
    (r"день рождени[яе]|днюх\w*", r"\bbirthday\b", "день рождения", "m", "the birthday"),
    (r"свадьб\w+", r"\bwedding\b", "свадьба", "f", "the wedding"),
    (r"поездк\w+", r"\btrip\b", "поездка", "f", "the trip"),
    (r"перел[её]т\w*|\bрейс\w*", r"\bflight\b", "перелёт", "m", "the flight"),
    (r"к врачу|к доктору|к стоматологу|к зубному|при[её]м у врача", r"doctor'?s?(?: appointment)?\b|\bdentist\b",
     "визит к врачу", "m", "the doctor's visit"),
    (r"операци[яю]", r"\bsurgery\b|\boperation\b", "операция", "f", "the surgery"),
    (r"соревновани\w+", r"\bcompetition\b", "соревнования", "p", "the competition"),
    (r"турнир\w*", r"\btournament\b", "турнир", "m", "the tournament"),
    (r"концерт\w*", r"\bconcert\b|\bgig\b", "концерт", "m", "the concert"),
    (r"дедлайн\w*", r"\bdeadline\b", "дедлайн", "m", "the deadline"),
    (r"защит[аеуы] (?:диплома|проекта|курсовой|диссертации)", r"\bdefen[cs]e\b", "защита", "f", "the defence"),
    (r"презентаци[яюи]", r"\bpresentation\b", "презентация", "f", "the presentation"),
    (r"олимпиад\w+", r"\bolympiad\b", "олимпиада", "f", "the olympiad"),
    (r"выступлени\w+", r"\bperformance\b|\bspeech\b", "выступление", "n", "the performance"),
    (r"\bматч\w*", r"\bmatch\b|\bgame day\b", "матч", "m", "the match"),
)
_PASSED = {"m": "прошёл", "f": "прошла", "n": "прошло", "p": "прошли"}

_WEEKDAYS_RU = ("понедельник", "вторник", "сред", "четверг", "пятниц", "суббот", "воскресен")
_WEEKDAYS_EN = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_MONTHS_RU = ("январ", "феврал", "март", "апрел", "ма[яй]", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
_MONTHS_EN = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
              "november", "december")
WEEKDAY_NAMES = (("понедельник", "Monday"), ("вторник", "Tuesday"), ("среду", "Wednesday"), ("четверг", "Thursday"),
                 ("пятницу", "Friday"), ("субботу", "Saturday"), ("воскресенье", "Sunday"))

# about the user: "у меня", "я сдаю", "мой экзамен"; not "у мамы", not a question to her
_MINE_RU = re.compile(r"\b(?:у меня|мне|мой|моя|мо[её]|мои|я|иду|еду|лечу|сдаю|пишу|выступаю|играю)\b")
_MINE_EN = re.compile(r"\b(?:i|i'm|i've|my|me)\b")
# someone else's day: "у (моей) мамы", "мой брат сдаёт", "день рождения моей мамы"; "my mom has", "my brother's exam",
# "she has". Not "a meeting with my boss": there the user's own day only has someone else in it.
_REL_RU_GEN = r"(?:мамы|папы|брата|сестры|друга|подруги|бабушки|дедушки|жены|мужа|сына|дочки|дочери|начальника|коллеги|родителей|друзей)"
_THEIRS_RU = re.compile(
    rf"\bу (?:(?:моей|моего|моих|нашей|нашего|наших|твоей|твоего|твоих|его|ее|их)\s+)?(?:{_REL_RU_GEN}|него|нее|них)\b"
    r"|\b(?:мой|моя|мои|наш|наша|наши|твой|твоя|твои)\s+(?:мама|папа|брат|сестра|друг|подруга|бабушка|дедушка|жена|муж|сын"
    r"|дочь|дочка|начальник|коллега|родители|друзья)\b"
    rf"|\b(?:моей|моего|моих|нашей|нашего|наших|твоей|твоего|твоих)\s+{_REL_RU_GEN}\b")
_REL_EN = (r"(?:mom|mum|mommy|mother|dad|daddy|father|parents|brother|sister|bro|sis|(?:best )?friend|friends|bestie"
           r"|girlfriend|boyfriend|gf|bf|wife|husband|partner|fiance|fiancee|son|daughter|kid|kids|child|children|grandma"
           r"|grandmother|granny|grandpa|grandfather|aunt|auntie|uncle|cousin|niece|nephew|boss|colleague|coworker|co-worker"
           r"|teacher|roommate|flatmate|classmate|neighbou?r|buddy|mate|pal)")
_THEIRS_EN = re.compile(
    rf"\b(?:my|his|her|their|our|your)\s+{_REL_EN}(?:'s|s'|’s)"
    rf"|\b(?:my|his|her|their|our|your)\s+{_REL_EN}\s+(?:has|have|had|is|are|was|were|will|got|gets|takes|writes|sits|starts|'s|'ll|’s)\b"
    r"|\b(?:he|she|they)\s+(?:has|have|had|is|are|will|got)\b|\b(?:he's|she's|they're|he'll|she'll|they'll|he’s|she’s|they’re)\b")
_QUESTION = re.compile(r"^(?:когда|что|как|где|почему|зачем|сколько|какой|какая|какое|какие|who|what|when|how|where|why|is|are|do|does)\b")


@dataclass
class DayNote:
    what: str  # the event's Russian name ("экзамен")
    en: str  # its English name ("the exam")
    gender: str  # m / f / n / p
    date: str  # ISO date
    created: float
    wished: bool = False  # "Сегодня экзамен. Удачи!" said
    asked: bool = False  # "Как прошёл экзамен?" said

    def as_dict(self) -> dict:
        return {"what": self.what, "en": self.en, "gender": self.gender, "date": self.date, "created": self.created,
                "wished": self.wished, "asked": self.asked}

    @classmethod
    def of(cls, raw: dict) -> DayNote:
        return cls(str(raw["what"]), str(raw.get("en") or raw["what"]), str(raw.get("gender") or "m"), str(raw["date"]),
                   float(raw.get("created", 0)), bool(raw.get("wished")), bool(raw.get("asked")))


def _the_day(text: str, today: dt.date) -> dt.date | None:
    """The day a sentence is about, or None."""
    if re.search(r"\bпослезавтра\b|\bthe day after tomorrow\b", text):
        return today + dt.timedelta(days=2)
    if re.search(r"\bзавтра\b|\btomorrow\b", text):
        return today + dt.timedelta(days=1)
    if re.search(r"\bсегодня\b|\btoday\b|\btonight\b", text):
        return today
    for index, stem in enumerate(_WEEKDAYS_RU):
        m = re.search(rf"\bв\s+(?:эт[оуи]\w*\s+|следующ\w+\s+|ближайш\w+\s+)?{stem}\w*", text)
        if m:
            return today + dt.timedelta(days=(index - today.weekday()) % 7 or 7)  # "в пятницу" said on a Friday: the next one
    for index, name in enumerate(_WEEKDAYS_EN):
        if re.search(rf"\b(?:on |this |next )?{name}\b", text):
            return today + dt.timedelta(days=(index - today.weekday()) % 7 or 7)
    m = re.search(r"\b(\d{1,2})(?:-?го)?\s+(" + "|".join(_MONTHS_RU) + r")\w*", text)
    month = None
    if m:
        month = next(i for i, stem in enumerate(_MONTHS_RU) if re.match(stem, m.group(2))) + 1
    else:
        m = re.search(r"\b(?:on (?:the )?)?(\d{1,2})(?:st|nd|rd|th)?(?: of)? (" + "|".join(_MONTHS_EN) + r")\b", text)
        if m:
            month = _MONTHS_EN.index(m.group(2)) + 1
    if m and month:
        day = int(m.group(1))
        for year in (today.year, today.year + 1):
            try:
                when = dt.date(year, month, day)
            except ValueError:
                return None
            if when >= today:
                return when if (when - today).days <= AHEAD_DAYS else None
    return None


def note_from(text: str, today: dt.date, created: float) -> DayNote | None:
    """The dated note in what the user said, or None. Only the user's own day, only a listed event, only a day word."""
    said = re.sub(r"\s+", " ", text.lower().replace("ё", "е")).strip(" .!?,")
    if not said or len(said) > 240 or _QUESTION.match(said) or said.endswith("?"):
        return None
    english = not re.search(r"[а-я]", said)
    if not (_MINE_EN if english else _MINE_RU).search(said):
        return None
    if (_THEIRS_EN if english else _THEIRS_RU).search(said):
        return None  # someone else's day
    day = _the_day(said, today)
    if day is None:
        return None
    for ru, en, name, gender, english_name in EVENTS:
        pattern = en if english else ru
        if pattern and re.search(pattern, said):
            return DayNote(name, english_name, gender, day.isoformat(), created)
    return None


def day_word(note: DayNote, today: dt.date, english: bool) -> str:
    """"на завтра", "на пятницу", "на 15.03" / "for tomorrow", "for Friday", "for Mar 15"."""
    when = dt.date.fromisoformat(note.date)
    ahead = (when - today).days
    if ahead == 0:
        return "for today" if english else "на сегодня"
    if ahead == 1:
        return "for tomorrow" if english else "на завтра"
    if 1 < ahead < 7:
        ru, en = WEEKDAY_NAMES[when.weekday()]
        return f"for {en}" if english else f"на {ru}"
    return f"for {when.strftime('%b')} {when.day}" if english else f"на {when.day:02d}.{when.month:02d}"


def saved_line(note: DayNote, today: dt.date) -> tuple[str, str]:
    """(Russian, English) words for the chat when a note is kept."""
    return (f"Запомнила {day_word(note, today, False)}: {note.what}. «Забудь это» — сотру.",
            f"Noted {day_word(note, today, True)}: {note.en}. Say “forget that” to wipe it.")


def remark(notes: list[DayNote], now: dt.datetime) -> tuple[DayNote, str, str, str] | None:
    """The one note to bring up now, the flag it sets ("wished" or "asked") and its words (Russian, English), or None.
    The day after, how it went; on the day, good luck, but only for a note made on an earlier day and only between 8 and
    20 o'clock."""
    today = now.date()
    for note in notes:
        when = dt.date.fromisoformat(note.date)
        if when == today - dt.timedelta(days=1) and not note.asked:
            return note, "asked", f"Как {_PASSED.get(note.gender, 'прошёл')} {note.what}?", f"How did {note.en} go?"
    for note in notes:
        when = dt.date.fromisoformat(note.date)
        made = dt.datetime.fromtimestamp(note.created).date() if note.created else today
        if when == today and made < today and not note.wished and 8 <= now.hour < 20:
            name = note.en[:1].upper() + note.en[1:]
            return (note, "wished", f"Сегодня {note.what}. Удачи!",
                    f"{name} {'are' if note.gender == 'p' else 'is'} today. Good luck!")
    return None


def fresh(notes: list[DayNote], today: dt.date) -> list[DayNote]:
    """The notes that are still worth keeping."""
    return [n for n in notes if (today - dt.date.fromisoformat(n.date)).days <= KEEP_DAYS][-MAX_DAYS:]
