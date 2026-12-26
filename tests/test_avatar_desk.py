"""A character with a desk: she moves behind it, nothing is cut off by the window, the mouth has more than one shape.

Offscreen. The synthetic figure is drawn here (no third-party art); the second half runs the characters that are
installed on this machine and is skipped where they are not.
"""

import json
import os
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import dronedesk.ui.avatar as module  # noqa: E402
from dronedesk.assistant import State  # noqa: E402
from dronedesk.avatar.rig import Rig  # noqa: E402
from dronedesk.characters import ROSTER  # noqa: E402
from tests.conftest import REAL_DATA  # noqa: E402  (read only: the drones imported on this machine)
from dronedesk.ui.avatar import Avatar  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def desk_avatar(qt, tmp_path):
    """A 100 x 100 canvas: a 40 x 60 body (y 10..70) behind an 80 x 20 desk (y 50..70), eyes and a mouth on the body."""
    folder = tmp_path / "mini_test"
    folder.mkdir()
    for name, size, color in (("body", (40, 60), "#8844cc"), ("desk", (80, 20), "#334455"), ("eye", (10, 5), "#ffffff"),
                              ("wide", (10, 8), "#ff0000"), ("mouth", (8, 3), "#888888"), ("round", (8, 6), "#222222")):
        image = QImage(*size, QImage.Format_ARGB32)
        image.fill(QColor(color))
        image.save(str(folder / f"{name}.png"))

    def piece(file, x, y, w, h):
        return {"file": file, "x": x, "y": y, "w": w, "h": h}

    manifest = {
        "format": 1, "name": "Desk", "width": 100, "height": 100,
        "outfits": {"default": {"bottom": [piece("body.png", 30, 10, 40, 60)], "desk": [piece("desk.png", 10, 50, 80, 20)]}},
        "eyes": {"normal": {"open": [piece("eye.png", 45, 25, 10, 5)], "closed": [piece("eye.png", 45, 25, 10, 5)]},
                 "wide": {"open": [piece("wide.png", 45, 25, 10, 8)], "closed": [piece("wide.png", 45, 25, 10, 8)]}},
        "mouths": {"normal": {"closed": [piece("mouth.png", 46, 40, 8, 3)], "small": [piece("mouth.png", 46, 40, 8, 3)],
                              "mid": [piece("mouth.png", 46, 40, 8, 3), piece("round.png", 46, 40, 8, 6)],
                              "wide": [piece("round.png", 46, 40, 8, 6)]}},
        "looks": {"idle": {"eyes": "normal"}, "listening": {"eyes": "wide", "blink": False, "bounce": 1.0},
                  "speaking": {"eyes": "normal", "talk": True, "bounce": 1.0}},
    }
    (folder / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    a = Avatar(size=150)
    assert a.load_avatar(folder) == "Desk"
    a.set_animation("off")  # drawn only when the test asks
    return a


def grab(a):
    image = QImage(a.size(), QImage.Format_ARGB32)
    image.fill(0)
    a.render(image)
    return image


def alpha_of(image):
    h, w = image.height(), image.width()
    return np.frombuffer(image.constBits(), np.uint8).reshape(h, image.bytesPerLine())[:, 3::4][:, :w].copy()


def desk_edge(alpha):
    """The row of the desk's lower edge: the last wide solid row that has wide solid rows right above it (the level
    line under the desk is a row or two thin, wherever it is: a window with room for a tail has it higher up)."""
    h, w = alpha.shape
    solid = (alpha > 200).sum(axis=1)[: h - 4] > w * 0.4
    thick = solid.copy()
    for back in (1, 2, 3):
        thick[back:] &= solid[:-back]
    thick[:3] = False
    return int(np.nonzero(thick)[0][-1])


def test_the_window_leaves_room_for_the_motion_and_centres_her(desk_avatar):
    a = desk_avatar
    assert a.rig.desk is not None
    alpha = alpha_of(grab(a))
    cols, rows = np.nonzero((alpha > 8).any(axis=0))[0], np.nonzero((alpha > 8).any(axis=1))[0]
    assert abs(cols[0] - (alpha.shape[1] - 1 - cols[-1])) <= 1  # centred (to the pixel)
    assert rows[0] >= 10  # headroom above her: the hop and the bounce must not be cut off


def test_she_moves_behind_the_desk_and_the_desk_does_not(desk_avatar):
    a = desk_avatar
    a.set_animation("full")
    a.set_state(State.LISTENING)
    a._state_entered = time.perf_counter() - 5
    a.voice_level = a.mic_level = a._level_smooth = 0.0
    quiet = alpha_of(grab(a))
    a.voice_level = a.mic_level = a._level_smooth = 1.0
    loud = alpha_of(grab(a))
    assert desk_edge(quiet) == desk_edge(loud)  # the desk did not move
    head = lambda alpha: int(np.nonzero(alpha[:, alpha.shape[1] // 2] > 200)[0][0])  # noqa: E731
    assert head(loud) < head(quiet)  # she did rise


def test_she_never_rises_so_far_that_a_gap_shows_above_the_desk(desk_avatar):
    a = desk_avatar
    assert 0 < a._max_rise <= 20  # the torso hidden behind the desk is 20 picture pixels tall
    a.set_animation("full")
    a.set_state(State.LISTENING)
    a._state_entered = time.perf_counter() - 5
    a.voice_level = a.mic_level = a._level_smooth = 1.0
    alpha = alpha_of(grab(a))
    h, w = alpha.shape
    desk_top = round(a._origin.y() + 50 * a._factor)
    above_the_desk = alpha[desk_top - 3 : desk_top - 1, w // 2 - 3 : w // 2 + 4]  # her torso, just over the desk's edge
    assert (above_the_desk > 200).all()  # (when she rose too far, the torso ended above the desk and this was clear)


def test_the_talking_mouth_takes_two_shapes_the_louder_the_rounder(desk_avatar):
    rig = desk_avatar.rig

    def files(level, beat):
        return [p.piece.file for p in rig.compose("speaking", level=level, beat=beat) if p.role == "mouth"]

    assert {files(0.4, 0)[0], files(0.4, 1)[0]} == {"mouth.png", "round.png"}  # they take turns
    assert files(0.9, 0) == files(0.9, 1) == ["round.png"]  # loud: round
    assert files(0.0, 0) == ["mouth.png"]  # quiet: the plain closed mouth


def test_asleep_she_breathes_without_leaving_the_window(desk_avatar):
    a = desk_avatar
    a.set_animation("full")
    a.set_state(State.SLEEPING)
    assert 0 < abs(a._body_offset(1.0, True, False, True)[1]) < 4
    assert (alpha_of(grab(a)) > 8).any()


# --------------------------------------------------------- the real characters, every state, a few seconds of time


def installed_drones():
    found = []
    for c in ROSTER:
        rig = Rig.load(REAL_DATA / "avatar" / c.avatar) if c.avatar else None
        if rig is not None and rig.desk is not None:  # imported with the current importer
            found.append((c, REAL_DATA / "avatar" / c.avatar))
    return found


@pytest.mark.parametrize("mode", ["enhanced", "full", "reduced"])
def test_no_drone_is_cut_off_by_the_window_in_any_state(qt, monkeypatch, mode):
    """Every installed drone, every state, 6 s of animation at 20 frames a second on a fake clock: nothing touches the
    edge of the window, and the desk's lower edge is in the same row in every frame."""
    drones = installed_drones()
    if not drones:
        pytest.skip("the characters are not imported on this machine")
    clock = [5000.0]
    monkeypatch.setattr(module, "_now", lambda: clock[0])
    for character, folder in drones:
        a = Avatar(size=150, animation=mode)
        a.load_avatar(folder)
        a.set_motion(character.motion)
        for state in (State.WAITING, State.LISTENING, State.THINKING, State.EXECUTING, State.SPEAKING, State.ERROR,
                      State.SLEEPING):
            clock[0] += 100
            a.set_state(state)
            edges = set()
            for i in range(120):
                clock[0] += 0.05
                level = 0.5 + 0.5 * np.sin(i / 3) if state in (State.LISTENING, State.SPEAKING) else 0.0
                a.voice_level = a.mic_level = a._level_smooth = float(level)
                alpha = alpha_of(grab(a))
                where = f"{character.id} {state.name} {mode} frame {i}"
                assert not (alpha[0] > 8).any() and not (alpha[:, 0] > 8).any() and not (alpha[:, -1] > 8).any(), where
                edges.add(desk_edge(alpha))
                desk_top = round(a._origin.y() + a.rig.desk.y * a._factor)
                middle = alpha[desk_top - 3 : desk_top - 1, alpha.shape[1] // 2 - 3 : alpha.shape[1] // 2 + 4]
                assert (middle > 200).all(), "a gap between her and the desk: " + where
            assert len(edges) == 1, f"the desk moved: {character.id} {state.name} {mode} {sorted(edges)}"


def test_no_short_move_cuts_a_drone_off_even_over_music(qt, monkeypatch):
    """Every installed drone, every move of the state machine (ui/animation.py), played over the sway of the music (the
    widest she ever moves): nothing touches the edge of the window and no gap opens above the desk."""
    from dronedesk.ui.animation import CLIPS

    drones = installed_drones()
    if not drones:
        pytest.skip("the characters are not imported on this machine")
    clock = [9000.0]
    monkeypatch.setattr(module, "_now", lambda: clock[0])
    for character, folder in drones:
        a = Avatar(size=150, animation="enhanced")
        a.load_avatar(folder)
        a.set_motion(character.motion)
        a.set_state(State.WAITING)
        a.music_intensity = 1.0
        a.set_music(True, 1.0)
        for kind, clip in CLIPS.items():
            clock[0] += 100
            a.anim.stop_clip()
            a.react(kind)
            assert a._react[0] == kind
            for i in range(int(clip.length / 0.05) + 2):
                clock[0] += 0.05
                a._music_pulse = float(i % 2)
                alpha = alpha_of(grab(a))
                where = f"{character.id} {kind} frame {i}"
                if kind not in ("swap", "glitch"):  # those two fade the whole picture: the body check below does not apply
                    desk_top = round(a._origin.y() + a.rig.desk.y * a._factor)
                    middle = alpha[desk_top - 3 : desk_top - 1, alpha.shape[1] // 2 - 3 : alpha.shape[1] // 2 + 4]
                    assert (middle > 200).all(), "a gap between her and the desk: " + where
                assert not (alpha[0] > 8).any() and not (alpha[:, 0] > 8).any() and not (alpha[:, -1] > 8).any(), where


def test_every_installed_drone_has_more_than_one_mouth_shape_for_talking(qt):
    drones = installed_drones()
    if not drones:
        pytest.skip("the characters are not imported on this machine")
    for character, folder in drones:
        rig = Rig.load(folder)
        shapes = {p.piece.file for level in (0.1, 0.3, 0.9) for beat in (0, 1, 2) for p in
                  rig.compose("speaking", level=level, beat=beat) if p.role == "mouth"}
        assert len(shapes) >= 3, character.id  # the closed one, the plain open one, the round one


def test_a_stretch_never_reaches_the_top_edge_and_what_sinks_stays_behind_the_desk(desk_avatar):
    a = desk_avatar
    a.set_animation("full")
    a.set_state(State.WAITING)
    wide, tall = a._fit_scale(1.08, 0.0, 0.0, -20.0)  # stretched while already 20 pixels up: almost no room left
    assert 1.0 <= tall <= 1.0 + (24 - 3 - 20) / a.rig.height + 1e-9 and wide <= 1.0
    wide, tall = a._fit_scale(0.9, 12.0, 0.0, 0.0)  # squashed while shifted far aside: she may not widen past the edge
    assert tall == 0.9 and 1.0 <= wide <= 1.0 + 2 * (16 - 3 - 12) / a.rig.width + 1e-9
    still = alpha_of(grab(a))
    edge = desk_edge(still)
    a._react = ("peek", time.perf_counter() - 1.0, 2.4)  # the middle of it: she is down
    a.anim.play("peek")
    sunk = alpha_of(grab(a))
    assert desk_edge(sunk) == edge
    assert not (sunk[edge + 1 : edge + 3] > 200).any()  # nothing of her came out under the desk
