"""The tray's popup: what it shows comes from the running application, its buttons are the old handlers, it opens whole on the
screen and closes as a menu does."""

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from dronedesk.assistant import State
from dronedesk.characters import BY_ID
from dronedesk.ui.placement import beside
from dronedesk.ui.tray_popup import TrayPopup, TrayState

from test_app_wiring import dronedesk, pump, walk  # noqa: F401  (fixture)


@pytest.fixture
def popup():
    """A popup over a small stand-in for the application."""
    QApplication.instance() or QApplication([])
    now = {"name": "Узи", "state": State.WAITING, "hotkey": "Ctrl+Alt+N", "quiet": False, "player": False}
    ran = []
    actions = {name: (lambda *a, n=name: ran.append((n, *a))) for name in ("listen", "type", "quiet", "player", "sleep", "settings")}
    drones, more = QMenu(), QMenu()
    more.addAction("Память…", lambda: ran.append(("memory",)))
    p = TrayPopup(lambda: TrayState(**now), actions, drones, more)
    yield p, now, ran
    p.close()


def test_right_click_on_the_tray_icon_opens_it_and_left_click_still_hides_her(dronedesk):  # noqa: F811
    assert dronedesk.tray.contextMenu() is None  # nothing else opens over it
    dronedesk._on_tray(QSystemTrayIcon.Context)
    pump()
    assert dronedesk.popup.isVisible()
    area = (dronedesk.popup.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    assert area.contains(dronedesk.popup.geometry())
    dronedesk.popup.close()
    shown = dronedesk.avatar.isVisible()
    dronedesk._on_tray(QSystemTrayIcon.Trigger)
    assert dronedesk.avatar.isVisible() is not shown and not dronedesk.popup.isVisible()


def test_her_own_menu_is_the_same_popup(dronedesk):  # noqa: F811
    dronedesk.avatar.menu_requested.emit(QPoint(300, 300))
    pump()
    assert dronedesk.popup.isVisible()
    dronedesk.popup.close()


def test_it_shows_what_is_really_on(dronedesk):  # noqa: F811
    popup = dronedesk.popup
    dronedesk.settings.wake.hotkey = "ctrl+shift+f9"
    dronedesk.assistant._set(State.WAITING)
    popup.open_at(QRect(400, 400, 1, 1))
    assert popup.name.text() == dronedesk.assistant.character.display_name and popup.state.text() == "Готова"
    assert popup.listen.accessibleName() == "Слушать, Ctrl+Shift+F9"
    assert popup.sleep.text() == "Спать" and not popup.quiet.isChecked()
    dronedesk.assistant.sleep()  # "спи", while the popup is open
    dronedesk.bridge.quiet.emit(True)  # "тихий режим"
    pump()
    assert popup.state.text() == "Сплю" and popup.sleep.text() == "Проснуться" and popup.quiet.isChecked()
    dronedesk._apply_drone("v")  # "переключись на Ви"
    pump()
    assert popup.name.text() == BY_ID["v"].display_name
    popup.close()


def test_the_player_button_follows_the_player(dronedesk):  # noqa: F811
    popup = dronedesk.popup
    dronedesk.player.set_mode("hidden")
    popup.refresh()
    assert popup.player.text() == "Показать плеер"
    popup.player.click()
    assert dronedesk.player.isVisible() and popup.player.text() == "Скрыть плеер"
    dronedesk.player.set_mode("hidden")  # closed by voice or by its own button
    popup.open_at(QRect(400, 400, 1, 1))
    assert popup.player.text() == "Показать плеер"
    popup.close()


def test_everything_else_is_still_there_once(dronedesk):  # noqa: F811
    titles = [a.text() for a in walk(dronedesk.menu) if a.text()]
    for wanted in ("Вид", "Анимация", "Поверх всех окон", "Мои названия…", "Мои команды…", "Напоминания и задачи…", "Память…", "Подключения…",
                   "Что она умеет…", "Голос", "Проверка слуха (ничего не выполнять)", "Выход"):
        assert wanted in titles, wanted
    for here in ("Настройки…", "Спать", "Написать команду…", "Дрон"):  # these are in the popup itself
        assert here not in titles, here
    dronedesk.character_menu.aboutToShow.emit()
    assert "Экран выбора…" in [a.text() for a in dronedesk.character_menu.actions()]


def test_listen_and_type_close_it_first(popup):
    p, _now, ran = popup
    for button, name in ((p.listen, "listen"), (p.type, "type"), (p.settings, "settings")):
        p.open_at(QRect(400, 400, 1, 1))
        button.click()
        assert not p.isVisible()
        pump()
        assert ran[-1] == (name,)


def test_the_quick_controls_stay_open_and_say_what_they_did(popup):
    p, now, ran = popup
    p.open_at(QRect(400, 400, 1, 1))
    p.quiet.click()
    assert ran[-1] == ("quiet", True) and p.isVisible() and not p.quiet.isChecked()  # the application did not change: nor does it
    now["quiet"] = True
    p.refresh()
    assert p.quiet.isChecked()
    p.sleep.click()
    assert ran[-1] == ("sleep",) and p.isVisible()


def test_the_keyboard_is_enough(popup):
    p, _now, ran = popup
    p.open_at(QRect(400, 400, 1, 1))
    p.listen.setFocus()
    order = [p.listen, p.type, p.quiet, p.player, p.sleep, p.drone, p.settings, p.more]
    for here, following in zip(order, order[1:]):
        assert p.focusWidget() is here
        p.focusNextChild()
        assert p.focusWidget() is following
    p.sleep.setFocus()
    QTest.keyClick(p.sleep, Qt.Key_Return)
    assert ran[-1] == ("sleep",)
    QTest.keyClick(p.sleep, Qt.Key_Escape)
    assert not p.isVisible()


def test_it_closes_when_another_program_is_used(popup):
    p, *_ = popup
    p.open_at(QRect(400, 400, 1, 1))
    p._app_state(Qt.ApplicationInactive)
    assert not p.isVisible()


def test_a_choice_in_more_closes_both_and_escape_comes_back(popup, monkeypatch):
    p, _now, ran = popup
    p.open_at(QRect(400, 400, 1, 1))
    monkeypatch.setattr(p, "_show_list", lambda menu, at: None)  # Escape in the list
    p.more.click()
    assert p.isVisible()
    monkeypatch.setattr(p, "_show_list", lambda menu, at: menu.actions()[0].trigger())
    p.more.click()
    assert ran[-1] == ("memory",) and not p.isVisible()


@pytest.mark.parametrize("area", [(0, 0, 1919, 1039), (-1920, 200, -1, 1239), (48, 0, 1367, 911)])
@pytest.mark.parametrize("corner", [(0, 0), (1, 0), (0, 1), (1, 1), (0.5, 1)])
def test_it_is_whole_on_the_monitor_of_the_icon(area, corner):
    size = (368, 330)
    x = round(area[0] + corner[0] * (area[2] - area[0]))
    y = round(area[1] + corner[1] * (area[3] - area[1])) + (20 if corner[1] else -20)  # the icon is in the taskbar, outside
    left, top = beside((x - 8, y - 8, x + 8, y + 8), size, area)
    assert area[0] <= left and left + size[0] - 1 <= area[2] and area[1] <= top and top + size[1] - 1 <= area[3]
