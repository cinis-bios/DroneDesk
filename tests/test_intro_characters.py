"""The six drones and the startup intro. Offscreen (no window on screen), no audio, no model."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from nori.characters import BY_ID, ROSTER, current  # noqa: E402
from nori.ui.intro import D_END, F_LENGTH, Intro  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- the roster


def test_the_roster_is_the_six_canon_drones_in_order():
    assert [c.id for c in ROSTER] == ["uzi", "v", "n", "j", "cyn", "nori"]


def test_nori_is_listed_but_cannot_be_picked_until_her_avatar_exists():
    nori = BY_ID["nori"]
    assert nori.avatar is None and nori.avatar_status == "missing" and not nori.selectable


@pytest.mark.parametrize("character", [c for c in ROSTER if c.selectable], ids=lambda c: c.id)
def test_every_selectable_drone_has_art_lines_and_a_voice_note(character):
    assert character.avatar and character.credit.startswith("Art: MegBanned")
    for moment in ("greeting", "listening", "failure", "sleep"):
        assert character.lines[moment], moment
    assert character.voice


def test_the_characters_actually_differ():
    greetings = {c.line("greeting") for c in ROSTER}
    assert len({c.style for c in ROSTER}) == len(ROSTER) and len(greetings) >= 5


def test_a_personality_never_overrides_the_rules():
    for character in ROSTER:
        assert "не отменяет правила" in character.persona()


def test_cyn_is_the_original_drone_not_cynessa():
    assert "Cynessa" in BY_ID["cyn"].notes and "не «Cynessa»" in BY_ID["cyn"].notes


@pytest.mark.parametrize("saved,folder,expected", [("v", "", "v"), ("", "mini_j", "j"), ("", "uzi", "nori"), ("nonsense", "", "nori")])  # before a drone is chosen she answers to "Нори"
def test_the_chosen_drone_is_restored_from_old_and_new_settings(saved, folder, expected):
    assert current(saved, folder).id == expected


# ------------------------------------------------------------------ the intro


def make(qt, current_id="uzi", skip=True):
    intro = Intro(ROSTER, {c.id: None for c in ROSTER}, current_id, skip_title=skip)
    intro.resize(1280, 720)
    got = {"chosen": None, "closed": False}
    intro.chosen.connect(lambda cid: got.__setitem__("chosen", cid))
    intro.closed_without_choice.connect(lambda: got.__setitem__("closed", True))
    return intro, got


def key(intro, k):
    intro.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))


@pytest.mark.parametrize("seconds", [0.2, 1.0, 1.5, 2.2, 2.8, 3.1, 4.0])
def test_every_phase_paints_without_error(qt, seconds):
    intro, got = make(qt, skip=False)
    intro._start = time.perf_counter() - seconds
    image = QImage(1280, 720, QImage.Format_ARGB32_Premultiplied)
    intro.render(image, QPoint(0, 0))
    assert not got["closed"]  # a paint error would close it
    intro._timer.stop()


def test_the_overlay_is_transparent_and_never_fully_clear(qt):
    intro, _ = make(qt)
    assert intro.testAttribute(Qt.WA_TranslucentBackground)
    image = QImage(1280, 720, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    intro.render(image, QPoint(0, 0))
    corner = image.pixelColor(5, 5)
    assert 0 < corner.alpha() < 200  # the desktop shows through, and a click there does not reach it
    intro._timer.stop()


def test_arrows_move_and_enter_confirms_after_the_exit_animation(qt):
    intro, got = make(qt)
    key(intro, Qt.Key_Right)
    key(intro, Qt.Key_Right)
    assert intro.index == 2
    key(intro, Qt.Key_Return)
    assert got["chosen"] is None  # not before the transition
    intro._confirm_at = intro._t - F_LENGTH - 0.1
    intro._paint()
    QApplication.processEvents()
    assert got["chosen"] == "n"


def test_nori_cannot_be_confirmed(qt):
    intro, got = make(qt, current_id="nori")
    key(intro, Qt.Key_Return)
    assert intro._confirm_at is None and got["chosen"] is None
    intro._timer.stop()


def test_escape_closes_without_changing_anything(qt):
    intro, got = make(qt)
    key(intro, Qt.Key_Escape)
    assert got["closed"] and got["chosen"] is None and not intro._timer.isActive()


def test_space_skips_the_title(qt):
    intro, _ = make(qt, skip=False)
    assert intro._t < D_END
    key(intro, Qt.Key_Space)
    assert intro._t >= D_END
    intro._timer.stop()


def test_finishing_twice_reports_once(qt):
    intro, got = make(qt)
    calls = []
    intro.chosen.connect(lambda cid: calls.append(cid))
    intro._finish("uzi")
    intro._finish("v")
    assert calls == ["uzi"]
