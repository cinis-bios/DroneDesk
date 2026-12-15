"""Where she stands: on the taskbar in a corner she keeps, or exactly where the user left her."""
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from dronedesk.ui import utility_motion
from dronedesk.ui.placement import corner, corner_at, old_corner_at
from test_app_wiring import dronedesk, pump  # noqa: F401

AREA, SIZE = (0, 0, 1919, 1039), (170, 220)


def test_down_she_stands_right_on_the_taskbar():
    x, y = corner("bottom_right", SIZE, AREA)
    assert y + SIZE[1] == 1040 and 1920 - (x + SIZE[0]) == 13


def test_a_corner_is_recognised_also_the_one_of_earlier_versions():
    assert corner_at(corner("top_left", SIZE, AREA), SIZE, AREA) == "top_left" and corner_at((500, 500), SIZE, AREA) == ""
    assert old_corner_at((1919 - 170 - 24, 1039 - 220 - 24), SIZE, AREA) == "bottom_right" and old_corner_at((500, 500), SIZE, AREA) == ""


def _here(app):
    a = QApplication.primaryScreen().availableGeometry()
    return (app.avatar.width(), app.avatar.height()), (a.left(), a.top(), a.right(), a.bottom())


def test_let_go_near_a_corner_she_takes_it_and_elsewhere_she_stays(dronedesk):  # noqa: F811
    utility_motion.configure("off")
    try:
        ui, (size, area) = dronedesk.settings.ui, _here(dronedesk)
        x, y = corner("bottom_left", size, area)
        dronedesk.avatar.move(x + 10, y - 12)
        dronedesk._on_moved(dronedesk.avatar.pos())
        assert ui.corner == "bottom_left" and (dronedesk.avatar.x(), dronedesk.avatar.y()) == (x, y) == (ui.x, ui.y)
        free = QPoint((area[2] - size[0]) // 2, max(area[1], (area[3] - size[1]) // 2 - 50))
        dronedesk.avatar.move(free)
        dronedesk._on_moved(free)
        assert ui.corner == "" and dronedesk.avatar.pos() == free
        dronedesk._place_avatar()
        assert dronedesk.avatar.pos() == free
    finally:
        utility_motion.configure("full")


def test_she_stays_right_where_she_was_put_beside_a_corner_or_half_over_the_edge(dronedesk):  # noqa: F811
    utility_motion.configure("off")
    try:
        ui, (size, area) = dronedesk.settings.ui, _here(dronedesk)
        x, y = corner("bottom_right", size, area)
        whole = QApplication.primaryScreen().geometry()
        for put, want in (((x - 25, y), (x - 25, y)), ((x + 40, y + 30), (x + 40, y + 30)),
                          ((5000, 5000), (whole.right() - size[0] // 2, whole.bottom() - size[1] // 2))):
            ui.x, ui.y, ui.corner = *put, ""
            if put[0] < 5000:
                dronedesk.avatar.move(*put)
                dronedesk._on_moved(dronedesk.avatar.pos())
                assert ui.corner == ""
            else:
                ui.x, ui.y = want[0], want[1]
            dronedesk._place_avatar()  # the next start leaves her there
            assert (dronedesk.avatar.x(), dronedesk.avatar.y()) == want == (ui.x, ui.y)
    finally:
        utility_motion.configure("full")


def test_the_bar_of_the_sidebar_travels_and_a_layout_does_not_cut_it_short():
    from PySide6.QtCore import Qt

    from dronedesk.ui.widgets import SectionList

    QApplication.instance() or QApplication([])
    utility_motion.configure("full", saver=False)
    view = SectionList()
    view.addItems(["a", "b", "c", "d"])
    view.setCurrentRow(0)
    view.setAttribute(Qt.WA_DontShowOnScreen)
    view.show()
    QApplication.processEvents()
    view.setCurrentRow(3)
    assert view.top.running and view.top.target > view.top.value
    view.sync()
    assert view.top.running
    view.close()


def test_the_tail_hangs_in_front_of_the_taskbar_and_the_desk_stands_on_it():
    from dronedesk.ui.placement import standing

    full = (0, 0, 1919, 1079)
    area = standing(full, AREA, 30)
    assert corner("bottom_right", SIZE, area)[1] + SIZE[1] - 30 == 1040  # the desk's lower edge: where the taskbar begins
    assert standing(full, AREA, 60)[3] == 1079 and standing(full, full, 30) == full  # never off the screen


def test_a_place_of_an_earlier_version_near_a_corner_or_partly_off_the_screen_becomes_that_corner(dronedesk):  # noqa: F811
    utility_motion.configure("off")
    try:
        ui, (size, area) = dronedesk.settings.ui, _here(dronedesk)
        x, y = corner("bottom_right", size, area)
        ui.corner, ui.x, ui.y = "auto", x + 15, y + 50
        dronedesk._place_avatar()
        assert ui.corner == "bottom_right" and (dronedesk.avatar.x(), dronedesk.avatar.y()) == (x, y)
    finally:
        utility_motion.configure("full")
