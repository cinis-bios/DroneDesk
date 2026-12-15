"""When something is: "завтра в 15:00", "в понедельник в три", "5 ноября в 18:30", "через час", and what is left of the phrase.

The rest of the phrase is what the event is called ("завтра в 15:00 созвон с Петей" -> "созвон с петей").
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from .normalize import Token, as_int, normalize, tokenize
from .parsers import clock_time, split_duration

_WEEKDAYS = {"понедельник": 0, "понедельникам": 0, "вторник": 1, "вторникам": 1, "среду": 2, "среда": 2, "средам": 2,
             "четверг": 3, "четвергам": 3, "пятницу": 4, "пятница": 4, "пятницам": 4, "субботу": 5, "суббота": 5,
             "субботам": 5, "воскресенье": 6, "воскресеньям": 6}
_MONTHS = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8, "сентября": 9,
           "октября": 10, "ноября": 11, "декабря": 12}
_RELATIVE = {"сегодня": 0, "завтра": 1, "послезавтра": 2}
_NOT_HOURS = {"раз", "раза", "минут", "минуты", "минуту", "секунд", "секунды", "процентов", "рублей", "день", "дня"}


@dataclass
class When:
    moment: float | None  # epoch seconds; None when only the day is known ("завтра")
    day: dt.date | None
    rest: str  # the phrase without the day and the time
    weekday: int | None = None  # the day was named as a weekday (for "каждый понедельник")


def _tidy(words: list[str]) -> str:
    text = re.sub(r"\s+", " ", " ".join(words)).strip()
    return re.sub(r"^(?:на|в|во|к)\s+|\s+(?:на|в|во|к)$", "", text).strip()


def _bare_hour(tokens: list[Token]) -> tuple[int, int, int, int] | None:
    """(hour, minute, first token, end token) of "в три", "в 15", "в семь тридцать", "в три часа"."""
    for i, token in enumerate(tokens):
        if i == 0 or tokens[i - 1].text not in ("в", "к", "на") or as_int(token.number) is None or token.ordinal:
            continue
        hour = as_int(token.number)
        if hour is None or not 0 <= hour <= 23:
            continue
        end, minute = i + 1, 0
        if end < len(tokens) and tokens[end].text in _NOT_HOURS:
            continue
        if end < len(tokens) and re.fullmatch(r"час(?:а|ов)?", tokens[end].text):
            end += 1
        if end < len(tokens) and as_int(tokens[end].number) is not None and 0 <= (as_int(tokens[end].number) or 0) <= 59:
            minute = as_int(tokens[end].number) or 0
            end += 1
            if end < len(tokens) and re.fullmatch(r"минут\w*", tokens[end].text):
                end += 1
        return hour, minute, i - 1, end
    return None


def parse_when(text: str, now: float) -> When | None:
    """None when the phrase says nothing about time. A time alone means the next time the clock shows it."""
    try:
        return _parse_when(text, now)
    except (OSError, OverflowError, ValueError):  # a date Windows cannot turn into a moment
        return None


def _parse_when(text: str, now: float) -> When | None:
    norm = normalize(text)
    if re.search(r"\bчерез\b", norm):
        seconds, rest = split_duration(norm)
        if seconds is not None:
            moment = now + seconds
            return When(moment, dt.datetime.fromtimestamp(moment).date(), _tidy(rest.split()))

    here = dt.datetime.fromtimestamp(now)
    day, weekday = None, None
    tokens = tokenize(norm)

    # the day
    keep: list[Token] = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        following = tokens[i + 1].text if i + 1 < len(tokens) else ""
        if day is None and token.text in _RELATIVE:
            day = here.date() + dt.timedelta(days=_RELATIVE[token.text])
            i += 1
            continue
        if day is None and token.text in ("в", "во") and following in _WEEKDAYS:
            weekday = _WEEKDAYS[following]
            day = here.date() + dt.timedelta(days=(weekday - here.weekday()) % 7)
            i += 2
            continue
        if day is None and as_int(token.number) is not None and following in _MONTHS:
            number = as_int(token.number) or 0
            try:
                day = dt.date(here.year, _MONTHS[following], number)
                if day < here.date():
                    day = dt.date(here.year + 1, _MONTHS[following], number)
                i += 2
                continue
            except ValueError:
                pass
        keep.append(token)
        i += 1

    # the time
    words = [t.text for t in keep]
    at = clock_time(" ".join(words))
    guess_pm = False
    if at is not None:
        hour, minute, rest_text = at
        rest = rest_text.split()
    else:
        bare = _bare_hour(tokenize(" ".join(words)))
        if bare is None:
            if day is None:
                return None
            return When(None, day, _tidy(words), weekday)
        hour, minute, first, end = bare
        again = tokenize(" ".join(words))
        rest = [t.text for t in again[:first] + again[end:]]
        guess_pm = 1 <= hour <= 7  # "в три" is a meeting at three in the afternoon, not at night

    if guess_pm:
        hour += 12
    time_of_day = dt.time(hour % 24, minute)
    if day is None:
        moment = dt.datetime.combine(here.date(), time_of_day)
        if moment <= here:
            moment += dt.timedelta(days=1)
        return When(moment.timestamp(), moment.date(), _tidy(rest))
    moment = dt.datetime.combine(day, time_of_day)
    if moment <= here and weekday is not None:  # "в понедельник" said on Monday afternoon about the morning: next week
        moment += dt.timedelta(days=7)
    return When(moment.timestamp(), moment.date(), _tidy(rest), weekday)


def named_day(text: str, now: float) -> dt.date | None:
    """Just a day, for "что у меня завтра": the same forms, nothing else."""
    found = parse_when(text, now)
    return found.day if found is not None else None
