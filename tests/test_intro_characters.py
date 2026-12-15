"""The six drones and the startup intro. Offscreen (no window on screen), no audio, no model."""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, Qt  # noqa: E402
from PySide6.QtGui import QImage, QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk.characters import BY_ID, ROSTER, current  # noqa: E402
from dronedesk.ui.intro import D_END, F_LENGTH, Intro  # noqa: E402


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


# ------------------------------------------------------------------ stages 4 and 5, the short intro (phase 4 of 2.0)


def with_art(intro, who="uzi"):
    """A stand-in figure: the tests have no rigs, and without a picture nothing steps out."""
    art = QImage(200, 240, QImage.Format_ARGB32_Premultiplied)
    art.fill(Qt.red)
    intro.art[who] = art
    intro._offsets[who] = (20, 10)
    return art


def paint(intro):
    image = QImage(1280, 720, QImage.Format_ARGB32_Premultiplied)
    image.fill(0)
    intro.render(image, QPoint(0, 0))
    return image


def test_the_choice_is_announced_at_once_and_reported_at_the_end(qt):
    from dronedesk.ui.intro import FLY_AT

    intro, got = make(qt)
    with_art(intro)
    stepping = []
    intro.activating.connect(stepping.append)
    key(intro, Qt.Key_Return)
    assert stepping == ["uzi"] and got["chosen"] is None  # she is loaded and greets while she steps out
    for moment in (0.1, 0.5, FLY_AT - 0.1, FLY_AT + 0.3, F_LENGTH - 0.05):
        intro._confirm_at = intro._t - moment
        paint(intro)
        assert not got["closed"], moment
    QApplication.processEvents()
    assert got["chosen"] is None
    intro._timer.stop()


def test_she_lands_exactly_where_the_avatar_draws_her(qt):
    from PySide6.QtCore import QPointF, QRectF

    intro, _ = make(qt)
    art = with_art(intro)
    assert intro._landing_rect("uzi", art) is None  # no place known: she fades in the middle instead
    intro.move(0, 0)
    intro.set_target(QPointF(900, 400), 0.5)
    origin = intro.mapFromGlobal(QPoint(900, 400))
    assert intro._landing_rect("uzi", art) == QRectF(origin.x() + 10, origin.y() + 5, 100, 120)  # canvas corner + her offset, scaled
    intro._timer.stop()


def test_at_the_end_of_the_flight_only_she_is_left_and_the_veil_is_gone(qt):
    from PySide6.QtCore import QPointF

    intro, _ = make(qt)
    with_art(intro)
    intro.move(0, 0)
    intro.set_target(QPointF(900, 400), 0.5)
    key(intro, Qt.Key_Return)
    intro._confirm_at = intro._t - (F_LENGTH - 0.001)
    image = paint(intro)
    origin = intro.mapFromGlobal(QPoint(900, 400))
    inside = image.pixelColor(origin.x() + 60, origin.y() + 60)
    assert inside.red() > 200 and inside.alpha() > 200  # the figure, in the avatar's place
    assert 0 < image.pixelColor(5, 5).alpha() < 8  # the desktop is clear again, a click still does not fall through
    intro._timer.stop()


def test_a_key_during_the_flight_cuts_it_short_with_her_chosen(qt):
    intro, got = make(qt)
    with_art(intro)
    key(intro, Qt.Key_Right)
    assert intro.index == 1
    key(intro, Qt.Key_Return)
    key(intro, Qt.Key_Right)  # no longer a change of mind
    assert got["chosen"] == "v" and intro.index == 1


def test_the_short_intro_has_no_selection_and_ends_by_itself(qt):
    from dronedesk.ui.intro import SHORT_LENGTH, SHORT_SPEED

    intro = Intro(ROSTER, {c.id: None for c in ROSTER}, "n", short=True)
    intro.resize(1280, 720)
    with_art(intro, "n")
    seen = {"stepping": [], "chosen": [], "closed": 0}
    intro.activating.connect(seen["stepping"].append)
    intro.chosen.connect(seen["chosen"].append)
    intro.closed_without_choice.connect(lambda: seen.__setitem__("closed", seen["closed"] + 1))
    assert intro._t < 0.2  # it starts from the beginning even though it is "short"
    intro._start = time.perf_counter() - D_END / SHORT_SPEED - 0.01
    paint(intro)
    assert intro._confirm_at is not None and intro.index == 2  # the current drone, no choice offered
    intro._start = time.perf_counter() - D_END / SHORT_SPEED - SHORT_LENGTH - 0.05
    paint(intro)
    QApplication.processEvents()
    assert seen == {"stepping": [], "chosen": ["n"], "closed": 0}  # no greeting aloud on every start


def test_any_key_or_click_ends_the_short_intro(qt):
    intro = Intro(ROSTER, {c.id: None for c in ROSTER}, "uzi", short=True)
    got = {"closed": False, "chosen": None}
    intro.closed_without_choice.connect(lambda: got.__setitem__("closed", True))
    intro.chosen.connect(lambda cid: got.__setitem__("chosen", cid))
    key(intro, Qt.Key_A)
    assert got == {"closed": True, "chosen": None}


def test_the_short_intro_runs_the_opening_faster_on_one_continuous_clock(qt):
    from dronedesk.ui.intro import SHORT_SPEED

    intro = Intro(ROSTER, {c.id: None for c in ROSTER}, "uzi", short=True)
    intro._timer.stop()
    intro._start = time.perf_counter() - 1.0
    assert abs(intro._t - SHORT_SPEED) < 0.05
    intro._start = time.perf_counter() - (D_END / SHORT_SPEED + 0.5)
    assert abs(intro._t - (D_END + 0.5)) < 0.05


def test_reduced_motion_goes_to_the_selection_and_drops_the_extras(qt):
    intro = Intro(ROSTER, {c.id: None for c in ROSTER}, "uzi", reduced=True)
    intro.resize(1280, 720)
    assert intro._t >= D_END
    image = paint(intro)
    assert image.pixelColor(640, 300).alpha() > 100  # the cards are there at once, not arriving
    intro._timer.stop()


def test_the_title_is_drawn_at_the_screens_pixel_density(qt):
    intro, _ = make(qt, skip=False)
    white = intro._title()["white"]
    assert white.devicePixelRatio() == intro.devicePixelRatioF()
    assert len(intro._letters) == 9 and all(a < b for a, b in intro._letters)
    intro._timer.stop()


def test_the_greeting_is_spoken_only_when_she_is_free_and_not_quiet():
    from dronedesk.assistant import Assistant
    from dronedesk.commands.engine import Engine
    from dronedesk.config import Settings
    from dronedesk.tools.base import Registry

    from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver

    settings = Settings()
    speaker = FakeSpeaker()
    assistant = Assistant(settings, Engine(Resolver()), Registry(), speaker, FakeListener(), FakeUi(), ai=FakeAI(), clock=Clock(), threaded=False)
    assistant.start()
    assert assistant.greet("Привет!") and speaker.said == ["Привет!"]
    settings.voice.quiet = True
    assert not assistant.greet("Привет!") and speaker.said == ["Привет!"]
    settings.voice.quiet = False
    assert not assistant.greet("")
