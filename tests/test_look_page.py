"""The Look page: a desktop in small with the avatar in it. It proposes; Apply commits; Cancel leaves everything as it was."""

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from dronedesk.config import Settings
from dronedesk.ui.dialogs import SettingsDialog
from dronedesk.ui.look_page import DesktopPreview, Place
from dronedesk.ui.placement import CORNERS, area_for, clamped, corner

from test_app_wiring import dronedesk, pump  # noqa: F401  (fixture)

ONE = [((0, 0, 1919, 1079), (0, 0, 1919, 1039))]
TWO = ONE + [((-1280, 100, -1, 1123), (-1280, 148, -1, 1123))]  # a second monitor on the left, its taskbar on top
SIZE = (170, 220)


def place(screens=ONE, pos=(1000, 500)):
    picture = QPixmap(*SIZE)
    picture.fill(Qt.red)
    return Place(picture, SIZE, pos, screens)


def dialog(settings=None, screens=ONE, pos=(1000, 500)):
    QApplication.instance() or QApplication([])
    return SettingsDialog(settings or Settings(), [], "ok", lambda _m: "ready", place=place(screens, pos))


def open_look(d):
    d.sections.setCurrentRow(d._look_index)


def test_places_are_whole_inside_the_usable_area():
    area = (0, 0, 1919, 1039)
    assert clamped((-50, 2000), SIZE, area) == (0, 820)
    for name in CORNERS:
        x, y = corner(name, SIZE, area)
        assert 0 <= x and x + SIZE[0] <= 1920 and 0 <= y and y + SIZE[1] <= 1040
    assert corner("bottom_right", SIZE, area) == (1919 - 170 - 12, 1039 - 220 + 1)  # as on the first start (app._place_avatar)
    usable = [u for _f, u in TWO]
    assert area_for((-600, 500), SIZE, usable) == 1 and area_for((600, 500), SIZE, usable) == 0
    assert area_for((9999, 9999), SIZE, usable) == 0  # off every screen: the nearest


@pytest.mark.parametrize("name", CORNERS)
def test_a_corner_is_proposed_at_once_and_written_only_by_apply(name, tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    d = dialog(settings)
    applied = []
    d.look_applied.connect(lambda: applied.append((settings.ui.x, settings.ui.y)))
    assert not d.apply_look.isEnabled()
    d.preview.corners[name].click()
    want = corner(name, SIZE, ONE[0][1])
    assert d.preview.pos_now == want and [n for n, b in d.preview.corners.items() if b.isChecked()] == [name]
    assert settings.ui.x is None and d.apply_look.isEnabled()
    d.apply_look.click()
    assert applied == [want] and (Settings.load().ui.x, Settings.load().ui.y) == want
    assert not d.apply_look.isEnabled() and d.result() != QDialog.Accepted  # applied, and the window is still open


def test_a_corner_clicked_twice_stays_chosen():
    d = dialog()
    for _ in range(2):
        d.preview.corners["top_left"].click()
        assert d.preview.corners["top_left"].isChecked()


def test_cancel_discards_the_place_and_the_options():
    settings = Settings()
    d = dialog(settings)
    before = (settings.ui.x, settings.ui.y, settings.ui.animation, settings.ui.always_on_top, settings.ui.intro_on_start)
    d.preview.to_corner("top_left")
    d._pick(d.animation, "off")
    d.on_top.setChecked(False)
    d.reject()
    assert (settings.ui.x, settings.ui.y, settings.ui.animation, settings.ui.always_on_top, settings.ui.intro_on_start) == before


def test_save_also_keeps_the_look_but_an_untouched_place_is_not_rewritten(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.ui.x, settings.ui.y = 1000, 500
    d = dialog(settings)
    d._pick(d.animation, "reduced")
    d.apply()
    assert settings.ui.animation == "reduced" and (settings.ui.x, settings.ui.y) == (1000, 500)


def test_the_intro_depends_on_the_animation():
    d = dialog()
    for mode, possible in (("enhanced", True), ("full", True), ("reduced", False), ("off", False)):
        d._pick(d.animation, mode)
        assert d.intro_on_start.isEnabled() is possible, mode
        assert d.intro_on_start.isChecked()  # her choice is kept for when the animation is back
    assert "заставки нет" in d.intro_note.text()


def test_restoring_the_page_proposes_the_standard_corner_and_writes_nothing():
    settings = Settings()
    settings.ui.animation = "off"
    d = dialog(settings, TWO, (-900, 400))
    open_look(d)
    d.restore_page()
    assert d.preview.pos_now == corner("bottom_right", SIZE, ONE[0][1]) and d.animation.currentData() == "full"
    assert settings.ui.animation == "off" and settings.ui.x is None


def test_apply_is_offered_on_this_page_only():
    d = dialog()
    open_look(d)
    assert not d.apply_look.isHidden()
    d.sections.setCurrentRow(0)
    assert d.apply_look.isHidden()


def preview(screens=ONE, pos=(1000, 500)):
    QApplication.instance() or QApplication([])
    p = DesktopPreview(place(screens, pos))
    p.resize(500, 400)
    p.show()
    pump(0.02)
    return p


def test_she_is_drawn_larger_than_the_desktop_and_her_corners_are_the_same_corners():
    p = preview()
    k, _zero, desk = p._scale()
    assert desk.width() == pytest.approx(1920 * k) and p._her_rect(p.pos_now).width() == pytest.approx(170 * k * p.ZOOM)
    free = p._rect(p.usable[0])
    left, top, right, bottom = ONE[0][1]
    for name in ("top_left", "top_right", "bottom_left", "bottom_right"):
        her = p._her_rect((left if "left" in name else right + 1 - SIZE[0], top if "top" in name else bottom + 1 - SIZE[1]))
        assert (her.left() if "left" in name else her.right()) == pytest.approx(free.left() if "left" in name else free.right(), abs=0.6)
        assert (her.top() if "top" in name else her.bottom()) == pytest.approx(free.top() if "top" in name else free.bottom(), abs=0.6)
    image = p.grab().toImage()
    centre = (p._her_rect(p.pos_now).center() * image.devicePixelRatio()).toPoint()
    assert image.pixelColor(centre).red() > 200  # the picture given is the picture shown


def drag(p, dx, dy):
    """By so many pixels of the desktop."""
    k, *_ = p._scale()
    start = p._her_rect(p.pos_now).center().toPoint()
    end = (QPointF(start) + QPointF(dx * k, dy * k)).toPoint()
    QTest.mousePress(p, Qt.LeftButton, pos=start)
    QTest.mouseMove(p, end)
    QTest.mouseRelease(p, Qt.LeftButton, pos=end)


def test_dragging_moves_her_and_the_edges_stop_her():
    p = preview()
    before = p._her_rect(p.pos_now).center()
    drag(p, -400, -200)
    k = p._scale()[0]
    moved = p._her_rect(p.pos_now).center() - before  # she follows the mouse in the preview, whatever her size there
    assert abs(moved.x() + 400 * k) < 2 and abs(moved.y() + 200 * k) < 2
    drag(p, 5000, 5000)
    assert p.pos_now == (1919 - 85, 1079 - 110)  # over the taskbar and the edge, as long as half of her is on the monitor
    still = p.pos_now
    QTest.mouseMove(p, QPoint(40, 60))  # the button is up: nothing follows the mouse
    assert p.pos_now == still


def test_the_desk_can_be_put_on_the_taskbar_and_below_it_and_is_drawn_there():
    QApplication.instance() or QApplication([])
    p = DesktopPreview(Place(QPixmap(*SIZE), SIZE, (1000, 1040 - 180), ONE, below=40))  # the desk's edge is the taskbar's
    p.resize(500, 400)
    p.show()
    pump(0.02)
    her, free = p._her_rect(p.pos_now), p._rect(ONE[0][1])
    assert her.top() + her.height() * 180 / 220 == pytest.approx(free.bottom(), abs=0.6)
    drag(p, 0, 12)
    assert p.pos_now[1] > 1040 - 180 + 12  # lower than any corner would put her
    for at in ((300.0, 200.0), (1800.0, 900.0), (-60.0, 950.0)):  # what is drawn there is what is meant
        back = p._from_preview(p._her_on(0, at).topLeft())
        assert back == pytest.approx(at, abs=0.5)


def test_the_corner_buttons_are_out_of_the_way_while_she_is_carried():
    p = preview()
    at = p._her_rect(p.pos_now).center().toPoint()
    QTest.mousePress(p, Qt.LeftButton, pos=at)
    assert all(b.isHidden() for b in p.corners.values())
    QTest.mouseRelease(p, Qt.LeftButton, pos=at)
    assert not any(b.isHidden() for b in p.corners.values())


def test_she_can_go_to_another_monitor_and_its_corners_are_meant_then():
    p = preview(TWO)
    drag(p, -1700, 0)
    assert p.screen_index == 1 and p.pos_now[0] + 170 <= 0
    p.corners["top_right"].click()
    assert p.pos_now == corner("top_right", SIZE, TWO[1][1]) and p.pos_now[1] >= 148


def test_the_arrow_keys_move_her():
    p = preview()
    QTest.keyClick(p, Qt.Key_Left)
    QTest.keyClick(p, Qt.Key_Down, Qt.ShiftModifier)
    assert p.pos_now == (960, 504)
    for _ in range(60):
        QTest.keyClick(p, Qt.Key_Right)
    assert p.pos_now[0] == 1919 - 85


def test_the_real_window_apply_moves_the_avatar_and_ticks_the_menu(dronedesk):  # noqa: F811
    seen = {}

    def at_work(d):
        open_look(d)
        assert not d.preview.place.picture.isNull()  # her own picture, as the avatar window draws it
        assert d.preview.place.size == (dronedesk.avatar.width(), dronedesk.avatar.height())
        d.preview.to_corner("top_left")
        d._pick(d.animation, "reduced")
        d.on_top.setChecked(False)
        assert dronedesk.avatar.pos() != QPoint(*d.preview.pos_now)  # only proposed so far
        d.apply_look.click()
        seen["applied"] = dronedesk.avatar.pos() == QPoint(*d.preview.pos_now)
        d.preview.to_corner("bottom_left")
        d._pick(d.animation, "off")
        d.reject()  # Cancel after Apply: what was applied stays, what came later goes

    dronedesk.popup._actions["settings"]()  # the entry in the tray
    at_work(dronedesk.window)
    area = QApplication.primaryScreen().availableGeometry()
    top_left = corner("top_left", (dronedesk.avatar.width(), dronedesk.avatar.height()), (area.left(), area.top(), area.right(), area.bottom()))
    assert seen["applied"] and (dronedesk.avatar.x(), dronedesk.avatar.y()) == top_left == (dronedesk.settings.ui.x, dronedesk.settings.ui.y)
    assert dronedesk.settings.ui.animation == dronedesk.avatar.animation == "reduced" and dronedesk.avatar.isVisible()
    assert not dronedesk.avatar.windowFlags() & Qt.WindowStaysOnTopHint
    assert dronedesk.animation_actions["reduced"].isChecked() and not dronedesk.on_top_action.isChecked()
