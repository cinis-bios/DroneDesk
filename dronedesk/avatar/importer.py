"""Turns a PNGTuber Remix model into the PNG layers DroneDesk draws (see rig.py for the format).

A *profile* says which sprites in a particular model are its eyes and mouths,
which saved toggle is which outfit, and which expression DroneDesk shows in which
state. Models are laid out differently, so each supported one has a profile;
the rest of the pipeline (placing layers, cutting mouth sheets, trimming,
writing the manifest) is shared.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from .remix import Layer, Model, RemixError


@dataclass
class Parts:
    """What a model has besides one figure: a head that is its own group, arms for different occupations, tails, ears.
    Each is exported as its own picture so that the widget can move it by itself."""

    head: str  # the folder of the head: everything in it moves with the head
    back: list[str]  # folders of the hair behind the torso: they move with the head too, but are painted first
    face: str  # the face plate: the neck is measured on it
    arms: dict[str, str] = field(default_factory=dict)  # "game" | "tablet" | "afk" -> the sprite or folder
    tails: dict[str, str] = field(default_factory=dict)  # "pet" | "cable" -> the sprite
    ears: list[str] = field(default_factory=list)  # sprites of the animal ears
    accessories: dict[str, str] = field(default_factory=dict)  # "glasses" -> a sprite of the head that no toggle shows


@dataclass
class Profile:
    name: str
    title: str
    crop: tuple[float, float, float, float]  # x0, y0, x1, y1 in model coordinates
    scale: float  # model px -> exported px
    hide: list[str]  # sprites that must never be drawn (the readme panel)
    eyes_group: str  # folder holding every eye variant
    mouths_group: str  # folder holding every mouth variant
    outfits: dict[str, int]  # outfit name -> saved toggle (0-based)
    eyes: dict[str, dict[str, list[str]]]  # set -> {"open": [paths], "closed": [paths]}
    mouths: dict[str, dict[str, list[tuple[str, int | None]]]]  # set -> slot -> [(path, frame in sheet)]
    mouth_frames: int | None  # frames per mouth sheet, None when each mouth is its own picture
    looks: dict[str, dict]
    credit: str = ""
    pose_state: int = 0  # toggle used to place eyes and mouths
    desk: str = ""  # sprite of the desk: the picture ends at its lower edge (nothing hangs below it)
    parts: Parts | None = None  # the model's separate parts (the mini PNGtubers have them)


# ------------------------------------------------------------------ profiles

_E = "10.-FACE/2.-EYES/"
_M = "10.-FACE/4.-MOUTHS/"


def _sheet(sheet: str) -> dict[str, list[tuple[str, int | None]]]:
    """The 14-frame viseme strip: which frames are closed, slightly open, open, wide and round."""
    path = _M + sheet
    return {
        "closed": [(path, 4), (path, 12)],
        "small": [(path, 5), (path, 3), (path, 1)],
        "mid": [(path, 7), (path, 0), (path, 11)],
        "wide": [(path, 2), (path, 10)],
        "round": [(path, 6), (path, 8)],
    }


def _closed(name: str) -> list[str]:
    return [_E + name]


UZI = Profile(
    name="uzi",
    title="Узи (PNGTuber V.1)",
    crop=(-520.0, -900.0, 520.0, 320.0),  # head and shoulders; measured so no hair spike touches the edge
    scale=0.5,
    hide=["INSTRUCTIONS (read me)"],
    eyes_group="10.-FACE/2.-EYES",
    mouths_group="10.-FACE/4.-MOUTHS",
    outfits={"default": 0, "sleep": 7},
    eyes={
        "normal": {"open": [_E + "6.-EYES_NORMAL"], "closed": _closed("8.-EYES_CLOSED")},
        "wide": {"open": [_E + "7.-EYES_OPEN"], "closed": _closed("8.-EYES_CLOSED")},
        "sad": {"open": [_E + "4.-EYES_SAD"], "closed": _closed("8.-EYES_CLOSED")},
        "angry": {"open": [_E + "5.-EYES_ANGRY"], "closed": _closed("8.-EYES_CLOSED")},
        "scared": {"open": [_E + "3.-EYES_SCARED"], "closed": _closed("8.-EYES_CLOSED")},
    },
    mouths={"normal": _sheet("NORMAL MOUTH"), "angry": _sheet("ANGRY MOUTH")},
    mouth_frames=14,
    looks={
        "idle": {"outfit": "default", "eyes": "normal", "mouth": "normal", "blink": True},
        "asleep": {"outfit": "sleep", "eyes": "normal", "mouth": "normal", "eyes_closed": True},
        "listening": {"outfit": "default", "eyes": "wide", "mouth": "normal", "blink": False, "bounce": 1.0},
        "processing": {"outfit": "default", "eyes": "normal", "mouth": "normal", "blink": True, "scan": 1.0},
        "speaking": {"outfit": "default", "eyes": "normal", "mouth": "normal", "blink": True, "talk": True,
                     "bounce": 1.0},
        "error": {"outfit": "default", "eyes": "sad", "mouth": "angry", "blink": False},
    },
)

PROFILES = {UZI.name: UZI}


# ----------------------------------------------------- the "Mini PNGtubers" family
#
# Five chibi characters (Uzi, V, N, J, Cyn) share one layout: a head with EYES and MOUTHS groups whose children are
# named after the expression (NORMAL, ANGRY, SAD, O_O, ZZZ), a table, and arms that change between saved toggles.
# So one profile is derived from the names inside the model instead of being typed in for each character.

_EXPRESSIONS = {"normal": "NORMAL", "angry": "ANGRY", "sad": "SAD", "wide": "O_O", "zzz": "ZZZ"}


def pick_open_closed(names: list[str]) -> tuple[str | None, str | None]:
    """From the pictures of one expression (e.g. ['NORMAL_OPEN', 'NORMAL_CLOSED']): (open one, closed one).

    A name with "CLOSE" in it (the pack misspells it "CLOSEED" once) is the closed picture, the other is the open one."""
    closed = next((n for n in names if "CLOSE" in n.upper() or n.upper().endswith("_C")), None)
    others = [n for n in names if n != closed and not n.startswith("Duplicate")]
    opened = next((n for n in others if "OPEN" in n.upper() or n.upper().endswith("_O")), None) or (others[0] if others else None)
    if closed is None:  # a mouth drawn with a single picture: it is the closed one as well
        closed = next((n for n in names if n.startswith("Duplicate") and "CLOSE" in n.upper()), None)
    return opened, closed


def _child(model: Model, path: str, wanted: str, options: tuple[str, ...]) -> list[str]:
    """Names of the pictures under the expression folder whose name matches one of `options` (a folder of its own
    name, or the sprite itself when the expression is a single picture, like the sleeping eyes)."""
    for node in model.find(path).children:
        if node.name.upper().replace(" ", "_") in options or node.name.upper() in options:
            return [c.name for c in node.children] or [node.name]
    return []


def _group(model: Model, *names: str) -> str:
    """Path of the folder under the head with one of these names (J's mouths folder is called MOUTH, not MOUTHS)."""
    for node in model.find("BODY/BODY/HEAD").children:
        if node.name.upper() in names:
            return node.path
    raise RemixError(f"this does not look like a Mini PNGtuber: no {names[0]} folder under the head")


def mini_profile(model: Model, name: str, title: str, credit: str = "") -> Profile:
    eyes, mouths = {}, {}
    eyes_path, mouths_path = _group(model, "EYES"), _group(model, "MOUTHS", "MOUTH")
    for key, word in _EXPRESSIONS.items():
        folder_names = (word, f"EYES_{word}", f"EYES {word}", "EYES_SOLVER" if word == "ZZZ" else "", f"MOUTH_{word}")
        children = _child(model, eyes_path, word, tuple(n for n in folder_names if n))
        if children:
            base = next(n.path for n in model.find(eyes_path).children
                        if n.name.upper().replace(" ", "_") in (word, f"EYES_{word}") or n.name.upper() in (f"EYES {word}",))
            if len(children) == 1 and model.find(base).children == []:  # a single picture (sleeping eyes): it is both
                eyes[key] = {"open": [base], "closed": [base]}
            else:
                opened, closed = pick_open_closed(children)
                if opened:
                    eyes[key] = {"open": [f"{base}/{opened}"], "closed": [f"{base}/{closed or opened}"]}
        mouth_folder = next((n for n in model.find(mouths_path).children if n.name.upper() == ("O" if word == "O_O" else word)), None)
        if mouth_folder is not None and mouth_folder.children:
            opened, closed = pick_open_closed([c.name for c in mouth_folder.children])
            if opened:
                o, c = f"{mouth_folder.path}/{opened}", f"{mouth_folder.path}/{closed or opened}"
                mouths["o" if key == "wide" else key] = {slot: [(c if slot == "closed" else o, None)]
                                                         for slot in ("closed", "small", "mid", "wide", "round")}
    if "normal" not in eyes or "normal" not in mouths:
        raise RemixError("this does not look like a Mini PNGtuber: no normal eyes or mouth found")
    if "o" in mouths:  # talking: the plain mouth and the round "O" one take turns, the louder the more round
        plain, rounded = mouths["normal"]["mid"][0], mouths["o"]["wide"][0]
        mouths["normal"]["mid"] = [plain, rounded]
        mouths["normal"]["wide"] = [rounded, plain, rounded]
    rest = lambda table, key, fallback: key if key in table else fallback  # noqa: E731
    awake = {"outfit": "default", "eyes": "normal", "mouth": "normal"}
    head = "BODY/BODY/HEAD"
    parts = Parts(head=head, face=head + "/HEAD",
                  back=[n.path for n in model.find("BODY").children if n.name.upper() in ("HEAD BACK", "BACK HAIR")])
    arms_folder = next((n for n in model.roots if n.name.upper() == "ARMS"), None)
    for node in (arms_folder.children if arms_folder is not None else []):
        for key in ("afk", "game", "tablet"):
            if key.upper() in node.name.upper():
                parts.arms[key] = node.path
    for node in model.order:
        if not node.image_id:
            continue
        if node.name.upper() in ("TAIL", "DOGGO TAIL"):  # the animal tail of the "pet" toggle
            parts.tails["pet"] = node.path
        elif node.name.upper() == "DD TAIL":  # the drone's own tail cable (V, N and J have it)
            parts.tails["cable"] = node.path
        elif (node.path.startswith(head + "/") and not node.path.startswith((eyes_path + "/", mouths_path + "/"))
              and not node.states[0].get("visible") and node.states[-1].get("visible")
              and sum(bool(s.get("visible")) for s in node.states) == 1):
            parts.ears.append(node.path)  # shown only in the last toggle, with the tail: the animal ears
        elif node.path.startswith(head + "/") and model.shown_in(node.path) is None and not any(
                bool(s.get("visible")) for s in node.states):
            # drawn by the artist but switched off in every toggle (V's glasses): something the user may put on her
            parts.accessories[node.name.strip().lower().replace(" ", "_")] = node.path
    return Profile(
        name=name, title=title, crop=(-380.0, -420.0, 840.0, 600.0), scale=0.4, desk="TABLE", eyes_group=eyes_path,
        # the tails hang below the desk and swing by themselves: each is exported as a part, not into the figure
        hide=[n.path for n in model.order if n.name.upper() in ("DD TAIL", "TAIL", "DOGGO TAIL")], parts=parts,
        mouths_group=mouths_path, outfits={"default": 0, "sleep": 5}, eyes=eyes, mouths=mouths, mouth_frames=None,
        looks={
            "idle": {**awake, "blink": True},
            "asleep": {"outfit": "sleep", "eyes": rest(eyes, "zzz", "normal"), "mouth": rest(mouths, "zzz", "normal"),
                       "eyes_closed": True},
            "listening": {**awake, "eyes": rest(eyes, "wide", "normal"), "blink": False, "bounce": 1.0},
            "processing": {**awake, "blink": True, "scan": 1.0},
            "speaking": {**awake, "blink": True, "talk": True, "bounce": 1.0},
            "error": {"outfit": "default", "eyes": rest(eyes, "sad", "normal"), "mouth": rest(mouths, "sad", "normal"),
                      "blink": False},
        },
        credit=credit, pose_state=0,
    )


# ---------------------------------------------------------------- exporting


def _trim(image: QImage) -> tuple[QImage, int, int] | None:
    """Cut away fully transparent borders. Returns (image, x, y) or None if nothing is visible."""
    image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    h, w = image.height(), image.width()
    buffer = np.frombuffer(image.constBits(), dtype=np.uint8, count=image.bytesPerLine() * h)
    alpha = buffer.reshape(h, image.bytesPerLine())[:, 3 : w * 4 : 4]  # BGRA in memory: alpha is byte 3 of each pixel
    rows, cols = np.any(alpha > 2, axis=1), np.any(alpha > 2, axis=0)
    if not rows.any():
        return None
    top, bottom = int(np.argmax(rows)), int(h - np.argmax(rows[::-1]))
    left, right = int(np.argmax(cols)), int(w - np.argmax(cols[::-1]))
    return image.copy(left, top, right - left, bottom - top), left, top


class _Writer:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.count = 0

    def save(self, image: QImage, name: str) -> dict | None:
        trimmed = _trim(image)
        if trimmed is None:
            return None
        picture, x, y = trimmed
        if not picture.save(str(self.out / f"{name}.png"), "PNG"):
            raise RemixError(f"could not write {name}.png")
        self.count += 1
        return {"file": f"{name}.png", "x": x, "y": y, "w": picture.width(), "h": picture.height()}


def _content_rect(model: Model, profile: Profile, margin: float = 6.0) -> QRectF:
    """The crop that fits THIS character: the widest and tallest of her outfits, centred on her desk, ending at the
    desk's lower edge. A crop typed in for one model left the others off-centre in a window a third too wide and cut
    the top off the tallest heads (Uzi's bun, Cyn's ears)."""
    table = model.layer(profile.pose_state, profile.desk)
    image = model.image(table.image_id)
    desk = table.world.mapRect(QRectF(-image.width() / 2, -image.height() / 2, image.width(), image.height()))
    hidden = {path: False for path in profile.hide}
    hidden[profile.eyes_group] = hidden[profile.mouths_group] = False
    probe, scale = QRectF(-1500, -1500, 3000, 3000), 0.5
    left, top, right = desk.left(), desk.top(), desk.right()
    for state in profile.outfits.values():
        trimmed = _trim(model.paint(model.layers(state, hidden), probe, scale))
        if trimmed is None:
            continue
        picture, x, y = trimmed
        left = min(left, probe.left() + x / scale)
        right = max(right, probe.left() + (x + picture.width()) / scale)
        top = min(top, probe.top() + y / scale)
    centre = desk.center().x()
    half = max(centre - left, right - centre) + margin
    return QRectF(centre - half, top - margin, 2 * half, desk.bottom() + 4 - (top - margin))


def _fit_sides(model: Model, profile: Profile, rect: QRectF, margin: float = 12.0) -> QRectF:
    """Widen the crop (left, right, top; the bottom stays: it is the desk) until no visible picture of any outfit
    touches its edge. A fixed crop cut J's left pigtail and Cyn's bow off once the mirrored strands were placed right."""
    probe = QRectF(rect.left() - 1500, rect.top() - 1500, rect.width() + 3000, rect.height() + 1500)
    scale = 0.25
    hidden = {path: False for path in profile.hide}
    left, top, right = rect.left(), rect.top(), rect.right()
    for state in profile.outfits.values():
        trimmed = _trim(model.paint(model.layers(state, hidden), probe, scale))
        if trimmed is None:
            continue
        image, x, y = trimmed
        grain = 1 / scale  # the probe is coarse: only a real overhang counts, not a picture that just fills the crop
        x0, x1, y0 = probe.left() + x / scale, probe.left() + (x + image.width()) / scale, probe.top() + y / scale
        left = min(left, x0 - margin) if x0 < rect.left() - grain else left
        right = max(right, x1 + margin) if x1 > rect.right() + grain else right
        top = min(top, y0 - margin) if y0 < rect.top() - grain else top
    return QRectF(left, top, right - left, rect.bottom() - top)


def import_model(source: Path, profile: Profile, out_dir: Path) -> dict:
    """Write the avatar folder for `source` into `out_dir` (created if needed). Returns the manifest."""
    model = Model.load(source)
    rect = QRectF(profile.crop[0], profile.crop[1], profile.crop[2] - profile.crop[0], profile.crop[3] - profile.crop[1])
    rect = _content_rect(model, profile) if profile.desk else _fit_sides(model, profile, rect)
    tmp = out_dir.with_name(out_dir.name + ".importing")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    writer = _Writer(tmp)

    def render(layers: list[Layer]) -> QImage:
        return model.paint(layers, rect, profile.scale)

    eyes_first, eyes_last = model.subtree_orders(profile.eyes_group)
    mouth_first, mouth_last = model.subtree_orders(profile.mouths_group)
    hidden = {path: False for path in profile.hide}
    hidden[profile.eyes_group] = False
    hidden[profile.mouths_group] = False

    outfits: dict[str, dict] = {}
    for name, state in profile.outfits.items():
        layers = model.layers(state, hidden)
        is_desk = lambda l: bool(profile.desk) and l.path == profile.desk  # noqa: E731
        parts = {
            "bottom": [l for l in layers if l.order < eyes_first],
            "mid": [l for l in layers if eyes_last < l.order < mouth_first],
            "top": [l for l in layers if l.order > mouth_last and not is_desk(l)],
            "desk": [l for l in layers if is_desk(l)],  # its own picture: the character moves, the desk does not
        }
        if profile.parts is not None:  # the head, the torso and the arms apart: each moves by itself
            spec = profile.parts
            in_head = lambda l: l.path.startswith(spec.head + "/")  # noqa: E731
            in_back = lambda l: any(l.path == b or l.path.startswith(b + "/") for b in spec.back)  # noqa: E731
            in_arms = lambda l: any(l.path == a or l.path.startswith(a + "/") for a in spec.arms.values())  # noqa: E731
            parts = {
                "back": [l for l in layers if in_back(l)],
                "body": [l for l in layers if not (in_head(l) or in_back(l) or in_arms(l) or is_desk(l))],
                "bottom": [l for l in parts["bottom"] if in_head(l)],
                "mid": [l for l in parts["mid"] if in_head(l)],
                "top": [l for l in parts["top"] if in_head(l)],
                "arms": [l for l in layers if in_arms(l)],
                "desk": parts["desk"],
            }
        outfits[name] = {}
        for role, group in parts.items():
            saved = writer.save(render(group), f"{name}_{role}") if group else None
            outfits[name][role] = [saved] if saved else []

    def sprite_layers(paths: list[tuple[str, int | None]]) -> list[Layer]:
        return [
            model.layer(profile.pose_state, path, frame=frame, frames=profile.mouth_frames if frame is not None else None)
            for path, frame in paths
        ]

    eyes: dict[str, dict] = {}
    for set_name, slots in profile.eyes.items():
        eyes[set_name] = {}
        for slot, paths in slots.items():
            saved = writer.save(render(sprite_layers([(p, None) for p in paths])), f"eyes_{set_name}_{slot}")
            eyes[set_name][slot] = [saved] if saved else []

    mouths: dict[str, dict] = {}
    for set_name, slots in profile.mouths.items():
        mouths[set_name] = {}
        for slot, frames in slots.items():
            pieces = []
            for index, (path, frame) in enumerate(frames):
                saved = writer.save(render(sprite_layers([(path, frame)])), f"mouth_{set_name}_{slot}_{index}")
                if saved:
                    pieces.append(saved)
            mouths[set_name][slot] = pieces

    extras: dict = {}
    if profile.parts is not None:
        spec = profile.parts
        tall = QRectF(rect.left(), rect.top(), rect.width(), rect.height() + 600.0)  # the tails hang under the desk

        def part(paths: list[str], name: str, area: QRectF = rect) -> list[dict]:
            """The sprites at `paths` (with all below them), posed as in the toggle that shows them, as one picture."""
            found = []
            for path in paths:
                state = model.shown_in(path)
                for node in model.pictures_under(path):
                    found.append(model.layer(profile.pose_state if state is None else state, node.path))
            saved = writer.save(model.paint(sorted(found, key=lambda l: l.order), area, profile.scale), name) if found else None
            return [saved] if saved else []

        def canvas(point: tuple[float, float]) -> list[float]:
            return [round((point[0] - rect.left()) * profile.scale, 1), round((point[1] - rect.top()) * profile.scale, 1)]

        face = model.layer(profile.pose_state, spec.face)
        image = model.image(face.image_id)
        plate = face.world.mapRect(QRectF(-image.width() / 2, -image.height() / 2, image.width(), image.height()))
        extras["head_pivot"] = canvas((plate.center().x(), plate.bottom() - 0.08 * plate.height()))  # the neck
        extras["arms"] = {name: pieces for name, path in spec.arms.items() if (pieces := part([path], f"arms_{name}"))}
        extras["tails"] = {}
        for name, path in spec.tails.items():
            pieces = part([path], f"tail_{name}", tall)
            if pieces:
                state = model.shown_in(path)
                extras["tails"][name] = {"pieces": pieces, "pivot": canvas(model.pivot(profile.pose_state if state is None else state, path))}
        extras["ears"] = part(spec.ears, "ears")
        extras["accessories"] = {name: pieces for name, path in spec.accessories.items()
                                 if name.isidentifier() and (pieces := part([path], f"wear_{name}"))}

    manifest = {
        "format": 1,
        "name": profile.title,
        "credit": profile.credit,
        "width": max(1, round(rect.width() * profile.scale)),
        "height": max(1, round(rect.height() * profile.scale)),
        "outfits": outfits,
        "eyes": eyes,
        "mouths": mouths,
        "looks": profile.looks,
    }
    if extras:
        manifest["extras"] = extras
    (tmp / "avatar.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    if out_dir.exists():
        backup = out_dir.with_name(out_dir.name + ".previous")
        if backup.exists():
            shutil.rmtree(backup)
        out_dir.rename(backup)
    tmp.rename(out_dir)
    return manifest
