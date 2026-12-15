"""The tool contract and registry.

A tool is the only thing that touches Windows, files or the network. The command engine, the plan executor and the local
LLM can all *propose* a tool call; none of them can run anything except through Registry.execute, which validates the
parameters, checks the tool is available right now, keeps to its time limit, and turns every failure into an honest Russian
Result instead of an exception.

Who may run a tool without asking is not decided here: `Tool.access` classifies it, and the permission manager
(productivity/permissions.py) decides. The language model has no say in either.
"""

from __future__ import annotations

import inspect
import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

log = logging.getLogger("dronedesk.tools")


class Risk(Enum):
    LOW = "low"  # runs immediately: open, volume, pause, screenshot
    MEDIUM = "medium"  # runs immediately, but logged: typing text, closing an app
    HIGH = "high"  # needs an explicit "да" first: send a message, delete


class Access(Enum):
    """What a tool does to the user's things: the permission manager's only input."""
    READ = "read"  # reads: the calendar, a folder, an e-mail
    LOCAL = "local"  # a new local thing that harms nothing: a reminder, a new document
    SENSITIVE = "sensitive"  # changes something that exists: edit a document, move a file, change an event
    HIGH = "high"  # cannot be taken back or leaves the computer: send an e-mail, delete, share


_ACCESS_OF_RISK = {Risk.LOW: Access.LOCAL, Risk.MEDIUM: Access.LOCAL, Risk.HIGH: Access.HIGH}

_KIND_SCHEMA = {str: "string", int: "integer", float: "number", bool: "boolean", list: "array", dict: "object"}


@dataclass(frozen=True)
class Param:
    kind: type  # str, int, float, bool, list, dict
    required: bool = True
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] | None = None
    description: str = ""
    max_length: int | None = None  # for str and list: a model writing a novel into a field is refused


@dataclass
class Result:
    ok: bool
    say: str  # short Russian line for TTS and the avatar bubble
    detail: str = ""  # longer text for the UI / log, never spoken
    data: dict | None = None  # structured output for the next step of a plan ({"path": ..., "items": [...]})

    @staticmethod
    def done(say: str = "Готово.", detail: str = "", data: dict | None = None) -> "Result":
        return Result(True, say, detail, data)

    @staticmethod
    def fail(say: str = "Не удалось выполнить команду.", detail: str = "", data: dict | None = None) -> "Result":
        return Result(False, say, detail, data)


@dataclass
class Tool:
    id: str
    description: str  # Russian, also what the local LLM is shown
    handler: Callable[..., Result]
    params: dict[str, Param] = field(default_factory=dict)
    risk: Risk = Risk.LOW
    confirm_text: Callable[[dict[str, Any]], str] | None = None  # the question asked before it runs
    access: Access | None = None  # None: derived from `risk`
    category: str = ""  # "reminders", "files", "gmail"...: the first stage of routing a request to the model
    timeout_s: float | None = None  # None: runs on the caller's thread with no limit (the old local tools)
    connector: str = ""  # the connector it needs ("google"): unavailable while that one is not connected
    returns: str = ""  # what `Result.data` holds, for the plan executor and the documentation
    available: Callable[[], str] | None = None  # () -> "" when it can run, else the Russian reason it cannot

    def __post_init__(self) -> None:
        if self.access is None:
            self.access = _ACCESS_OF_RISK[self.risk]
        elif self.access is Access.HIGH and self.risk is not Risk.HIGH:
            self.risk = Risk.HIGH  # the two never disagree: old code that looks at `risk` asks too

    @property
    def wants_cancel(self) -> bool:
        try:
            return "cancel" in inspect.signature(self.handler).parameters
        except (TypeError, ValueError):
            return False

    def schema(self) -> dict:
        """JSON Schema of the input, for the documentation and the model's short tool list."""
        props: dict[str, dict] = {}
        for name, spec in self.params.items():
            prop: dict[str, Any] = {"type": _KIND_SCHEMA.get(spec.kind, "string")}
            if spec.description:
                prop["description"] = spec.description
            if spec.choices:
                prop["enum"] = list(spec.choices)
            if spec.minimum is not None:
                prop["minimum"] = spec.minimum
            if spec.maximum is not None:
                prop["maximum"] = spec.maximum
            if spec.max_length is not None:
                prop["maxLength" if spec.kind is str else "maxItems"] = spec.max_length
            props[name] = prop
        return {"type": "object", "properties": props, "required": [n for n, s in self.params.items() if s.required],
                "additionalProperties": False}


class ValidationError(Exception):
    pass


@dataclass
class LogEntry:
    tool: str
    ok: bool
    ms: float
    error: str = ""  # the exception type or the validation message; never the parameter values


class Registry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self.log_sink: Callable[[LogEntry], None] | None = None  # the tool log (productivity/store.py)
        self.connected: Callable[[str], str] | None = None  # (connector) -> "" or why it is not usable now

    def register(self, tool: Tool) -> Tool:
        if tool.id in self._tools:
            raise ValueError(f"duplicate tool id {tool.id}")
        self._tools[tool.id] = tool
        return tool

    def get(self, tool_id: str) -> Tool | None:
        return self._tools.get(tool_id)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def in_category(self, category: str) -> list[Tool]:
        return [t for t in self._tools.values() if t.category == category]

    def validate(self, tool_id: str, params: dict[str, Any]) -> dict[str, Any]:
        """Returns cleaned params or raises ValidationError. Unknown params are refused,
        not ignored - an LLM inventing an argument is a signal, not noise."""
        tool = self._tools.get(tool_id)
        if tool is None:
            raise ValidationError(f"unknown tool {tool_id!r}")
        if not isinstance(params, dict):
            raise ValidationError("params must be an object")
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
            if spec.kind is float and isinstance(value, int) and not isinstance(value, bool):
                value = float(value)
            if not isinstance(value, spec.kind) or (spec.kind in (int, float) and isinstance(value, bool)):
                raise ValidationError(f"param {name!r} must be {spec.kind.__name__}")
            if spec.minimum is not None and value < spec.minimum:
                raise ValidationError(f"param {name!r} below {spec.minimum}")
            if spec.maximum is not None and value > spec.maximum:
                raise ValidationError(f"param {name!r} above {spec.maximum}")
            if spec.choices is not None and value not in spec.choices:
                raise ValidationError(f"param {name!r} must be one of {spec.choices}")
            if spec.kind is str and not value.strip():
                raise ValidationError(f"param {name!r} is empty")
            if spec.kind is str and "\x00" in value:
                raise ValidationError(f"param {name!r} has a NUL character")
            if spec.max_length is not None and spec.kind in (str, list) and len(value) > spec.max_length:
                raise ValidationError(f"param {name!r} longer than {spec.max_length}")
            clean[name] = value
        return clean

    def unavailable(self, tool: Tool) -> str:
        """"" when the tool can run now, else why not (in Russian, for the user)."""
        if tool.connector and self.connected is not None:
            reason = self.connected(tool.connector)
            if reason:
                return reason
        if tool.available is not None:
            try:
                return tool.available() or ""
            except Exception:  # noqa: BLE001
                log.exception("availability check of %s failed", tool.id)
                return "Эта функция сейчас недоступна."
        return ""

    def execute(self, tool_id: str, params: dict[str, Any], cancel: threading.Event | None = None) -> Result:
        """Validate then run. Never raises; a tool that throws becomes a failed Result."""
        started = time.perf_counter()
        try:
            clean = self.validate(tool_id, params)
        except ValidationError as error:
            log.warning("validation failed: %s", error)
            self._log(tool_id, False, started, f"validation: {error}")
            return Result.fail("Не поняла параметры команды.", str(error))
        tool = self._tools[tool_id]
        reason = self.unavailable(tool)
        if reason:
            self._log(tool_id, False, started, "unavailable")
            return Result.fail(reason)
        if cancel is not None and cancel.is_set():
            self._log(tool_id, False, started, "cancelled")
            return Result.fail("Отменено.")
        if tool.wants_cancel:
            clean = {**clean, "cancel": cancel or threading.Event()}
        try:
            result = self._call(tool, clean)
        except TimeoutError:
            log.warning("tool %s timed out after %.0f s", tool_id, tool.timeout_s or 0)
            self._log(tool_id, False, started, "timeout")
            return Result.fail("Сервис не ответил вовремя. Попробуйте позже.")
        except Exception as error:  # noqa: BLE001 - a tool must never take DroneDesk down
            log.exception("tool %s failed", tool_id)
            self._log(tool_id, False, started, type(error).__name__)
            return Result.fail("Не удалось выполнить команду.", f"{type(error).__name__}: {error}")
        if not isinstance(result, Result):
            log.error("tool %s returned %r instead of Result", tool_id, result)
            self._log(tool_id, False, started, "no result")
            return Result.fail("Не удалось выполнить команду.", "tool returned no result")
        log.info("tool %s ok=%s %s", tool_id, result.ok, "" if result.ok else (result.say or "")[:120])
        self._log(tool_id, result.ok, started)
        return result

    @staticmethod
    def _call(tool: Tool, params: dict[str, Any]) -> Result:
        if tool.timeout_s is None:
            return tool.handler(**params)
        box: dict[str, Any] = {}

        def run() -> None:
            try:
                box["result"] = tool.handler(**params)
            except BaseException as error:  # noqa: BLE001 - carried back to the caller's thread
                box["error"] = error

        worker = threading.Thread(target=run, name=f"tool-{tool.id}", daemon=True)
        worker.start()
        worker.join(tool.timeout_s)
        if worker.is_alive():
            if "cancel" in params:
                params["cancel"].set()  # a tool that listens stops; one that does not is left to finish on its own
            raise TimeoutError(tool.id)
        if "error" in box:
            raise box["error"]
        return box.get("result")  # type: ignore[return-value]

    def _log(self, tool_id: str, ok: bool, started: float, error: str = "") -> None:
        if self.log_sink is None:
            return
        try:
            self.log_sink(LogEntry(tool_id, ok, (time.perf_counter() - started) * 1000, error))
        except Exception:  # noqa: BLE001 - the log must never break a command
            log.exception("tool log failed")
