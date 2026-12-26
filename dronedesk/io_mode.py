"""How the user talks to her and how she answers (docs/V3_PLAN.md, Part A): two switches, `io.input` and `io.output`,
each "voice", "text" or "both". Everything that asks "should she listen?" or "should she speak?" asks here, so the
nine combinations behave the same everywhere.

Memory follows the mode: what a mode does not use is not loaded (the application loads and unloads it), so a
text-only DroneDesk keeps neither the speech recogniser nor the voice models in memory.
"""

from __future__ import annotations

import datetime as dt
from typing import Callable

MODES = ("voice", "text", "both")
NIGHT = (23, 5)  # the same hours as night quiet (hidden.py)


def _mode(value: str, default: str) -> str:
    return value if value in MODES else default


def input_mode(settings) -> str:
    return _mode(getattr(getattr(settings, "io", None), "input", "both"), "both")


def output_mode(settings) -> str:
    return _mode(getattr(getattr(settings, "io", None), "output", "voice"), "voice")


def hears(settings) -> bool:
    """Is the speech recogniser wanted (her name, the hotkey to talk)?"""
    return input_mode(settings) != "text"


def types(settings) -> bool:
    """Is typing to her offered?"""
    return input_mode(settings) != "voice"


def voice_wanted(settings) -> bool:
    """Should the voice models be in memory? Night text and quiet mode do not unload them: they pass by themselves."""
    return output_mode(settings) != "text"


def night_text(settings, now: Callable[[], float] | None = None) -> bool:
    """`io.night_text` and it is night (night quiet's hours, and night quiet on)."""
    io = getattr(settings, "io", None)
    if not getattr(io, "night_text", False) or not getattr(getattr(settings, "ui", None), "night_quiet", True):
        return False
    hour = dt.datetime.fromtimestamp(now()).hour if now is not None else dt.datetime.now().hour
    return hour >= NIGHT[0] or hour < NIGHT[1]


def speaks(settings, now: Callable[[], float] | None = None) -> bool:
    """Is what she says right now said aloud? (Quiet mode is asked separately, as before.)"""
    return voice_wanted(settings) and not night_text(settings, now)


def label(kind: str, value: str) -> str:
    """For the settings and the tray: "Голос и текст" / "Voice and text"."""
    from .i18n import T

    names = {"voice": T("Голосом", "Voice"), "text": T("Текстом", "Text"), "both": T("Голос и текст", "Voice and text")}
    return names.get(value, value)


def summary(settings) -> str:
    """One line for the tray: "Ввод: голос и текст · Ответ: голосом"."""
    from .i18n import T

    return (f"{T('Ввод', 'Input')}: {label('input', input_mode(settings)).lower()} · "
            f"{T('Ответ', 'Reply')}: {label('output', output_mode(settings)).lower()}")
