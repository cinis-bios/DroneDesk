"""The agent's model in the cloud: Claude, through Anthropic's official Python package (`anthropic`, in DroneDesk's .venv).

Off unless the user switches the agent to Cloud (agent.backend). What leaves the computer: the task's words, the action
list and the results of the steps (with secrets already hidden by privacy.redact). Every action still runs here, under the
same Allow / Ask / Never rules; the model only proposes. The key lives in Windows Credential Manager ("DroneDesk/
agent.anthropic"), never in settings.json, the log or a prompt.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("dronedesk.agent.cloud")

VAULT_NAME = "agent.anthropic"
FULL_MODEL = "claude-opus-5-5"
FAST_MODEL = "claude-haiku-5-5"
_FALLBACK_BETA = "server-side-fallback-2026-07-01"


def vault():
    from ..productivity.credentials import default_vault

    return default_vault()


def load_key(store=None) -> str:
    try:
        secret = (store or vault()).get(VAULT_NAME) or {}
    except Exception as error:  # noqa: BLE001 - a broken vault means "no key", said in the UI
        log.warning("key store: %s", type(error).__name__)
        return ""
    return str(secret.get("key", ""))


def save_key(key: str, store=None) -> None:
    (store or vault()).put(VAULT_NAME, {"key": key.strip()}, user="Anthropic API key")


def forget_key(store=None) -> bool:
    return (store or vault()).delete(VAULT_NAME)


def available() -> bool:
    """Is the `anthropic` package installed? Only looked up, never imported: the settings window asks this on the
    interface thread, and importing it there froze the window for 10-45 s on its first opening (PySide's import hook reads
    the source of each of its ~3,700 modules). It is imported when the cloud is first used, on the agent's own thread."""
    import importlib.util
    import sys

    if "anthropic" in sys.modules:
        return sys.modules["anthropic"] is not None
    try:
        return importlib.util.find_spec("anthropic") is not None
    except (ImportError, ValueError):
        return False


def to_claude(messages: list[dict]) -> tuple[str, list[dict]]:
    """The loop's chat (system first, then user/assistant) as Claude's request: the system text apart, and turns that
    alternate (two of the same role in a row are joined), starting with the user."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    turns: list[dict] = []
    for m in messages:
        if m["role"] == "system":
            continue
        if turns and turns[-1]["role"] == m["role"]:
            turns[-1]["content"] += "\n\n" + m["content"]
        else:
            turns.append({"role": m["role"], "content": m["content"]})
    if turns and turns[0]["role"] != "user":
        turns.insert(0, {"role": "user", "content": "…"})
    return system, turns


class ClaudeBrain:
    """One step: the reply text (one JSON object, as the loop's instructions ask), or None (cancelled or failed:
    `error` says why, in words the UI can show)."""

    def __init__(self, model: str = FULL_MODEL, effort: str = "medium", key: str | None = None, client=None,
                 timeout_s: float = 60.0) -> None:
        self.model, self.effort, self.timeout_s = model, effort, timeout_s
        self._key, self._client = key, client
        self.error = ""

    def _get_client(self):
        if self._client is None:
            import anthropic

            key = self._key if self._key is not None else load_key()
            if not key:
                raise LookupError("no key")
            self._client = anthropic.Anthropic(api_key=key, timeout=self.timeout_s, max_retries=2)
        return self._client

    def _request(self, messages: list[dict]):
        system, turns = to_claude(messages)
        client = self._get_client()
        common = dict(model=self.model, max_tokens=16000, system=system, messages=turns,
                      output_config={"effort": self.effort})
        if self.model.startswith("claude-haiku"):
            return client.messages.create(**common)
        # A policy decline on a false positive is re-run on a fallback model inside the same call, instead of a dead stop.
        return client.beta.messages.create(**common, betas=[_FALLBACK_BETA], fallbacks="default")

    def next(self, messages: list[dict], cancel: threading.Event) -> str | None:
        self.error = ""
        box: dict = {}

        def call() -> None:
            try:
                box["response"] = self._request(messages)
            except Exception as error:  # noqa: BLE001 - classified below, never raised into the loop
                box["error"] = error

        worker = threading.Thread(target=call, name="dronedesk-claude", daemon=True)
        worker.start()
        while worker.is_alive():
            worker.join(0.1)
            if cancel.is_set():
                return None  # the request finishes in the background and is thrown away
        if "error" in box:
            self.error = _describe(box["error"])
            log.warning("cloud model request failed: %s", self.error)
            return None
        response = box["response"]
        if getattr(response, "stop_reason", "") == "refusal":
            self.error = "refused"
            return None
        text = "".join(getattr(b, "text", "") for b in response.content if getattr(b, "type", "") == "text")
        return text.strip()


def _describe(error: Exception) -> str:
    if isinstance(error, LookupError):
        return "no key"
    try:
        import anthropic
    except ImportError:
        return type(error).__name__
    if isinstance(error, anthropic.AuthenticationError):
        return "key rejected"
    if isinstance(error, anthropic.PermissionDeniedError):
        return "key not allowed"
    if isinstance(error, anthropic.RateLimitError):
        return "rate limited"
    if isinstance(error, anthropic.BadRequestError):
        return "bad request: " + str(getattr(error, "message", ""))[:120]
    if isinstance(error, anthropic.APIStatusError):
        return f"server error {error.status_code}"
    if isinstance(error, anthropic.APIConnectionError):
        return "no connection"
    return type(error).__name__
