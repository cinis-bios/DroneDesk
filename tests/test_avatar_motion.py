"""Per-character motion on the desktop avatar. Offscreen, a synthetic two-layer rig (no third-party art)."""

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk.assistant import State  # noqa: E402
from dronedesk.characters import BY_ID, Motion  # noqa: E402
from dronedesk.ui.avatar import Avatar  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def png(path, color):
    image = QImage(20, 20, QImage.Format_ARGB32)
    image.fill(QColor(color))
    image.save(str(path))


@pytest.fixture
def avatar(qt, tmp_path):
    folder = tmp_path / "rig"
    folder.mkdir()
    for name, color in (("body", "#334"), ("eye", "#fff"), ("eye_c", "#000"), ("wide", "#f00"), ("mouth", "#888")):
        png(folder / f"{name}.png", color)
    piece = lambda f, x=0, y=0: {"file": f, "x": x, "y": y, "w": 20, "h": 20}  # noqa: E731
    manifest = {
        "format": 1, "name": "Test", "width": 100, "height": 130,
        "outfits": {"default": {"bottom": [piece("body.png")]}},
        "eyes": {"normal": {"open": [piece("eye.png", 40, 40)], "closed": [piece("eye_c.png", 40, 40)]},
                 "wide": {"open": [piece("wide.png", 40, 40)]}},
        "mouths": {"normal": {"closed": [piece("mouth.png", 40, 80)]}},
        "looks": {"idle": {"eyes": "normal"}, "processing": {"eyes": "normal", "scan": 1.0},
                  "listening": {"eyes": "normal", "blink": False}, "error": {"eyes": "normal", "blink": False}},
    }
    (folder / "avatar.json").write_text(json.dumps(manifest), encoding="utf-8")
    a = Avatar(size=170)
    assert a.load_avatar(folder) == "Test"
    a.set_state(State.WAITING)
    return a


def eyes_drawn(a):
    look = a.rig.look_name(a.ui_state, False, 0)
    return [p.piece.file for p in a.rig.compose(look, eyes="wide" if a.state is State.EXECUTING else None)
            if p.role == "eyes"]


def test_every_character_has_her_own_rhythm():
    profiles = {c.id: c.motion for c in BY_ID.values() if c.selectable}
    assert len({m.blink for m in profiles.values()}) == len(profiles)
    assert profiles["cyn"].blink[0] > profiles["n"].blink[1]  # Cyn's long unblinking stare, N's lively blinking


def test_a_new_character_resets_the_timing(avatar):
    avatar.set_motion(BY_ID["cyn"].motion)
    assert avatar.motion is BY_ID["cyn"].motion and avatar._quirk_until == 0.0
    assert avatar._next_blink - time.perf_counter() >= BY_ID["cyn"].motion.blink[0] - 0.1


def test_a_running_command_shows_wide_eyes_and_a_hop(avatar):
    avatar.set_state(State.EXECUTING)
    assert eyes_drawn(avatar) == ["wide.png"]
    avatar._state_entered = time.perf_counter() - 0.2  # the middle of the hop
    _dx, dy, _t = avatar._body_offset(0.0, True, False, False)
    assert dy < -5


def test_listening_leans_in_and_stays(avatar):
    avatar.set_state(State.LISTENING)
    avatar._state_entered = time.perf_counter() - 2
    assert avatar._body_offset(0.0, True, False, False)[1] < 0


def test_an_error_shakes_briefly_then_stops(avatar):
    avatar.set_state(State.ERROR)
    avatar._state_entered = time.perf_counter() - 0.05
    assert avatar._body_offset(0.0, True, False, False)[0] != 0
    avatar._state_entered = time.perf_counter() - 1.0
    assert avatar._body_offset(0.0, True, False, False)[0] == 0


def test_the_sway_and_quirks_are_enhanced_only(avatar):
    avatar.set_motion(Motion(quirks=(("wide", 1.0),), quirk_every=(0.0, 0.0), glance=0.0))
    avatar.set_animation("full")
    assert avatar._idle_eyes(time.perf_counter() + 1, enhanced=False)[0] is None
    assert avatar._body_offset(1.0, True, False, False)[2] == 0
    avatar.set_animation("enhanced")
    assert avatar._idle_eyes(time.perf_counter() + 1, enhanced=True)[0] == "wide"
    assert avatar._body_offset(1.0, True, False, False)[2] != 0


def test_asleep_or_off_nothing_moves(avatar):
    dx, dy, tilt = avatar._body_offset(1.0, True, False, True)  # asleep: nothing but a slow breath
    assert (dx, tilt) == (0.0, 0.0) and 0 < abs(dy) < 4
    assert avatar._body_offset(1.0, False, False, False) == (0.0, 0.0, 0.0)
    avatar.set_animation("off")
    assert not avatar._timer.isActive()


def test_one_timer_and_a_low_idle_rate(avatar):
    avatar.anim.stop_clip()  # no short move is playing (one is drawn at 30 a second for its moment): plain idling
    avatar.set_animation("full")
    assert len(avatar.findChildren(QTimer)) == 1
    assert avatar._timer.interval() >= 100  # 10 fps idle
    avatar.set_animation("enhanced")
    assert avatar._timer.interval() >= 66
    avatar.set_state(State.SLEEPING)
    assert avatar._timer.interval() >= 250


@pytest.mark.parametrize("mode", ["enhanced", "full", "reduced", "off"])
@pytest.mark.parametrize("state", [State.WAITING, State.LISTENING, State.THINKING, State.EXECUTING, State.SPEAKING,
                                   State.ERROR, State.SLEEPING])
def test_every_state_and_mode_renders(avatar, mode, state):
    avatar.set_animation(mode)
    avatar.set_state(state)
    image = QImage(avatar.size(), QImage.Format_ARGB32)
    image.fill(0)
    avatar.render(image)
    assert not image.isNull()


# ----------------------------------------------------------- no glow behind a character


def alpha_at(a, x, y):
    image = QImage(a.size(), QImage.Format_ARGB32)
    image.fill(0)
    a.render(image)
    return image.pixelColor(x, y).alpha(), image


@pytest.mark.parametrize("state", [State.WAITING, State.LISTENING, State.THINKING, State.SPEAKING, State.ERROR, State.SLEEPING])
def test_nothing_is_drawn_around_the_character(avatar, state):
    """The old radial glow was wider than the window and showed as a pale rectangle: the corners stay clear."""
    avatar.set_state(state)
    avatar.voice_level = avatar.mic_level = avatar._level_smooth = 0.9
    image = QImage(avatar.size(), QImage.Format_ARGB32)
    image.fill(0)
    avatar.render(image)
    w, h = image.width(), image.height()
    # (the test figure's own body picture sits at the top left corner: that one is art, not glow)
    corners = ((w - 1, 0), (0, h // 2), (w - 1, h // 2), (0, h - 1), (w - 1, h - 1))
    assert [image.pixelColor(x, y).alpha() for x, y in corners] == [0] * 5


def test_a_finished_command_draws_a_short_line_under_the_desk(avatar):
    avatar.flash(True)
    _a, image = alpha_at(avatar, 0, 0)
    y = round(127 / 130 * image.height())
    assert max(image.pixelColor(x, y).alpha() for x in range(image.width())) > 0
    avatar._pulse_until = time.perf_counter() - 1  # faded away
    _a, image = alpha_at(avatar, 0, 0)
    assert max(image.pixelColor(x, y).alpha() for x in range(image.width())) == 0


def test_the_character_is_drawn_at_her_own_scale(avatar):
    """The test figure's body is a 20 px picture at the corner of a 100 px canvas shown 170 px wide: 34 px, not more."""
    avatar.set_state(State.WAITING)
    _a, image = alpha_at(avatar, 0, 0)
    assert image.pixelColor(20, 20).alpha() > 0 and image.pixelColor(45, 45).alpha() == 0
