"""docs/IDEAS_PLAN.md item 16: windows already open follow a drone switch fully, not only their shared style sheet: the dark
rail of the settings, the tray popup and the Windows title bar."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QMenu, QWidget

from dronedesk.assistant import State
from dronedesk.ui import chrome, design, dialogs
from dronedesk.ui.tray_popup import TrayPopup, TrayState

YELLOW, RED = "#f2c230", "#d8343c"


@pytest.fixture(autouse=True)
def _app():
    QApplication.instance() or QApplication([])
    dialogs.set_accent(dialogs.ACCENT)
    yield
    dialogs.set_accent(dialogs.ACCENT)


def test_the_rail_sheet_follows_the_switch():
    rail = dialogs._GroupRail()
    dialogs.set_accent(YELLOW)
    assert design.tinted("#3a3740", YELLOW) in rail.styleSheet()
    dialogs.set_accent(RED)
    sheet = rail.styleSheet()
    assert design.tinted("#3a3740", RED) in sheet and design.tinted("#3a3740", YELLOW) not in sheet


def test_a_closed_widget_is_forgotten():
    rail = dialogs._GroupRail()
    count = len(dialogs._followers)
    rail.deleteLater()
    del rail
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)  # the window really closed and deleted
    import gc

    gc.collect()
    dialogs.set_accent(YELLOW)  # no error from the deleted one
    assert len(dialogs._followers) < count


def _popup():
    now = {"name": "Узи", "state": State.WAITING, "hotkey": "Ctrl+Alt+N", "quiet": False, "player": False}
    actions = {n: (lambda *a: None) for n in ("listen", "type", "quiet", "player", "sleep", "settings")}
    return TrayPopup(lambda: TrayState(**now), actions, QMenu(), QMenu())


def _corner(widget: QWidget) -> QColor:
    image = widget.grab().toImage()
    return image.pixelColor(QPoint(image.width() // 2, image.height() - 6))


def test_the_open_tray_popup_is_recoloured_at_once():
    """Rendered offscreen: the popup's own background before and after a switch made while it is open."""
    dialogs.set_accent(YELLOW)
    popup = _popup()
    popup.resize(480, 400)
    popup.show()
    QApplication.processEvents()
    before = _corner(popup)
    dialogs.set_accent(RED)
    QApplication.processEvents()
    after = _corner(popup)
    popup.close()
    assert before.name() == design.tinted(dialogs.BG, YELLOW)
    assert after.name() == design.tinted(dialogs.BG, RED)
    assert design.tinted(dialogs.BUTTON, RED) in popup.styleSheet()


def test_the_title_bar_is_dressed_again_in_the_new_colour(monkeypatch):
    seen = []
    monkeypatch.setattr(chrome, "dress", lambda window, *colours, hue_of=None: seen.append((window, colours, hue_of)))
    window = QWidget()
    window.show()
    chrome._dressed[window] = (design.BG, design.TEXT, design.EDGE)
    chrome.redress(RED)
    window.close()
    assert seen == [(window, (design.BG, design.TEXT, design.EDGE), RED)]


def test_the_title_bar_colours_take_the_hue():
    plain = chrome.frame_colours(design.BG, design.TEXT, design.EDGE, dialogs.ACCENT)
    red = chrome.frame_colours(design.BG, design.TEXT, design.EDGE, RED)
    assert plain[0] == red[0]  # light or dark as before
    assert plain[1] != red[1]  # the caption moved to her hue
