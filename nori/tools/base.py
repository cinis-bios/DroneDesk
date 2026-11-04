"""The tool contract and registry.

A tool is the only thing that touches Windows. The command engine and the
local LLM can both *propose* a tool call; neither can run anything except
through Registry.execute, which validates parameters, checks risk, and turns
every failure into an honest Russian Result instead of an exception.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

log = logging.getLogger("nori.tools")


class Risk(Enum):
    LOW = "low"  # runs immediately: open, volume, pause, screenshot
    MEDIUM = "medium"  # runs immediately, but logged: typing text, closing an app
    HIGH = "high"  # needs an explicit "да" first: send a message, delete


@dataclass(frozen=True)
class Param:
    kind: type  # str, int, float, list
    required: bool = True
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | None = None
    description: str = ""


@dataclass
class Result:
    ok: bool
    say: str  # short Russian line for TTS and the avatar bubble
    detail: str = ""  # longer text for the UI / log, never spoken

    @staticmethod
    def done(say: str = "Готово.", detail: str = "") -> "Result":
        return Result(True, say, detail)

    @staticmethod
    def fail(say: str = "Не удалось выполнить команду.", detail: str = "") -> "Result":
        return Result(False, say, detail)


@dataclass
class Tool:
    id: str
    description: str  # Russian, also what the local LLM is shown
    handler: Callable[..., Result]
    params: dict[str, Param] = field(default_factory=dict)
    risk: Risk = Risk.LOW
    confirm_text: Callable[[dict[str, Any]], str] | None = None  # for HIGH risk


class ValidationError(Exception):
    pass


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.id in self._tools:
            raise ValueError(f"duplicate tool id {tool.id}")
        self._tools[tool.id] = tool
        return tool

    def get(self, tool_id: str) -> Tool | None:
        return self._tools.get(tool_id)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def validate(self, tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
        """Returns cleaned params or raises ValidationError. Unknown params are refused,
        not ignored - an LLM inventing an argument is a signal, not noise."""
        tool = self._tools.get(tool_id)
        if tool is None:
            raise ValidationError(f"unknown tool {tool_id!r}")
        unknown = set(params) - set(tool.params)
        if unknown:
            raise ValidationError(f"unknown params {sorted(unknown)} for {tool_id}")
        clean: dict[str, Any] = {}
        for name, spec in tool.params.items():
            if name not in params or params[name] is None:
                if spec.required:
                    raise ValidationError(f"missing param {name!r} for {tool_id}")
                continue
            value = params[name]
            if spec.kind is int and isinstance(value, float) and value == int(value):
                value = int(value)
            if spec.kind is float and isinstance(value, int):
                value = float(value)
            if not isinstance(value, spec.kind) or (spec.kind is int and isinstance(value, bool)):
                raise ValidationError(f"param {name!r} must be {spec.kind.__name__}")
            if spec.minimum is not None and value < spec.minimum:
                raise ValidationError(f"param {name!r} below {spec.minimum}")
            if spec.maximum is not None and value > spec.maximum:
                raise ValidationError(f"param {name!r} above {spec.maximum}")
            if spec.choices is not None and value not in spec.choices:
                raise ValidationError(f"param {name!r} must be one of {spec.choices}")
            if spec.kind is str and not value.strip():
                raise ValidationError(f"param {name!r} is empty")
            clean[name] = value
        return clean

    def execute(self, tool_id: str, params: dict[str, Any]) -> Result:
        """Validate then run. Never raises; a tool that throws becomes a failed Result."""
        try:
            clean = self.validate(tool_id, params)
        except ValidationError as error:
            log.warning("validation failed: %s", error)
            return Result.fail("Не поняла параметры команды.", str(error))
        tool = self._tools[tool_id]
        try:
            result = tool.handler(**clean)
        except Exception as error:  # noqa: BLE001 - a tool must never take NORI down
            log.exception("tool %s failed", tool_id)
            return Result.fail("Не удалось выполнить команду.", f"{type(error).__name__}: {error}")
        if not isinstance(result, Result):
            log.error("tool %s returned %r instead of Result", tool_id, result)
            return Result.fail("Не удалось выполнить команду.", "tool returned no result")
        log.info("tool %s ok=%s %s", tool_id, result.ok, "" if result.ok else (result.say or "")[:120])
        return result
