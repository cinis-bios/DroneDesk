"""Her own words about what she remembers and what she did (docs/V3_PLAN.md F5, F6), after Telegram's Dictator: one
sentence each, never a raw list (the list is in the window it opens).

- `memory_review`: "what do you remember (about me)": how many things, the newest one, and where to forget any of them.
- `day_summary`: "what did you do today": from the Activity log, how many actions ran, failed, were asked about, were
  refused (and the rule that refused one).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Callable, Iterable

from . import i18n
from .i18n import T

NAME_FACT = re.compile(r"^(?:пользователя зовут|меня зовут|my name is|the user's name is|user's name is)\s+(?P<name>.+)$", re.I)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Russian: 1 вещь, 2 вещи, 5 вещей (11-14 take the third form)."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _count_en(n: int, word: str, words: str | None = None) -> str:
    return f"{n} {word if n == 1 else (words or word + 's')}"


def _joined(parts: list[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + T(" и ", " and ") + parts[-1]


def _quoted(text: str, limit: int = 80) -> str:
    text = " ".join(str(text).split()).rstrip(".!?;,")
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return T(f"«{text}»", f"“{text}”")


# ================================================================== F5: what she remembers

def name_of(facts: Iterable[str]) -> str:
    """The user's name, where they told it to her ("меня зовут …" / "my name is …"); the newest one wins."""
    for fact in reversed(list(facts)):
        m = NAME_FACT.match(" ".join(str(fact).split()))
        if m:
            return m.group("name").strip().rstrip(".")
    return ""


def _fact_words(fact: str) -> str:
    """A fact as she says it in this language: "пользователя зовут Sardor" is "your name is Sardor" in English."""
    if not i18n.en():
        return fact
    from .i18n_en import fact as english_fact

    return english_fact(fact)


def _name_words(name: str) -> str:
    """A Russian name inside her English is quoted (i18n.english_with_names keeps such a sentence as it is)."""
    return f"“{name}”" if i18n.en() and i18n.has_russian(name) else name


def name_answer(facts: list[str]) -> str:
    """"Как меня зовут" / "what is my name": the name alone, or how to tell her (the user is never gendered)."""
    name = name_of(facts or [])
    if name:
        return T(f"Тебя зовут {name}.", f"Your name is {_name_words(name)}.")
    return T("Как тебя зовут, я пока не знаю. Скажи: «меня зовут …».",
             "I don't know your name yet. Say: “my name is …”.")


def memory_review(facts: list[str], items: list = (), projects: list = ()) -> str:
    """One sentence: how many things she remembers, the newest, where all of them are. `facts`: knowledge.Knowledge.facts
    (oldest first); `items`: productivity memories (newest first); `projects`: saved projects."""
    facts, items, projects = list(facts or []), list(items or []), list(projects or [])
    total = len(facts) + len(items) + len(projects)
    if total == 0:
        return T("Я пока ничего о тебе не запоминала. Скажи: «запомни, что…».",
                 "I haven't remembered anything about you yet. Say: “remember that …”.")
    name = name_of(facts)
    lead = T(f"Тебя зовут {name}. ", f"Your name is {_name_words(name)}. ") if name else ""
    others = [f for f in facts if not NAME_FACT.match(" ".join(str(f).split()))]
    if others:
        newest = _fact_words(others[-1])
    elif items:
        newest = f"{items[0].title}: {items[0].value}"
    else:
        newest = T(f"проект {projects[0].name}", f"the project {projects[0].name}")
    where = T(" Всё это в окне «Память», там любое можно забыть.",
              " It's all in the Memory window, where you can make me forget any of it.")
    if name and total == 1:
        return lead + T("Больше я пока ничего не запоминала.", "That's all I've remembered so far.")
    if total == 1:
        return lead + T(f"Я помню одно: {_quoted(newest)}.", f"I remember one thing: {_quoted(newest)}.") + where
    return lead + T(f"Я помню {total} {plural(total, 'вещь', 'вещи', 'вещей')}, последняя — {_quoted(newest)}.",
                    f"I remember {_count_en(total, 'thing')} about you; the newest is {_quoted(newest)}.") + where


# ================================================================== F6: what she did today

def start_of_day(now: float) -> float:
    moment = dt.datetime.fromtimestamp(now)
    return dt.datetime.combine(moment.date(), dt.time()).timestamp()


def day_summary(entries: Iterable, describe: Callable[[str], str], now: float) -> str:
    """One sentence from the Activity log's rows of today (agent/activity.py Entry). `describe(tool_id)`: the action in
    her words ("удалить файл в корзину"), "" when there is none in this language."""
    since = start_of_day(now)
    today = [e for e in entries if getattr(e, "at", 0) >= since]
    if not today:
        return T("Сегодня я ещё ничего не делала.", "I haven't done anything yet today.")
    ran = sum(1 for e in today if e.decision == "ran" and e.ok)
    failed = sum(1 for e in today if e.decision == "failed" or (e.decision == "ran" and not e.ok))
    asked = sum(1 for e in today if e.decision == "asked")
    declined = sum(1 for e in today if e.decision == "declined")
    stopped = sum(1 for e in today if e.decision == "stopped")
    blocked = [e for e in today if e.decision == "blocked"]
    parts: list[str] = []
    if ran:
        parts.append(T(f"выполнила {ran} {plural(ran, 'действие', 'действия', 'действий')}", f"did {_count_en(ran, 'thing')}"))
    if failed:
        parts.append(T(f"{failed} {plural(failed, 'раз', 'раза', 'раз')} не получилось", f"failed {_count_en(failed, 'time')}"))
    if asked:
        parts.append(T(f"{asked} {plural(asked, 'раз', 'раза', 'раз')} спросила разрешения",
                       f"asked your permission {_count_en(asked, 'time')}"))
    if declined:
        parts.append(T(f"{declined} {plural(declined, 'раз', 'раза', 'раз')} услышала «нет»",
                       f"heard “no” {_count_en(declined, 'time')}"))
    if stopped:
        parts.append(T(f"{stopped} {plural(stopped, 'раз', 'раза', 'раз')} меня остановили",
                       f"was stopped {_count_en(stopped, 'time')}"))
    if blocked:
        count = len(blocked)
        what = next((w for w in (describe(e.tool) for e in blocked) if w), "")  # an action the Never rule refused
        if what:
            rule = T(f"«{what}» стоит на «Никогда»", f"“{what}” is set to Never")
            parts.append(T(f"{count} {plural(count, 'действие', 'действия', 'действий')} не сделала, потому что {rule}",
                           f"refused {_count_en(count, 'action')} because {rule}"))
        else:  # refused for another reason (a command that tried to loosen a rule)
            parts.append(T(f"{count} {plural(count, 'раз', 'раза', 'раз')} отказала", f"refused {_count_en(count, 'time')}"))
    if not parts:
        return T("Сегодня я ещё ничего не делала.", "I haven't done anything yet today.")
    return T("Сегодня я ", "Today I ") + _joined(parts) + T(". Подробности — в журнале.", ". The details are in the Activity log.")
