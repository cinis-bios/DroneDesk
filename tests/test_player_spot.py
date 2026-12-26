"""The Player page: a desktop in small with the player beside the avatar (ui/player_spot.py), and the player's settings
beside it. It proposes; Apply or Save commits; Cancel leaves everything as it was."""

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dronedesk.config import MediaConfig, Settings
from dronedesk.ui.dialogs import SettingsDialog
from dronedesk.ui.look_page import Place
from dronedesk.ui.placement import beside_her, clamped, corner, next_to
from dronedesk.ui.player_spot import PlayerPreview, Spot

from test_app_wiring import pump

ONE = [((0, 0, 1503, 1002), (0, 48, 1503, 1002))]  # the user's screen: 1504 x 1003, its taskbar on top
USABLE = ONE[0][1]
HER = (170, 220)
SMALL = (460, 176)  # the small player at 100 %
STANDS = corner("bottom_right", HER, USABLE)  # where she stands on the first start


@pytest.fixture(autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def place(pos=STANDS, below=0):
    picture = QPixmap(*HER)
    picture.fill(Qt.red)
    return Place(picture, HER, pos, ONE, below=below)


def spot(size=SMALL, scale=1.0):
    picture = QPixmap(*size)
    picture.fill(Qt.blue)
    return Spot(picture, size, scale)


def preview(follow=True, pos=None, at=STANDS, below=0):
    p = PlayerPreview(place(at, below), spot(), follow=follow, pos=pos)
    p.resize(600, 420)
    p.show()
    pump(0.02)
    return p


def dialog(settings=None, at=STANDS):
    d = SettingsDialog(settings or Settings(), [], "ok", lambda _m: "ready", place=place(at), spot=spot())
    d.sections.setCurrentRow(d._player_index)
    return d


def drag(p, dx, dy):
    """The player, by so many pixels of the desktop."""
    k, _zero = p._view()
    start = p.player_rect().center().toPoint()
    end = (QPointF(start) + QPointF(dx * k, dy * k)).toPoint()
    QTest.mousePress(p, Qt.LeftButton, pos=start)
    QTest.mouseMove(p, end)
    QTest.mouseRelease(p, Qt.LeftButton, pos=end)


# ---------------------------------------------------------------- the picture


def test_following_her_it_stands_beside_her_desk_as_the_player_itself_does():
    p = preview(below=30)
    left, top = STANDS
    her = (left, top, left + HER[0] - 1, top + HER[1] - 1)
    assert p.follow and p.pos_now == beside_her(her, 30, SMALL, USABLE)
    assert p.pos_now == clamped(next_to((her[0], her[1], her[2], her[3] - 30 - 6), SMALL, USABLE), SMALL, USABLE)
    assert p.pos_now[0] + SMALL[0] <= left  # on her left, never over her
    drawn, desk = p.player_rect(), p._box(p.her_pos, HER)
    assert drawn.right() < desk.left() and drawn.bottom() == pytest.approx(desk.bottom() - 36 * p._view()[0], abs=0.6)
    image = p.grab().toImage()
    middle = (drawn.center() * image.devicePixelRatio()).toPoint()
    assert image.pixelColor(middle).blue() > 200  # the player's own picture is the one shown


def test_the_picture_puts_the_real_player_where_it_will_stand(tmp_path):
    """The same rule, the same size: the real player opened from hidden stands just where the picture shows it."""
    from dronedesk.ui import player as P
    from dronedesk.ui.avatar import Avatar

    avatar = Avatar(150, "off", tmp_path, "none", size_for=lambda _f: 100)
    area = QApplication.primaryScreen().availableGeometry()
    avatar.move(*corner("bottom_right", (avatar.width(), avatar.height()), (area.left(), area.top(), area.right(), area.bottom())))
    cfg = MediaConfig()
    cfg.show_external, cfg.mode = False, "hidden"
    w = P.MediaPlayer(cfg, avatar)
    try:
        p = PlayerPreview(Place.of(avatar), Spot.of(w))
        w.show_player()
        pump(0.6)
        assert (w.width(), w.height()) == p.size_now and (w.x(), w.y()) == p.pos_now
    finally:
        w.close_player()


def test_drawing_the_hidden_player_shows_nothing_and_moves_nothing(tmp_path):
    from dronedesk.ui import player as P
    from dronedesk.ui.avatar import Avatar

    avatar = Avatar(150, "off", tmp_path, "none", size_for=lambda _f: 100)
    cfg = MediaConfig()
    cfg.show_external, cfg.mode, cfg.size = False, "hidden", 90
    w = P.MediaPlayer(cfg, avatar)
    try:
        moved = []
        w.placed.connect(lambda *a: moved.append(a))
        before = (w.isVisible(), w.mode, w.size(), w.minimumSize(), w.maximumSize(), w.pos(), w.main.isHidden(), w.pill.isHidden())
        picture, size = w.portrait()
        assert not picture.isNull() and size[0] == round(P.WIDTHS["mini"] * w._scale) and size[1] > 100
        assert (w.isVisible(), w.mode, w.size(), w.minimumSize(), w.maximumSize(), w.pos(), w.main.isHidden(), w.pill.isHidden()) == before
        assert not moved and cfg.mode == "hidden"
        w.show_player()
        pump(0.6)
        assert (w.width(), w.height()) == size  # the picture had its real size
    finally:
        w.close_player()


def test_a_player_saved_as_a_button_is_still_pictured_open_and_in_its_size_now(tmp_path):
    """Saved collapsed, it is a button from the start, never seen open: the picture is the open player all the same (drawn
    unseen as it became a button), and after a new size the same picture in that size. The button on the screen stays."""
    from dronedesk.ui import player as P
    from dronedesk.ui.avatar import Avatar

    avatar = Avatar(150, "off", tmp_path, "none", size_for=lambda _f: 100)
    cfg = MediaConfig()
    cfg.show_external, cfg.mode, cfg.size = False, "collapsed", 90
    w = P.MediaPlayer(cfg, avatar)
    try:
        pump(0.3)
        assert w.isVisible() and w.mode == "collapsed"
        button = (w.size(), w.pos())
        picture, size = w.portrait()
        assert not picture.isNull() and size[0] == round(P.WIDTHS["mini"] * w._scale) and size[1] > 100
        assert (w.size(), w.pos(), w.mode, w.pill.isHidden(), w.main.isHidden()) == (*button, "collapsed", False, True)
        before = w._scale
        assert w._resize(120)
        assert w.portrait()[1] == (round(size[0] * w._scale / before), round(size[1] * w._scale / before))
        assert w._resize(90)
        w.set_mode("mini")
        pump(0.6)
        assert (w.width(), w.height()) == size  # the picture had its real size
    finally:
        w.close_player()


def test_a_corner_is_proposed_and_one_that_would_cover_her_is_not_offered():
    p = preview()
    seen = []
    p.followed.connect(seen.append)
    assert p.corners["bottom_right"].isHidden() and not p.corners["top_left"].isHidden()  # she stands in that one
    p.corners["top_left"].click()
    assert p.pos_now == corner("top_left", SMALL, USABLE) and p.pos_now[1] >= 48  # below the taskbar
    assert p.corner_now == "top_left" and [n for n, b in p.corners.items() if b.isChecked()] == ["top_left"]
    assert seen == [False] and not p.follow and p.changed


def test_dragging_ends_follow_and_the_edges_and_the_taskbar_stop_it():
    p = preview()
    start = p.pos_now
    drag(p, -400, -200)
    k = p._view()[0]
    assert not p.follow and abs(p.pos_now[0] - (start[0] - 400)) <= 2 / k and abs(p.pos_now[1] - (start[1] - 200)) <= 2 / k
    drag(p, -5000, -5000)
    assert p.pos_now == (0, 48)  # whole on the monitor, under the taskbar
    at = p.player_rect().center().toPoint()
    QTest.mousePress(p, Qt.LeftButton, pos=at)
    assert all(b.isHidden() for b in p.corners.values())  # out of the way while it is carried
    QTest.mouseRelease(p, Qt.LeftButton, pos=at)
    assert [n for n, b in p.corners.items() if not b.isHidden()] == ["top_left", "top_right", "bottom_left"]  # not on her


def test_the_arrow_keys_move_it():
    p = preview()
    x, y = p.pos_now
    QTest.keyClick(p, Qt.Key_Left)
    QTest.keyClick(p, Qt.Key_Up, Qt.ShiftModifier)
    assert p.pos_now == (x - 40, y - 4) and not p.follow


def test_follow_brings_it_back_beside_her_and_off_keeps_it_where_it_stands():
    p = preview()
    beside = p.pos_now
    p.set_follow(False)
    assert p.pos_now == beside and p.changed  # a place of its own now, the same place
    p.to_corner("top_left")
    p.set_follow(True)
    assert p.pos_now == beside and p.follow and not p.changed


def test_a_new_size_stays_beside_her_or_keeps_its_place_whole_on_the_monitor():
    p = preview()
    p.resize_player(150)
    big = (690, 264)
    assert p.size_now == big and p.pos_now == p.beside(big) and not p.changed  # only the size: nothing to save for the place
    p.to_corner("top_left")
    p.resize_player(70)
    assert p.pos_now == corner("top_left", SMALL, USABLE)  # its top left corner stays
    p.move_to((5000, 5000))
    p.resize_player(150)
    assert p.pos_now == (1504 - 690, 1003 - 264)


def test_a_place_saved_for_a_monitor_that_is_gone_is_shown_on_hers():
    p = preview(follow=False, pos=(9000, -9000))
    assert p.pos_now == (1504 - SMALL[0], 48) and not p.follow


# ---------------------------------------------------------------- the page


def test_the_page_is_light_with_its_own_apply_and_says_what_to_do():
    d = dialog()
    assert d._player_index in d._light and not d.apply_all.isHidden() and d.apply_look.isHidden()
    assert d.foot_note.text() in ("Drag the player.", "Перетащите плеер.")
    assert not d.credit.isHidden()  # her picture is on this page too
    assert d.player_preview.isVisibleTo(d)


def test_moving_it_is_only_proposed_and_apply_writes_the_place_and_the_size(tmp_path):
    s = Settings()
    d = dialog(s)
    d.player_preview.to_corner("top_left")
    assert not d.media_follow.isChecked()  # the switch says what the picture shows
    d.player_size.setValue(120)
    assert d.player_preview.size_now == (552, 211)
    assert (s.media.placement, s.media.x, s.media.y, s.media.size) == ("follow", None, None, 100)  # nothing yet
    d.apply()
    want = corner("top_left", (552, 211), USABLE)
    assert (s.media.placement, s.media.x, s.media.y, s.media.size) == ("manual", *want, 120)
    kept = Settings.load()
    assert (kept.media.placement, kept.media.x, kept.media.y, kept.media.size) == ("manual", *want, 120)
    assert not d.player_preview.changed  # what was applied is how it stands now


def test_cancel_discards_the_place_and_the_size():
    s = Settings()
    d = dialog(s)
    d.player_preview.to_corner("top_right")
    d.player_size.setValue(140)
    d.media_auto_hide_s.setValue(30)
    d.reject()
    assert (s.media.placement, s.media.x, s.media.y, s.media.size, s.media.auto_hide_s) == ("follow", None, None, 100, 10)


def test_an_untouched_place_is_not_rewritten_and_switching_follow_on_is_saved():
    s = Settings()
    s.media.placement, s.media.x, s.media.y = "manual", 9000, 300  # saved on a monitor that is not there now
    d = dialog(s)
    assert not d.media_follow.isChecked() and not d.player_preview.follow
    d.apply()
    assert (s.media.placement, s.media.x, s.media.y) == ("manual", 9000, 300)
    d.media_follow.setChecked(True)
    assert d.player_preview.follow and d.player_preview.pos_now == d.player_preview.beside()
    d.apply()
    assert s.media.placement == "follow"


def test_switching_follow_off_keeps_it_where_it_stood_beside_her():
    s = Settings()
    d = dialog(s)
    beside = d.player_preview.pos_now
    d.media_follow.setChecked(False)
    d.apply()
    assert (s.media.placement, s.media.x, s.media.y) == ("manual", *beside)


def test_restoring_the_page_brings_it_back_beside_her_and_writes_nothing():
    s = Settings()
    s.media.placement, s.media.x, s.media.y, s.media.size, s.media.auto_hide_s = "manual", 40, 300, 130, 45
    d = dialog(s)
    d.restore_page()
    assert d.media_follow.isChecked() and d.player_preview.follow and d.player_size.value() == 100
    assert d.media_auto_hide_s.value() == 10 and d.player_preview.size_now == SMALL
    assert (s.media.placement, s.media.x, s.media.size) == ("manual", 40, 130)


def test_the_auto_hide_delay_is_saved_and_only_offered_with_auto_hide():
    s = Settings()
    d = dialog(s)
    d.media_auto_hide.setChecked(False)
    assert not d.media_auto_hide_s.isEnabledTo(d)
    d.media_auto_hide.setChecked(True)
    d.media_auto_hide_s.setValue(25)
    d.apply()
    assert s.media.auto_hide and s.media.auto_hide_s == 25


def test_hiding_the_player_greys_it_in_the_picture():
    d = dialog()
    d.media_enabled.setChecked(False)
    assert not d.player_preview.shown
    d.media_enabled.setChecked(True)
    assert d.player_preview.shown


def test_the_search_finds_a_player_setting_and_hides_the_headings_with_nothing_under_them():
    d = dialog()
    d.search.setText(d.media_duck.text())  # "Lower the music", in the language of the window
    assert not d.sections.item(d._player_index).isHidden()
    duck = d.media_duck.parentWidget()
    group = next(g for g in d._cards if g.isAncestorOf(d.media_follow))
    assert not duck.isHidden() and group.isHidden() and not d.player_preview.isHidden()
    d.search.setText("")
    assert not group.isHidden() and not d.media_follow.parentWidget().isHidden()
