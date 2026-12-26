"""Two-stage routing for requests the deterministic rules did not understand.

Stage 1 (here, no model): which category the request is about, by keywords ("письм" -> gmail, "напомн" -> reminders).
Stage 2 (the model): it is shown its usual short list plus at most MAX_TOOLS tools of that one category, never all of
them: on a processor every line of prompt costs time, and a small model picks better from five than from eighty.

High-risk tools (send, delete) are never shown to the model. They exist only behind the deterministic rules and a
spoken "да". Whatever the model proposes is validated by the registry; `repair` fixes the usual small-model slips once
(a number written as a string, one value where a list was wanted, a date written as text), and anything still wrong is
refused, not guessed.
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from ..tools.base import Access, Registry, Tool

MAX_TOOLS = 6

CATEGORIES: list[tuple[str, str]] = [  # (category, stems): the first that matches wins
    ("gmail", r"письм|почт|gmail|джимейл|ответ\w* на|черновик|вложени"),
    ("calendar", r"календар|встреч|событи|созвон|свободн\w+ врем"),
    ("reminders", r"напомн|напомин|отлож|просроч"),
    ("drive", r"гугл диск|google диск|google drive|на диске|драйв"),
    ("gdocs", r"гугл док|google док|google docs"),
    ("gsheets", r"гугл таблиц|google таблиц|google sheets"),
    ("documents", r"документ|ворд|word|эксел|excel|таблиц|презентац|pdf|пдф|отчет|отчёт|перескаж|краткое содержани"),
    ("files", r"файл|папк|загрузк|рабоч\w+ стол|переимен|перемест|скопир"),
    ("memory", r"запомн|помнишь|памят|проект"),
    ("web", r"https?://|сайт|страниц|стать|ссылк"),
    ("briefing", r"итог|сводк|брифинг|что у меня|план на"),
    ("connectors", r"подключ|сервис|аккаунт"),
]


def category_of(text: str) -> str | None:
    lowered = text.lower().replace("ё", "е")
    for category, stems in CATEGORIES:
        if re.search(stems, lowered):
            return category
    return None


def _describe(tool: Tool) -> str:
    params = ", ".join(f'"{name}": {_kind(spec)}' for name, spec in tool.params.items())
    return f"{tool.description}; params: {{{params}}}"


def _kind(spec) -> str:
    if spec.choices:
        return "|".join(f'"{c}"' for c in spec.choices)
    return {str: "текст", int: "число", float: "число", bool: "true|false", list: "[список]"}.get(spec.kind, "текст")


def tools_for(text: str, registry: Registry) -> dict[str, str]:
    """{tool id: description for the prompt} of the request's category: the tools that can run now, no high-risk ones."""
    category = category_of(text)
    if category is None:
        return {}
    chosen = [t for t in registry.in_category(category) if t.access is not Access.HIGH and not registry.unavailable(t)]
    chosen.sort(key=lambda t: (t.access is Access.SENSITIVE, t.id))  # reading first, changing last
    return {t.id: _describe(t) for t in chosen[:MAX_TOOLS]}


_TRUE = {"true", "да", "yes", "1"}
_FALSE = {"false", "нет", "no", "0"}


def repair(tool: Tool, params: dict[str, Any], now: float) -> dict[str, Any]:
    """One pass over the usual slips; the registry still validates the result. Unknown names are dropped."""
    fixed: dict[str, Any] = {}
    for name, value in params.items():
        spec = tool.params.get(name)
        if spec is None:
            continue
        if spec.kind is int and isinstance(value, str):
            moment = _moment(value, now) if name in ("due", "start") else None
            if moment is not None:
                value = moment
            elif re.fullmatch(r"-?\d+", value.strip()):
                value = int(value.strip())
        elif spec.kind is float and isinstance(value, str) and re.fullmatch(r"-?\d+(?:[.,]\d+)?", value.strip()):
            value = float(value.strip().replace(",", "."))
        elif spec.kind is bool and isinstance(value, str) and value.strip().lower() in _TRUE | _FALSE:
            value = value.strip().lower() in _TRUE
        elif spec.kind is list and isinstance(value, (str, int, float)):
            value = [value]
        elif spec.kind is str and isinstance(value, (int, float)) and not isinstance(value, bool):
            value = str(value)
        fixed[name] = value
    return fixed


def _moment(text: str, now: float) -> int | None:
    """"2026-11-07T09:00", "2026-11-07 09:00", or a Russian phrase ("завтра в 9") -> epoch seconds."""
    try:
        return int(dt.datetime.fromisoformat(text.strip().replace("Z", "")).timestamp())
    except ValueError:
        pass
    from ..commands.when import parse_when

    when = parse_when(text, now)
    if (when is None or when.moment is None) and re.search(r"[a-z]", text.lower()) and not re.search(r"[а-яё]", text.lower()):
        # The model writes English moments in English mode ("in 10 minutes", "tomorrow at 9"): through the same bridge
        # that English voice commands take into Russian.
        from ..commands.english import duration_ru, normalize_en, when_ru

        words = normalize_en(text)
        later = re.fullmatch(r"in (.+)", words)
        russian = (f"через {duration_ru(later.group(1))}" if later and duration_ru(later.group(1)) else None) or when_ru(words)
        when = parse_when(russian, now) if russian else None
    return int(when.moment) if when is not None and when.moment is not None else None
