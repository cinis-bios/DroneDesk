"""The size of each drone and of the player, from the settings (Appearance page)."""
import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from dronedesk.config import MediaConfig, Settings, percent
from dronedesk.ui.dialogs import SettingsDialog
from dronedesk.ui.look_page import DesktopPreview, Place
from dronedesk.ui.placement import corner

SCREEN = [((0, 0, 1919, 1079), (0, 0, 1919, 1039))]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    return QApplication.instance() or QApplication([])


def place(pos=(1000, 500)):
    picture = QPixmap(170, 220)
    picture.fill(Qt.red)
    return Place(picture, (170, 220), pos, SCREEN)


def test_a_size_from_the_file_is_always_usable():
    s = Settings._from_dict({"ui": {"sizes": {"mini_v": 900, "mini_n": "big", "mini_j": 80}}})
    assert [s.ui.size_of(f) for f in ("mini_v", "mini_n", "mini_j", "mini_uzi")] == [200, 100, 80, 100]
    s.ui.sizes = None
    assert s.ui.size_of("mini_v") == 100 and percent(float("nan"), 70, 150) == 100


def test_each_drone_keeps_her_own_size_and_nothing_is_saved_before_apply():
    s = Settings()
    s.ui.avatar, s.ui.character = "mini_uzi", "uzi"
    d = SettingsDialog(s, [], "ok", lambda _m: "ready", place=place())
    assert {"mini_uzi", "mini_v", "mini_n", "mini_j", "mini_cyn"} <= set(d.sizes) and not d.apply_look.isEnabled()
    d.sizes["mini_v"].setValue(143)  # in steps of five
    assert d.preview.place.scale == 1.0 and d.apply_look.isEnabled()  # she is not the one in the picture
    d.sizes["mini_uzi"].setValue(80)
    d.player_size.setValue(120)  # on the Player page now, beside its picture: applied with the other pages
    assert d.preview.place.scale == 0.8 and s.ui.sizes == {} and s.media.size == 100
    d.apply_look.click()
    kept = Settings.load()
    assert (kept.ui.size_of("mini_v"), kept.ui.size_of("mini_uzi"), kept.ui.size_of("mini_n"), kept.media.size) == (145, 80, 100, 100)
    assert not d.apply_look.isEnabled()
    d.apply()
    assert Settings.load().media.size == 120


def test_the_preview_keeps_the_corner_or_the_desk():
    at = corner("bottom_right", (170, 220), SCREEN[0][1])
    p = DesktopPreview(place(at))
    p.resize_her(1.5)
    assert p.pos_now == corner("bottom_right", (255, 330), SCREEN[0][1]) and not p.changed
    p = DesktopPreview(place())
    p.resize_her(1.5)
    assert p.pos_now[1] + 330 == 500 + 220 and abs(p.pos_now[0] + 127 - 1085) <= 1
    p.resize_her(1.0)
    assert p.place.size == (170, 220) and abs(p.pos_now[0] - 1000) <= 1


def test_the_player_grows_and_comes_back_exactly(tmp_path):
    from dronedesk.ui import player as P
    from dronedesk.ui.avatar import Avatar

    avatar = Avatar(150, "off", tmp_path, "none", size_for=lambda _f: 100)
    cfg = MediaConfig()
    cfg.show_external = False
    w = P.MediaPlayer(cfg, avatar)
    try:
        w.set_mode("mini", remember=False)
        plain = [w.width(), w.cover.width(), w.lists.height(), w.styleSheet(), w.lyrics.size_]
        w.set_size(70)
        assert w.width() == round(P.WIDTHS["mini"] * 0.7) and w.cover.width() < plain[1]
        w.set_mode("collapsed", remember=False)
        assert w.width() == round(P.WIDTHS["collapsed"] * 0.7)
        w.set_size(100)
        w.set_mode("mini", remember=False)
        assert [w.width(), w.cover.width(), w.lists.height(), w.styleSheet(), w.lyrics.size_] == plain
    finally:
        w.close_player()


def test_an_avatar_is_drawn_in_her_size(tmp_path):
    from dronedesk.ui.avatar import Avatar

    sizes = {"none": 100}
    a = Avatar(150, "off", tmp_path, "none", size_for=lambda f: sizes.get(f, 100))
    usual = a.width()
    sizes["none"] = 150
    a.load_avatar(tmp_path / "avatar" / "none")
    assert a.width() == round(usual * 1.5) and json.dumps(a.scale) == "1.5"


@pytest.mark.parametrize("kept", ["bottom_right", "manual"])
def test_applying_a_size_keeps_her_spot_on_the_desktop(tmp_path, kept):
    """The application's own steps, without the rest of the application."""
    from types import SimpleNamespace

    from dronedesk.app import DroneDeskApp
    from dronedesk.ui.avatar import Avatar

    s = Settings()
    s.ui.avatar, s.ui.corner = "none", kept
    app = DroneDeskApp.__new__(DroneDeskApp)
    app.settings, app._apply_worn = s, lambda: None
    app.avatar = Avatar(150, "off", tmp_path, "none", size_for=s.ui.size_of)
    app.bubble, app.player = SimpleNamespace(reposition=lambda _r: None), None
    area = QApplication.primaryScreen().geometry()
    app.avatar.move(area.center())
    s.ui.x, s.ui.y = app.avatar.x(), app.avatar.y()
    app._place_avatar()
    app.avatar.move(s.ui.x, s.ui.y)
    old = app.avatar.frameGeometry()
    s.ui.sizes = {"none": 70}
    app._apply_size()
    new = app.avatar.frameGeometry()
    assert new.width() == round(old.width() * 0.7) and (s.ui.x, s.ui.y) == (new.x(), new.y())
    assert abs(new.bottom() - old.bottom()) <= 1
    assert abs(new.right() - old.right()) <= 1 if kept == "bottom_right" else abs(new.center().x() - old.center().x()) <= 1
