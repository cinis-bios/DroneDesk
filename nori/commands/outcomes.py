"""What a phrase turned out to be: the outcomes of commands/engine.py and its rule modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Call:
    tool: str
    params: dict[str, Any] = field(default_factory=dict)
    intent: str = ""


@dataclass
class Ask:
    question: str
    resume: Callable[[str], "Outcome"] | None = None


@dataclass
class Reply:
    text: str
    ok: bool = True


@dataclass
class NoMatch:
    text: str = ""


@dataclass
class Compound:
    """Two or more commands in one phrase ("поставь на паузу и поищи про пауков"): run in the order said."""
    calls: list[Call]


Outcome = Call | Ask | Reply | NoMatch | Compound
