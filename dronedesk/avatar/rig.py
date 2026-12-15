"""A character made of PNG layers, and which layers to show for each of DroneDesk's UI states.

The importer (import_avatar.py) writes a folder with avatar.json plus trimmed
PNGs; this module reads it back and answers one question: "for this state,
this blink, this loudness, which pictures go where?". It has no Qt in it, so
every rule is testable; the widget in ui/avatar.py only paints the answer.

Draw order is fixed: bottom, eyes, mid, mouth, top, desk. Everything that can
change (eyes, mouth) is its own picture, so the rest is composed once. The desk
is its own picture too: the character moves behind it, the desk stays put.

A model with parts (the mini PNGtubers, "extras" in the manifest) is drawn as
tail, back, body, bottom, ears, eyes, mid, mouth, wear, top, arms, desk: the torso
("body") apart from the head (HEAD_ROLES, turning about `head_pivot`, the neck),
arms for an occupation (game, tablet), a tail that swings about its own pivot
under the desk, and the animal ears. "wear" is what the user put on her (V's
glasses): over the eyes and the mouth, under the front hair, as in the model.
A model without them is drawn as before.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path

from ..ui.uistate import UiState

log = logging.getLogger("dronedesk.avatar")

FORMAT = 1
ROLES = ("back", "body", "bottom", "eyes", "mid", "mouth", "top", "arms", "desk")
HEAD_ROLES = frozenset({"back", "bottom", "ears", "eyes", "mid", "mouth", "wear", "top"})  # what turns with the head
MAX_SIDE = 8192


@dataclass(frozen=True)
class Piece:
    file: str
    x: int
    y: int
    w: int
    h: int


@dataclass(frozen=True)
class Placed:
    role: str
    piece: Piece


def _piece(raw: dict) -> Piece:
    file = str(raw["file"])
    if Path(file).name != file or not file.lower().endswith(".png"):
        raise ValueError(f"unsafe file name {file!r}")
    piece = Piece(file, int(raw["x"]), int(raw["y"]), int(raw["w"]), int(raw["h"]))
    if not (0 < piece.w <= MAX_SIDE and 0 < piece.h <= MAX_SIDE):
        raise ValueError(f"bad size for {file}")
    return piece


class Rig:
    def __init__(self, folder: Path, manifest: dict) -> None:
        if manifest.get("format") != FORMAT:
            raise ValueError(f"unknown avatar format {manifest.get('format')!r}")
        self.folder = folder
        self.name = str(manifest.get("name", folder.name))
        self.credit = str(manifest.get("credit", ""))
        self.width, self.height = int(manifest["width"]), int(manifest["height"])
        if not (0 < self.width <= MAX_SIDE and 0 < self.height <= MAX_SIDE):
            raise ValueError("bad canvas size")
        self.aspect = self.height / self.width
        self.outfits = {
            name: {role: [_piece(p) for p in parts] for role, parts in outfit.items() if role in ROLES}
            for name, outfit in manifest["outfits"].items()
        }
        self.eyes = {
            name: {slot: [_piece(p) for p in pieces] for slot, pieces in slots.items()}
            for name, slots in manifest["eyes"].items()
        }
        self.mouths = {
            name: {slot: [_piece(p) for p in pieces] for slot, pieces in slots.items()}
            for name, slots in manifest["mouths"].items()
        }
        extras = manifest.get("extras") or {}
        pivot = extras.get("head_pivot")
        self.head_pivot: tuple[float, float] | None = (float(pivot[0]), float(pivot[1])) if pivot else None
        self.arms: dict[str, list[Piece]] = {str(name): [_piece(p) for p in pieces] for name, pieces in (extras.get("arms") or {}).items()}
        self.tails: dict[str, tuple[list[Piece], tuple[float, float]]] = {
            str(name): ([_piece(p) for p in tail["pieces"]], (float(tail["pivot"][0]), float(tail["pivot"][1])))
            for name, tail in (extras.get("tails") or {}).items()}
        self.ears: list[Piece] = [_piece(p) for p in extras.get("ears") or []]
        self.accessories: dict[str, list[Piece]] = {str(name): [_piece(p) for p in pieces]
                                                    for name, pieces in (extras.get("accessories") or {}).items()}
        self.looks: dict[str, dict] = dict(manifest["looks"])
        if "idle" not in self.looks:
            raise ValueError("avatar needs an 'idle' look")
        for file in self.files():
            if not (folder / file).is_file():
                raise ValueError(f"missing picture {file}")

    # ------------------------------------------------------------- loading

    @classmethod
    def load(cls, folder: Path) -> "Rig | None":
        """The avatar in `folder`, or None (with the reason logged) if it is absent or broken."""
        manifest_path = folder / "avatar.json"
        if not manifest_path.is_file():
            return None
        try:
            return cls(folder, json.loads(manifest_path.read_text(encoding="utf-8")))
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("avatar in %s is unusable: %s", folder, error)
            return None

    @property
    def desk(self) -> Piece | None:
        """The desk picture of the default outfit; None for a model without a separate desk."""
        outfit = self.outfits.get("default") or next(iter(self.outfits.values()), {})
        parts = outfit.get("desk") or []
        return parts[0] if parts else None

    @property
    def below(self) -> int:
        """How far (canvas pixels) the longest tail hangs under the lower edge of the picture; 0 without tails."""
        ends = [p.y + p.h for pieces, _pivot in self.tails.values() for p in pieces]
        return max(0, max(ends) - self.height) if ends else 0

    def files(self) -> set[str]:
        out: set[str] = set()
        out.update(p.file for pieces in self.arms.values() for p in pieces)
        out.update(p.file for pieces, _pivot in self.tails.values() for p in pieces)
        out.update(p.file for p in self.ears)
        out.update(p.file for pieces in self.accessories.values() for p in pieces)
        for outfit in self.outfits.values():
            out.update(p.file for parts in outfit.values() for p in parts)
        for group in (*self.eyes.values(), *self.mouths.values()):
            out.update(p.file for pieces in group.values() for p in pieces)
        return out

    # ------------------------------------------------------------ choosing

    def look_name(self, state: UiState, asleep: bool, seconds_in_state: float) -> str:
        if asleep and "asleep" in self.looks:
            return "asleep"
        if state is UiState.PROCESSING:
            long = self.looks.get("processing_long")
            if long and seconds_in_state >= float(long.get("after", 1.5)):
                return "processing_long"
            return "processing" if "processing" in self.looks else "idle"
        name = {UiState.LISTENING: "listening", UiState.SPEAKING: "speaking", UiState.ERROR: "error"}.get(state, "idle")
        return name if name in self.looks else "idle"

    @staticmethod
    def mouth_slot(level: float) -> str:
        """How open the mouth is for a loudness 0..1."""
        if level < 0.07:
            return "closed"
        if level < 0.25:
            return "small"
        if level < 0.5:
            return "mid"
        return "wide"

    def compose(self, look_name: str, *, blink: bool = False, level: float = 0.0, beat: int = 0,
                eyes: str | None = None, arms: str | None = None, tail: str | None = None, ears: bool = False,
                wear: tuple[str, ...] = ()) -> list[Placed]:
        """The pictures to draw, back to front. `beat` rotates between equivalent mouth frames; `eyes` swaps in
        another expression for a moment (a quirk, the wide eyes of a running command) when the model has it.
        `arms` (game | tablet), `tail` (pet | cable), `ears` and `wear` (accessories by name) add those parts when
        the model has them; a name it does not have is simply not drawn."""
        look = self.looks.get(look_name) or self.looks["idle"]
        outfit = self.outfits.get(look.get("outfit", "default")) or next(iter(self.outfits.values()))
        eye_set = (self.eyes.get(eyes) if eyes else None) or self.eyes.get(look.get("eyes", "normal")) or next(iter(self.eyes.values()))
        closed = bool(look.get("eyes_closed")) or (blink and bool(look.get("blink", True)))
        eye_pieces = (eye_set.get("closed") if closed else None) or eye_set.get("open") or []

        mouth_set = self.mouths.get(look.get("mouth", "normal")) or next(iter(self.mouths.values()))
        slot = self.mouth_slot(level) if look.get("talk") else "closed"
        candidates = mouth_set.get(slot) or mouth_set.get("mid" if slot == "wide" else "closed") or mouth_set.get("closed") or []
        mouth_pieces = [candidates[beat % len(candidates)]] if candidates else []

        placed: list[Placed] = [Placed("tail", p) for p in (self.tails[tail][0] if tail in self.tails else [])]
        placed += [Placed("back", p) for p in outfit.get("back", [])]
        placed += [Placed("body", p) for p in outfit.get("body", [])]
        placed += [Placed("bottom", p) for p in outfit.get("bottom", [])]
        placed += [Placed("ears", p) for p in (self.ears if ears else [])]
        placed += [Placed("eyes", p) for p in eye_pieces]
        placed += [Placed("mid", p) for p in outfit.get("mid", [])]
        placed += [Placed("mouth", p) for p in mouth_pieces]
        placed += [Placed("wear", p) for name in wear for p in self.accessories.get(name, [])]
        placed += [Placed("top", p) for p in outfit.get("top", [])]
        placed += [Placed("arms", p) for p in (self.arms.get(arms) if arms else None) or outfit.get("arms", [])]
        placed += [Placed("desk", p) for p in outfit.get("desk", [])]
        return placed
