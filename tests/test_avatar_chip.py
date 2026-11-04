"""The chip in the corner of the character: the nearest timer's countdown and, on a low battery, a small battery.

Offscreen, on the synthetic desk figure of test_avatar_desk: the corner above her head is empty, so whatever is drawn
there is the chip.
"""

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_avatar_desk import alpha_of, desk_avatar, grab, qt  # noqa: E402,F401  (fixtures)


@pytest.fixture
def wide(desk_avatar):
    """The synthetic figure's window is tiny (its canvas is 100 pixels); a real character's is 230 or more wide."""
    desk_avatar.setFixedSize(240, 64)
    return desk_avatar


def corner(a, width=120, height=16):
    return alpha_of(grab(a))[:height, :width]


def drawn_width(region):
    columns = np.nonzero((region > 40).any(axis=0))[0]
    return 0 if len(columns) == 0 else int(columns[-1] - columns[0] + 1)


def test_nothing_in_the_corner_without_a_timer_or_a_low_battery(desk_avatar):
    assert corner(desk_avatar).max() == 0


def test_the_countdown_shows_and_goes(desk_avatar):
    desk_avatar.set_timer("4:12")
    shown = corner(desk_avatar)
    assert (shown > 40).sum() > 150  # a pill with text, not a dot
    desk_avatar.set_timer("")
    assert corner(desk_avatar).max() == 0


def test_a_longer_countdown_makes_a_wider_chip(wide):
    wide.set_timer("4:12")
    short = drawn_width(corner(wide))
    wide.set_timer("1:02:10")
    assert drawn_width(corner(wide)) > short


def test_the_battery_shows_on_its_own_and_next_to_a_timer(wide):
    wide.set_power_saver(True)
    battery_only = drawn_width(corner(wide))
    assert battery_only > 10
    wide.set_timer("4:12")
    assert drawn_width(corner(wide)) > battery_only
    wide.set_power_saver(False)
    wide.set_timer("")
    assert corner(wide).max() == 0


def test_a_window_too_narrow_for_the_chip_is_not_drawn_past_its_edge(desk_avatar):
    desk_avatar.set_timer("1:02:10")
    assert corner(desk_avatar, width=desk_avatar.width()).shape[1] == desk_avatar.width()  # and nothing crashes


def test_the_battery_is_amber(desk_avatar):
    desk_avatar.set_power_saver(True)
    image = grab(desk_avatar)
    found = False
    for y in range(0, 16):
        for x in range(0, 40):
            c = image.pixelColor(x, y)
            if c.alpha() > 200 and c.red() > 220 and 180 < c.green() < 230 and c.blue() < 150:
                found = True
    assert found


def test_the_chip_stays_out_of_the_way_of_the_figure(desk_avatar):
    """Her own pixels are the same with and without the chip below the chip's rows."""
    plain = alpha_of(grab(desk_avatar))
    desk_avatar.set_timer("12:34")
    desk_avatar.set_power_saver(True)
    chipped = alpha_of(grab(desk_avatar))
    assert (plain[18:] == chipped[18:]).all()


def test_setting_the_same_text_again_does_not_repaint(desk_avatar):
    repaints = []
    desk_avatar.update = lambda *a: repaints.append(1)  # type: ignore[method-assign]
    desk_avatar.set_timer("4:12")
    desk_avatar.set_timer("4:12")
    desk_avatar.set_timer("4:11")
    assert len(repaints) == 2
