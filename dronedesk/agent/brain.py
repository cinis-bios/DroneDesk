"""The model behind the agent: Ollama on this computer, asked for exactly one JSON object per step.

Ollama's `format: "json"` makes even a small model answer with valid JSON, so a step is never lost to a stray sentence.
The request can be broken off at once (ai._open closes the connection), and nothing leaves the computer: the address
is the user's own Ollama (ai.url), the same one the conversation uses.
"""

from __future__ import annotations

import http.client
import json
import logging
import threading
import urllib.error
import re
import urllib.request
from typing import Callable, Protocol

from ..config import KEEP_ALIVE

log = logging.getLogger("dronedesk.agent.brain")


class Brain(Protocol):
    def next(self, messages: list[dict], cancel: threading.Event) -> str | None:
        """The model's reply to the conversation so far (one JSON object as text), or None: cancelled or unavailable."""
        ...


class OllamaBrain:
    def __init__(self, ai_config, agent_config=None, model: str = "") -> None:
        self.ai = ai_config  # config.AiConfig: url, model, threads, timeout
        self.agent = agent_config  # config.AgentConfig: its own model, if chosen
        self.fixed = model  # this exact model (the fast one of a TwoModelBrain); "" = the agent's or the conversation's
        self.error = ""

    @property
    def model(self) -> str:
        if self.fixed:
            return self.fixed
        own = getattr(self.agent, "model", "") if self.agent is not None else ""
        return own or self.ai.model

    def next(self, messages: list[dict], cancel: threading.Event) -> str | None:
        from ..ai import _open

        self.error = ""
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
            "format": "json",
            "keep_alive": KEEP_ALIVE,
            "options": {"num_predict": 320, "temperature": 0.2,
                        **({"num_thread": self.ai.threads} if getattr(self.ai, "threads", 0) > 0 else {})},
        }).encode()
        request = urllib.request.Request(f"{self.ai.url}/api/chat", data=body, headers={"Content-Type": "application/json"})
        try:
            with _open(request, max(30.0, float(getattr(self.ai, "timeout_s", 90.0))), cancel) as response:
                data = json.loads(response.read())
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as error:
            if cancel.is_set():
                return None
            self.error = type(error).__name__
            log.warning("agent model request failed: %s", error)
            return None
        if cancel.is_set():
            return None
        return str((data.get("message") or {}).get("content", ""))


# What makes a task hard for a small model: reading something first (a page, a mail, a document), writing code, or a long
# request. Several actions in one request count too (assistant.several_actions).
_HARD_WORDS = re.compile(
    r"прочитай|прочти|перескажи|кратко|страниц|сайт|почт|письм|документ|таблиц|файл|скрипт|код\b|посчитай|вычисли|сравни|"
    r"read|summari|page|site|mail|document|sheet|file|script|code|calculat|comput|compare", re.IGNORECASE)


def is_hard(task: str) -> bool:
    from ..assistant import several_actions  # here, not at the top: the assistant imports this package

    return several_actions(task) or bool(_HARD_WORDS.search(task)) or len(task.split()) > 14


class TwoModelBrain:
    """A fast model for simple tasks, the full one for hard ones (is_hard), and the full one for the rest of a task as soon
    as the fast one gives an unusable reply (AgentRun calls escalate()). The rule is the code's, never a model's."""

    def __init__(self, fast, full, hard: Callable[[str], bool] = is_hard) -> None:
        self.fast, self.full, self.hard = fast, full, hard
        self.current = full
        self.error = ""

    @property
    def model(self) -> str:
        return getattr(self.current, "model", "")

    def begin(self, task: str) -> None:
        self.current = self.full if self.hard(task) else self.fast
        log.info("agent model: %s (%s task)", self.model, "hard" if self.current is self.full else "simple")

    def escalate(self) -> None:
        if self.current is not self.full:
            self.current = self.full
            log.info("agent model: %s takes over", self.model)

    def next(self, messages: list[dict], cancel: threading.Event) -> str | None:
        reply = self.current.next(messages, cancel)
        self.error = getattr(self.current, "error", "")
        if reply is None and self.current is not self.full and not cancel.is_set():
            self.escalate()  # the fast model is missing or broken: not a reason to fail the task
            reply = self.full.next(messages, cancel)
            self.error = getattr(self.full, "error", "")
        return reply


def make_brain(ai_config, agent_config):
    """The agent's brain from the settings: one model, or a fast and a full one when a fast model is set and differs.
    agent.backend "cloud": Claude (agent/cloud.py) instead of Ollama, with the same rule."""
    if getattr(agent_config, "backend", "local") == "cloud":
        from .cloud import ClaudeBrain

        full_name = agent_config.cloud_model or "claude-opus-5-5"
        fast_name = (agent_config.cloud_fast_model or "").strip()
        full = ClaudeBrain(full_name, effort="medium")
        if not fast_name or fast_name == full_name:
            return full
        return TwoModelBrain(ClaudeBrain(fast_name, effort="low"), full)
    full = OllamaBrain(ai_config, agent_config)
    fast_name = (getattr(agent_config, "fast_model", "") or "").strip()
    if not fast_name or fast_name == full.model:
        return full
    return TwoModelBrain(OllamaBrain(ai_config, agent_config, model=fast_name), full)


class SettingsBrain:
    """What the assistant holds: the brain is made anew from the settings at the start of every task, so a model chosen on
    the settings page applies to the next task without a restart."""

    def __init__(self, ai_config, agent_config, make: Callable = make_brain) -> None:
        self.ai, self.agent, self.make = ai_config, agent_config, make
        self.inner = None
        self.error = ""

    @property
    def model(self) -> str:
        return getattr(self.inner or self.make(self.ai, self.agent), "model", "")

    def begin(self, task: str) -> None:
        self.inner = self.make(self.ai, self.agent)
        begin = getattr(self.inner, "begin", None)
        if begin is not None:
            begin(task)

    def escalate(self) -> None:
        escalate = getattr(self.inner, "escalate", None)
        if escalate is not None:
            escalate()

    def next(self, messages: list[dict], cancel: threading.Event) -> str | None:
        if self.inner is None:
            self.inner = self.make(self.ai, self.agent)
        reply = self.inner.next(messages, cancel)
        self.error = getattr(self.inner, "error", "")
        return reply
