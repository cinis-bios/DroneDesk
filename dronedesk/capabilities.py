"""What she understands, as one list: the chat's suggestions while typing (docs/V3_PLAN.md, Part B) and the "what she can
do" page (idea 18) are both built from it. The examples are the ones the Commands page has always shown
(ui/help_dialog.py), plus the user's own commands."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable

from . import i18n

_PARENS = re.compile(r"\s*\([^)]*\)")
_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class Phrase:
    group: str
    text: str  # as it is said; "…" marks the place for the user's own words

    @property
    def stem(self) -> str:
        """What goes into the box when it is chosen: up to the "…", where the user's own words go."""
        head, mark, _ = self.text.partition("…")
        return head.rstrip() + " " if mark else self.text


def _norm(text: str) -> str:
    return _SPACES.sub(" ", text.lower().replace("ё", "е")).strip()


def catalog(english: bool | None = None) -> tuple[tuple[str, str], ...]:
    from .ui.help_dialog import COMMANDS, COMMANDS_EN

    return COMMANDS_EN if (i18n.en() if english is None else english) else COMMANDS


def phrases(english: bool | None = None, custom: Iterable[str] = ()) -> list[Phrase]:
    """Every example phrase, in the catalog's order; the user's own commands first (they are what they say most)."""
    found: list[Phrase] = []
    seen: set[str] = set()
    mine = i18n.T("Мои команды", "My commands")
    for text in custom:
        text = text.strip()
        if text and _norm(text) not in seen:
            seen.add(_norm(text))
            found.append(Phrase(mine, text))
    for group, examples in catalog(english):
        for example in examples.split("·"):
            for text in _split(_PARENS.sub("", example).strip().rstrip(",")):
                if _norm(text) not in seen:
                    seen.add(_norm(text))
                    found.append(Phrase(group, text))
    return found


def _split(text: str) -> list[str]:
    """One example of the catalog as the phrases it holds. "проверка: кто ты, кто лучше" is a short label and a list;
    "everything else goes to the local model, if Ollama is running: tell me what a black hole is" is a note and one
    example; "are you real, who is the best" is a list."""
    if not text:
        return []
    if ":" in text and not re.search(r"\d:\d", text):
        head, tail = (part.strip() for part in text.rsplit(":", 1))
        if len(head.split()) > 3:
            return [tail] if tail else []
        text = tail
    if " — " in text:  # "Esc два раза — стоп": a key to press, not words to say
        return []
    if "," in text and not text.endswith("…"):  # a list; but "запомни, что я люблю кофе" is one phrase
        return [part.strip() for part in re.split(r",(?!\s*(?:что|чтобы)\b)\s*", text) if part.strip()]
    return [text]


def suggest(typed: str, english: bool | None = None, custom: Iterable[str] = (), limit: int = 4) -> list[Phrase]:
    """The phrases that what is typed so far may become: those that start with it first, then those with a word that
    does. Nothing for one letter, or for a phrase already typed in full."""
    words = _norm(typed)
    if len(words) < 2:
        return []
    starts, inside = [], []
    for phrase in phrases(english, custom):
        said = _norm(phrase.text.replace("…", ""))
        if said == words:
            return []
        if said.startswith(words):
            starts.append(phrase)
        elif len(words) >= 3 and (" " + words) in (" " + said) and not said.startswith(words):
            inside.append(phrase)
    return (starts + inside)[:limit]
