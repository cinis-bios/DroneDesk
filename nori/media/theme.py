"""Per-character accent tokens for the player: Uzi purple, the disassembly drones and Cyn in shades of gold."""

from __future__ import annotations

from dataclasses import dataclass

ACCENTS = {
    "uzi": "#a35cff",
    "n": "#f2c230",
    "v": "#e6a92e",
    "j": "#d9b24a",
    "cyn": "#f5d36b",
    "nori": "#6fd0ff",
}
DEFAULT = "#a35cff"


@dataclass(frozen=True)
class Tokens:
    accent: str
    panel: str = "#141226"  # glass base (drawn with alpha)
    panel_edge: str = "#2a2546"
    text: str = "#f2f0ff"
    text_dim: str = "#a7a2c4"


def accent_for(character_id: str, nori_accent: str = "") -> str:
    if character_id == "nori" and _valid(nori_accent):
        return nori_accent
    return ACCENTS.get(character_id, DEFAULT)


def tokens_for(character_id: str, nori_accent: str = "") -> Tokens:
    return Tokens(accent_for(character_id, nori_accent))


def _valid(color: str) -> bool:
    return isinstance(color, str) and len(color) == 7 and color.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in color[1:])
