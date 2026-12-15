"""The five states the user sees, derived from the assistant's eight in exactly one place.

The assistant distinguishes more than a person needs (asleep vs. waiting for
the name, thinking vs. executing). The interface shows five, and nothing in the
UI keeps its own idea of "what is going on": every widget asks `to_ui()`.
"""

from __future__ import annotations

from enum import Enum

from ..assistant import State


class UiState(Enum):
    IDLE = "ожидание"
    LISTENING = "слушаю"
    PROCESSING = "обрабатываю"
    SPEAKING = "говорю"
    ERROR = "ошибка"


_MAP = {
    State.OFF: UiState.IDLE,
    State.SLEEPING: UiState.IDLE,
    State.WAITING: UiState.IDLE,
    State.LISTENING: UiState.LISTENING,
    State.THINKING: UiState.PROCESSING,
    State.EXECUTING: UiState.PROCESSING,
    State.SPEAKING: UiState.SPEAKING,
    State.ERROR: UiState.ERROR,
}


def to_ui(state: State) -> UiState:
    return _MAP[state]


def asleep(state: State) -> bool:
    """Asleep and merely idle look different (closed eyes, no halo), but both are IDLE."""
    return state in (State.SLEEPING, State.OFF)
