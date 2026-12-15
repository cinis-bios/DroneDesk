"""PNGTuber import: the Godot file reader, layer geometry, the importer, and the layered character's rules.

Everything here is built from tiny synthetic data; no real model is needed or touched.
"""

import json
import math
import os
import struct

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

from dronedesk.avatar.godotvar import MAX_DEPTH, Vec, VariantError, load_store_var  # noqa: E402
from dronedesk.avatar.importer import Profile, import_model  # noqa: E402
from dronedesk.avatar.remix import Model, RemixError  # noqa: E402
from dronedesk.avatar.rig import Rig  # noqa: E402
from dronedesk.ui.uistate import UiState  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def qt_app():
    return QGuiApplication.instance() or QGuiApplication([])


# ------------------------------------------------------- a tiny Godot encoder


def _pad(b: bytes) -> bytes:
    return b + b"\0" * (-len(b) % 4)


def enc(v) -> bytes:
    if v is None:
        return struct.pack("<I", 0)
    if isinstance(v, bool):
        return struct.pack("<II", 1, int(v))
    if isinstance(v, int):
        return struct.pack("<Ii", 2, v)
    if isinstance(v, float):
        return struct.pack("<If", 3, v)
    if isinstance(v, str):
        raw = v.encode()
        return struct.pack("<II", 4, len(raw)) + _pad(raw)
    if isinstance(v, Vec):
        return struct.pack("<I", 5) + b"".join(struct.pack("<f", x) for x in v)
    if isinstance(v, dict):
        return struct.pack("<II", 27, len(v)) + b"".join(enc(k) + enc(x) for k, x in v.items())
    if isinstance(v, list):
        return struct.pack("<II", 28, len(v)) + b"".join(enc(x) for x in v)
    if isinstance(v, bytes):
        return struct.pack("<II", 29, len(v)) + _pad(v)
    raise TypeError(v)


def file_bytes(value) -> bytes:
    body = enc(value)
    return struct.pack("<I", len(body)) + body


# ------------------------------------------------------------ the file reader


def test_reads_what_godot_writes():
    value = {"version": "1.4.1", "n": 7, "x": 0.5, "ok": True, "none": None, "pos": Vec((1.5, -2.0)),
             "list": [1, "two", [3]], "blob": b"\x89PNG\r\n\x1a\n123"}
    assert load_store_var(file_bytes(value)) == value


def test_refuses_damaged_files():
    good = file_bytes({"a": [1, 2, 3], "b": "text"})
    with pytest.raises(VariantError):
        load_store_var(good[:-3])  # truncated
    with pytest.raises(VariantError):
        load_store_var(good + b"\0\0\0\0")  # trailing bytes
    with pytest.raises(VariantError):
        load_store_var(b"")
    with pytest.raises(VariantError):
        load_store_var(struct.pack("<II", 4, 0xFFFFFF) + b"abc")  # a length that is not true


def test_a_container_cannot_claim_more_items_than_bytes_remain():
    body = struct.pack("<II", 28, 0x7FFFFFF0)  # an array "of 2 billion items" in 8 bytes
    with pytest.raises(VariantError):
        load_store_var(struct.pack("<I", len(body)) + body)


def test_nesting_depth_is_capped():
    nested = "x"
    for _ in range(MAX_DEPTH + 10):
        nested = [nested]
    with pytest.raises(VariantError):
        load_store_var(file_bytes(nested))


def test_unknown_types_are_rejected_not_guessed():
    body = struct.pack("<I", 99)
    with pytest.raises(VariantError):
        load_store_var(struct.pack("<I", len(body)) + body)


# ------------------------------------------------------------ synthetic model


def png(width: int, height: int, color: str = "#ff0000", fill=None) -> bytes:
    image = QImage(width, height, QImage.Format_ARGB32)
    image.fill(QColor(color) if fill is None else fill)
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def state(**over) -> dict:
    base = {"visible": True, "position": Vec((0.0, 0.0)), "offset": Vec((0.0, 0.0)), "rotation": 0.0,
            "scale": Vec((1.0, 1.0)), "hframes": 1, "vframes": 1, "frame": 0}
    base.update(over)
    return base


def sprite(sid, parent, name, image=0, **over) -> dict:
    return {"sprite_id": float(sid), "parent_id": float(parent), "sprite_name": name, "sprite_type": "Sprite2D",
            "image_id": image, "states": [state(**over)] * 10}


def remix(sprites, images) -> dict:
    return {"version": "1.4.1", "sprites_array": sprites, "settings_dict": {},
            "image_manager_data": [{"id": i, "image_name": f"img{i}", "runtime_texture": data} for i, data in images.items()]}


def build(sprites, images) -> Model:
    return Model(load_store_var(file_bytes(remix(sprites, images))))


def test_pivot_and_offset_leave_the_picture_where_it_was_drawn():
    # position moves the pivot, offset moves the picture back: net zero, like a layer re-pivoted in the editor
    model = build([sprite(1, 0, "group", position=Vec((100.0, 50.0)), offset=Vec((-100.0, -50.0))),
                   sprite(2, 1, "child", image=5)], {5: png(4, 4)})
    (layer,) = model.layers(0)
    assert layer.world.map(0.0, 0.0) == pytest.approx((0.0, 0.0))


def test_rotation_turns_about_the_pivot():
    model = build([sprite(1, 0, "arm", image=5, rotation=math.pi / 2, offset=Vec((10.0, 0.0)))], {5: png(4, 4)})
    (layer,) = model.layers(0)
    x, y = layer.world.map(0.0, 0.0)  # the picture's centre swings from (10, 0) to (0, 10)
    assert (round(x, 3), round(y, 3)) == (0.0, 10.0)


def test_a_flipped_copy_mirrors_its_picture_but_keeps_its_own_side():
    """The mini pack draws a left pigtail as a flipped copy of the right one with a negative offset. Flipping the
    whole frame put it back on the right (J had one pigtail); only the picture is mirrored."""
    half = QImage(10, 4, QImage.Format_ARGB32)
    half.fill(QColor("#00000000"))
    for y in range(4):
        for x in range(5):
            half.setPixelColor(x, y, QColor("#ff0000"))  # left half red, right half clear
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    half.save(buffer, "PNG")
    right = sprite(1, 0, "BH1", image=5, offset=Vec((20.0, 0.0)))
    left = {**sprite(2, 0, "DuplicateBH1", image=5, offset=Vec((-20.0, 0.0))), "flipped_h": True}
    model = build([right, left], {5: bytes(buffer.data())})
    layers = model.layers(0)
    assert [round(l.world.map(0.0, 0.0)[0]) for l in layers] == [20, -20]  # each on its own side
    assert [l.flip_h for l in layers] == [False, True]
    image = model.paint(layers, QRectF(-30, -2, 60, 4))
    red = lambda x: image.pixelColor(x, 2).red() > 200  # noqa: E731
    assert red(30 + 16) and not red(30 + 23)  # the original: red on its left half
    assert red(30 - 16) and not red(30 - 23)  # the mirrored copy: red on its right half, i.e. towards the face


def test_a_hidden_folder_hides_what_is_inside_it_and_overrides_work():
    sprites = [sprite(1, 0, "folder", visible=False), sprite(2, 1, "inner", image=5), sprite(3, 0, "top", image=5)]
    model = build(sprites, {5: png(2, 2)})
    assert [l.path for l in model.layers(0)] == ["top"]
    assert [l.path for l in model.layers(0, {"folder": True})] == ["folder/inner", "top"]
    assert [l.path for l in model.layers(0, {"top": False})] == []


def test_later_siblings_paint_on_top():
    model = build([sprite(1, 0, "back", image=5), sprite(2, 0, "front", image=5)], {5: png(2, 2)})
    assert [l.path for l in model.layers(0)] == ["back", "front"]


def test_not_a_model_is_refused():
    with pytest.raises(RemixError):
        Model({"something": "else"})


# ------------------------------------------------------------------ importer


def synthetic_profile() -> Profile:
    looks = {"idle": {"outfit": "default", "eyes": "normal", "mouth": "normal", "blink": True},
             "speaking": {"outfit": "default", "eyes": "normal", "mouth": "normal", "talk": True}}
    return Profile(
        name="test", title="Test", crop=(-10.0, -10.0, 10.0, 10.0), scale=1.0, hide=[],
        eyes_group="EYES", mouths_group="MOUTHS", outfits={"default": 0},
        eyes={"normal": {"open": ["EYES/OPEN"], "closed": ["EYES/CLOSED"]}},
        mouths={"normal": {"closed": [("MOUTHS/M", 0)], "mid": [("MOUTHS/M", 1)], "wide": [("MOUTHS/M", 2)]}},
        mouth_frames=3, looks=looks,
    )


def synthetic_model_file(tmp_path):
    sprites = [
        sprite(1, 0, "BODY", image=1),
        sprite(2, 0, "EYES"),
        sprite(3, 2, "OPEN", image=2, position=Vec((0.0, -4.0))),
        sprite(4, 2, "CLOSED", image=3, position=Vec((0.0, -4.0))),
        sprite(5, 0, "MOUTHS"),
        sprite(6, 5, "M", image=4, position=Vec((0.0, 4.0))),
        sprite(7, 0, "HAIR", image=5),
    ]
    images = {1: png(8, 8, "#4040ff"), 2: png(6, 2, "#ffffff"), 3: png(6, 1, "#000000"),
              4: png(12, 2, "#ff0000"), 5: png(4, 3, "#800080")}
    path = tmp_path / "model.pngRemix"
    path.write_bytes(file_bytes(remix(sprites, images)))
    return path


def test_import_writes_a_character_that_loads_back(tmp_path):
    out = tmp_path / "out"
    manifest = import_model(synthetic_model_file(tmp_path), synthetic_profile(), out)
    rig = Rig.load(out)
    assert rig is not None and rig.width == manifest["width"] == 20 and rig.height == 20
    names = {p.file for p in (q for o in rig.outfits.values() for ps in o.values() for q in ps)}
    assert {"default_bottom.png", "default_top.png"} <= names
    roles = [placed.role for placed in rig.compose("idle")]
    assert roles == ["bottom", "eyes", "mouth", "top"] or roles == ["bottom", "eyes", "mid", "mouth", "top"]
    # the open and closed eyes are different pictures at the same place
    open_eyes, closed_eyes = rig.eyes["normal"]["open"][0], rig.eyes["normal"]["closed"][0]
    assert open_eyes.file != closed_eyes.file and open_eyes.x == closed_eyes.x == 7


def test_mouth_frames_are_cut_from_the_sheet(tmp_path):
    out = tmp_path / "out"
    import_model(synthetic_model_file(tmp_path), synthetic_profile(), out)
    rig = Rig.load(out)
    sizes = {slot: (rig.mouths["normal"][slot][0].w, rig.mouths["normal"][slot][0].h) for slot in ("closed", "mid", "wide")}
    assert set(sizes.values()) == {(4, 2)}  # a 12 x 2 strip of three frames: each frame is 4 x 2
    assert (out / rig.mouths["normal"]["wide"][0].file).is_file()


def test_reimport_keeps_the_previous_one(tmp_path):
    out = tmp_path / "avatar" / "test"
    path = synthetic_model_file(tmp_path)
    import_model(path, synthetic_profile(), out)
    import_model(path, synthetic_profile(), out)
    assert (tmp_path / "avatar" / "test.previous" / "avatar.json").is_file()
    assert not (tmp_path / "avatar" / "test.importing").exists()


# ------------------------------------------------------------- the rig's rules


@pytest.fixture
def rig(tmp_path):
    out = tmp_path / "out"
    import_model(synthetic_model_file(tmp_path), synthetic_profile(), out)
    manifest = json.loads((out / "avatar.json").read_text(encoding="utf-8"))
    manifest["looks"].update({
        "asleep": {"outfit": "default", "eyes": "normal", "mouth": "normal", "eyes_closed": True},
        "processing_long": {"outfit": "default", "eyes": "normal", "mouth": "normal", "after": 1.5},
        "error": {"outfit": "default", "eyes": "normal", "mouth": "normal", "blink": False},
    })
    (out / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    return Rig.load(out)


def test_each_ui_state_picks_its_look(rig):
    assert rig.look_name(UiState.IDLE, False, 0) == "idle"
    assert rig.look_name(UiState.IDLE, True, 0) == "asleep"
    assert rig.look_name(UiState.SPEAKING, False, 0) == "speaking"
    assert rig.look_name(UiState.ERROR, False, 0) == "error"
    assert rig.look_name(UiState.LISTENING, False, 0) == "idle"  # no "listening" look in this character: falls back


def test_long_processing_escalates_but_short_processing_does_not(rig):
    assert rig.look_name(UiState.PROCESSING, False, 0.3) == "idle"  # no plain "processing" look: idle
    assert rig.look_name(UiState.PROCESSING, False, 2.0) == "processing_long"


def test_blink_swaps_the_eyes_and_a_look_can_forbid_it(rig):
    open_file = next(p.piece.file for p in rig.compose("idle") if p.role == "eyes")
    blink_file = next(p.piece.file for p in rig.compose("idle", blink=True) if p.role == "eyes")
    assert open_file != blink_file
    assert next(p.piece.file for p in rig.compose("error", blink=True) if p.role == "eyes") == open_file
    assert next(p.piece.file for p in rig.compose("asleep") if p.role == "eyes") == blink_file


def test_mouth_follows_loudness_only_when_talking(rig):
    quiet = next(p.piece for p in rig.compose("speaking", level=0.0) if p.role == "mouth")
    loud = next(p.piece for p in rig.compose("speaking", level=0.9) if p.role == "mouth")
    assert quiet.file != loud.file
    still = next(p.piece for p in rig.compose("idle", level=0.9) if p.role == "mouth")
    assert still.file == quiet.file  # not speaking: the mouth stays shut however loud the room is


@pytest.mark.parametrize("level,slot", [(0.0, "closed"), (0.1, "small"), (0.3, "mid"), (0.8, "wide")])
def test_mouth_slots(level, slot):
    assert Rig.mouth_slot(level) == slot


def test_unsafe_or_broken_manifests_are_refused(tmp_path):
    out = tmp_path / "bad"
    import_model(synthetic_model_file(tmp_path), synthetic_profile(), out)
    manifest = json.loads((out / "avatar.json").read_text(encoding="utf-8"))

    manifest["outfits"]["default"]["top"][0]["file"] = "..\\..\\secret.png"
    (out / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert Rig.load(out) is None  # a file name may not climb out of the folder

    manifest["outfits"]["default"]["top"][0]["file"] = "default_top.png"
    manifest["format"] = 99
    (out / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert Rig.load(out) is None  # unknown format

    (out / "avatar.json").write_text("{not json", encoding="utf-8")
    assert Rig.load(out) is None
    assert Rig.load(tmp_path / "nothing-here") is None


def test_the_picture_ends_at_the_desk_and_the_tail_cable_is_not_drawn(tmp_path):
    """V, N and J carry a thin tail cable that hangs far below the desk; it is hidden and the canvas ends at the desk."""
    sprites = [
        sprite(8, 0, "TAIL", image=7, position=Vec((0.0, 10.0))),  # 2 x 8, hanging from y 6 to 14
        sprite(1, 0, "BODY", image=1),
        sprite(2, 0, "EYES"),
        sprite(3, 2, "OPEN", image=2, position=Vec((0.0, -4.0))),
        sprite(4, 2, "CLOSED", image=3, position=Vec((0.0, -4.0))),
        sprite(5, 0, "MOUTHS"),
        sprite(6, 5, "M", image=4, position=Vec((0.0, 4.0))),
        sprite(9, 0, "TABLE", image=6, position=Vec((0.0, 6.0))),  # 16 x 2: y 5 .. 7
    ]
    images = {1: png(8, 8, "#4040ff"), 2: png(6, 2, "#ffffff"), 3: png(6, 1, "#000000"), 4: png(12, 2, "#ff0000"),
              6: png(16, 2, "#334455"), 7: png(2, 8, "#000000")}
    path = tmp_path / "desk.pngRemix"
    path.write_bytes(file_bytes(remix(sprites, images)))
    profile = synthetic_profile()
    profile.crop = (-10.0, -10.0, 10.0, 30.0)  # a typed-in crop (here far taller than the desk) is not used for a character with a desk
    profile.desk, profile.hide = "TABLE", ["TAIL"]
    manifest = import_model(path, profile, tmp_path / "out")
    # the canvas is cut to what is drawn: from the top of the body (-4) less a margin of 6, to the desk's lower edge (7) plus 4
    assert manifest["height"] == 11 - (-4 - 6) == 21 and manifest["width"] == 16 + 2 * 6  # the desk (16) is the widest, centred
    outfit = manifest["outfits"]["default"]
    assert [p["file"] for p in outfit["desk"]] == ["default_desk.png"] and outfit["desk"][0]["w"] == 16  # its own picture
    assert all(p["y"] + p["h"] <= manifest["height"] for parts in outfit.values() for p in parts)  # no cable below the desk
    rig = Rig.load(tmp_path / "out")
    assert rig.desk is not None and [placed.role for placed in rig.compose("idle")][-1] == "desk"  # drawn last


# ------------------------------------------------------------------ 14.11.2026: the parts of a model


def model_with_parts(tmp_path):
    """A torso behind a desk, a head of its own (face plate, eyes, mouth, hair), back hair, a controller in the arms that
    only one toggle shows, animal ears and a tail that only the last toggle shows, and a tail cable."""
    def only(sprite_dict, *states):
        sprite_dict["states"] = [state(**{**sprite_dict["states"][0], "visible": i in states}) for i in range(10)]
        return sprite_dict

    sprites = [
        sprite(20, 0, "DD TAIL", image=7, position=Vec((0.0, 8.0))),  # 2 x 8: y 4 .. 12, under the desk
        only(sprite(21, 0, "TAIL", image=7, position=Vec((2.0, 9.0))), 9),
        sprite(1, 0, "BODY"),
        sprite(30, 1, "BACK HAIR", image=5, position=Vec((0.0, -4.0))),
        sprite(31, 1, "BODY", image=1, position=Vec((0.0, 2.0))),  # the torso: 8 x 8, y -2 .. 6
        sprite(32, 31, "HEAD"),
        only(sprite(33, 32, "EAR", image=8, position=Vec((0.0, -9.0))), 9),
        sprite(2, 32, "EYES"),
        sprite(3, 2, "OPEN", image=2, position=Vec((0.0, -8.0))),
        sprite(4, 2, "CLOSED", image=3, position=Vec((0.0, -8.0))),
        sprite(34, 32, "HEAD", image=9, position=Vec((0.0, -8.0))),  # the face plate: 6 x 6, y -11 .. -5 (in the torso's frame)
        sprite(5, 32, "MOUTHS"),
        sprite(6, 5, "M", image=4, position=Vec((0.0, -6.0))),
        only(sprite(36, 32, "GLASSES", image=2, position=Vec((0.0, -8.0)))),  # drawn, but no toggle shows it
        sprite(35, 32, "FH1", image=5, position=Vec((0.0, -10.0))),
        only(sprite(40, 0, "ARMS"), 5, 6),
        only(sprite(41, 40, "ARMS_GAME", image=10, position=Vec((0.0, 4.0))), 6),
        only(sprite(42, 40, "ARMS_AFK", image=10, position=Vec((0.0, 4.0))), 5),
        sprite(9, 0, "TABLE", image=6, position=Vec((0.0, 6.0))),  # 16 x 2: y 5 .. 7
    ]
    images = {1: png(8, 8, "#4040ff"), 2: png(4, 2, "#ffffff"), 3: png(4, 1, "#000000"), 4: png(12, 2, "#ff0000"),
              5: png(4, 3, "#800080"), 6: png(16, 2, "#334455"), 7: png(2, 8, "#111111"), 8: png(6, 3, "#ffcc88"),
              9: png(6, 6, "#eeeeee"), 10: png(6, 3, "#ff8800")}
    path = tmp_path / "parts.pngRemix"
    path.write_bytes(file_bytes(remix(sprites, images)))
    return path


def test_a_model_with_parts_is_imported_part_by_part(tmp_path):
    from dronedesk.avatar.importer import Parts

    profile = synthetic_profile()
    profile.eyes_group, profile.mouths_group = "BODY/BODY/HEAD/EYES", "BODY/BODY/HEAD/MOUTHS"
    profile.eyes = {"normal": {"open": [profile.eyes_group + "/OPEN"], "closed": [profile.eyes_group + "/CLOSED"]}}
    profile.mouths = {"normal": {slot: [(profile.mouths_group + "/M", i)] for i, slot in enumerate(("closed", "mid", "wide"))}}
    profile.outfits = {"default": 0, "sleep": 5}
    profile.desk, profile.hide = "TABLE", ["DD TAIL", "TAIL"]
    profile.parts = Parts(head="BODY/BODY/HEAD", back=["BODY/BACK HAIR"], face="BODY/BODY/HEAD/HEAD",
                          arms={"game": "ARMS/ARMS_GAME", "afk": "ARMS/ARMS_AFK"},
                          tails={"pet": "TAIL", "cable": "DD TAIL"}, ears=["BODY/BODY/HEAD/EAR"],
                          accessories={"glasses": "BODY/BODY/HEAD/GLASSES"})
    manifest = import_model(model_with_parts(tmp_path), profile, tmp_path / "out")
    default, sleep = manifest["outfits"]["default"], manifest["outfits"]["sleep"]
    assert all(len(default[role]) == 1 for role in ("back", "body", "mid", "top", "desk")) and default["arms"] == []
    assert len(sleep["arms"]) == 1  # the toggle that shows the "AFK" arms carries them in its outfit
    assert default["body"][0]["w"] == 8 and default["mid"][0]["w"] == 6  # the torso alone; the face plate alone (painted after the eyes)
    extras = manifest["extras"]
    assert set(extras["arms"]) == {"game", "afk"} and extras["arms"]["game"][0]["w"] == 6  # posed where its own toggle shows it
    assert set(extras["tails"]) == {"pet", "cable"} and extras["ears"][0]["h"] == 3
    cable = extras["tails"]["cable"]["pieces"][0]
    assert cable["y"] + cable["h"] > manifest["height"]  # it hangs under the picture, and is all there
    neck_x, neck_y = extras["head_pivot"]
    plate = default["mid"][0]
    assert plate["x"] < neck_x < plate["x"] + plate["w"] and plate["y"] + plate["h"] / 2 < neck_y <= plate["y"] + plate["h"]

    rig = Rig.load(tmp_path / "out")
    ends = [t["pieces"][0]["y"] + t["pieces"][0]["h"] for t in extras["tails"].values()]
    assert rig.head_pivot == (neck_x, neck_y) and rig.below == max(ends) - manifest["height"]  # room for the longest tail
    plain = [p.role for p in rig.compose("idle")]
    assert plain == ["back", "body", "eyes", "mid", "mouth", "top", "desk"]
    full = [p.role for p in rig.compose("idle", arms="game", tail="pet", ears=True)]
    assert full[0] == "tail" and full[-2:] == ["arms", "desk"] and full.index("ears") == full.index("eyes") - 1
    assert [p.role for p in rig.compose("idle", arms="nothing", tail="nothing")] == plain  # an unknown part is not an error
    assert all((tmp_path / "out" / f).is_file() for f in rig.files()) and "tail_pet.png" in rig.files()
    # what no toggle shows is something to put on: not in the plain figure, over the mouth and under the front hair when worn
    assert list(extras["accessories"]) == ["glasses"] and "wear" not in plain and "wear_glasses.png" in rig.files()
    worn = [p.role for p in rig.compose("idle", wear=("glasses", "a hat she does not have"))]
    assert worn.count("wear") == 1 and worn.index("mouth") < worn.index("wear") < worn.index("top")


def test_the_real_mini_models_have_their_parts_when_the_art_is_here(tmp_path):
    from pathlib import Path

    from dronedesk.avatar.importer import mini_profile
    from dronedesk.avatar.remix import Model

    art = Path(__file__).resolve().parents[2] / "dronedesk-promo" / "source-art"
    if not (art / "MINIV.pngRemix").is_file():
        pytest.skip("the artist's models are not on this machine")
    for file_name, tails, accessories in (("MINIV", {"pet", "cable"}, ["glasses"]), ("MINIUZI", {"pet"}, [])):
        source = art / f"{file_name}.pngRemix"
        profile = mini_profile(Model.load(source), "x", "X")
        manifest = import_model(source, profile, tmp_path / file_name)
        extras = manifest["extras"]
        assert set(extras["arms"]) == {"afk", "game", "tablet"} and set(extras["tails"]) == tails and extras["ears"]
        assert list(extras["accessories"]) == accessories  # V's glasses, which no toggle of her model shows
        assert all(len(manifest["outfits"]["default"][role]) == 1 for role in ("back", "body", "bottom", "mid", "top", "desk"))
