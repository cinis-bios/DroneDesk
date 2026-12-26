"""The typing box (25.12.2026). The user's words: "something like appearing text filled space and the answer is coming
from the bubble that is attached to avatar. Not full interface for chat". Ctrl+Alt+C, the tray's "Type a command" and a
click on her bubble bring up a small field by her; what is typed goes to her like a spoken command; her answer comes in
her own bubble, which steps aside from the field, as the status line does. The whole chat stays in the tray menu."""

import pytest
from PySide6.QtCore import QEvent, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dronedesk import i18n
from dronedesk.ui import placement
from test_app_wiring import dronedesk, pump, walk  # noqa: F401


def _covers(a, b) -> bool:
    return not (a[2] < b[0] or a[0] > b[2] or a[3] < b[1] or a[1] > b[3])


# ------------------------------------------------------------------ where it stands

# The user's laptop on 25.12.2026 (logical pixels, measured): Uzi in the bottom right corner, her desk on the bottom of
# the screen and her tail under it, the player on her left.
AREA = (4, 52, 1499, 998)  # the screen's available geometry, 4 px in
HER = (1343, 834, 1508, 1051)
BELOW = 49
PLAYER = (993, 945, 1338, 1002)
W, H = 320, 46


def test_with_no_room_under_her_it_stands_over_her_head_clear_of_the_player():
    x, y = placement.type_spot(HER, (W, H), AREA, BELOW, [PLAYER])
    box = (x, y, x + W - 1, y + H - 1)
    assert y + H - 1 < HER[1]  # over her head
    assert not _covers(box, HER) and not _covers(box, PLAYER)
    assert AREA[0] <= x and x + W - 1 <= AREA[2] and AREA[1] <= y
    assert x == AREA[2] - W + 1  # centred on her as far as the edge of the screen lets it


def test_with_room_it_stands_under_her_desk_centred_on_her():
    her = (700, 300, 865, 517)  # in the middle of the screen, with a tail of 49 under her desk
    x, y = placement.type_spot(her, (W, H), AREA, below=49)
    assert y == 517 - 49 + 6 and x == (700 + 865) // 2 - W // 2


def test_with_no_room_over_or_under_her_it_stands_beside_her():
    area = (0, 0, 1499, 300)
    her = (700, 20, 865, 280)
    x, y = placement.type_spot(her, (W, H), area)
    assert not _covers((x, y, x + W - 1, y + H - 1), her) and x + W - 1 < her[0]


def test_step_aside_moves_as_little_as_it_takes():
    area = (0, 0, 1000, 1000)
    assert placement.step_aside((10, 10, 110, 60), [(500, 500, 600, 600)], area) == (10, 10, 110, 60)  # nothing in the way
    assert placement.step_aside((10, 500, 110, 560), [(0, 520, 400, 600)], area) == (10, 455, 110, 515)  # up: nearer
    # The player and the typing box both in the way: clear of the two, not only of the first.
    moved = placement.step_aside((10, 700, 110, 900), [(0, 850, 400, 950), (50, 600, 300, 640)], area)
    assert not any(_covers(moved, other) for other in ((0, 850, 400, 950), (50, 600, 300, 640)))


# ------------------------------------------------------------------ the field


@pytest.fixture
def box():
    QApplication.instance() or QApplication([])
    from dronedesk.ui.type_box import TypeBox

    box = TypeBox("#5b2fb0")
    yield box
    box.hide()


def test_enter_sends_the_words_and_stays_for_the_next(box):
    sent = []
    box.send.connect(sent.append)
    box.open_by(QRect(800, 400, 166, 218))
    assert box.isVisible()
    box.input.setText("  который час ")
    QTest.keyClick(box.input, Qt.Key_Return)
    assert sent == ["который час"] and box.input.text() == "" and box.isVisible()
    QTest.keyClick(box.input, Qt.Key_Return)  # nothing typed: nothing sent
    assert sent == ["который час"] and not box.send_button.isEnabled()


def test_esc_clears_it_and_closes_it(box):
    box.open_by(QRect(800, 400, 166, 218))
    box.input.setText("полуготовое")
    QTest.keyClick(box.input, Qt.Key_Escape)
    assert not box.isVisible() and box.input.text() == ""


def test_a_click_elsewhere_closes_it_and_keeps_the_words(box):
    box.open_by(QRect(800, 400, 166, 218))
    box.input.setText("полуготовое")
    active = [True]
    box.isActiveWindow = lambda: active[0]  # what Windows tells it: offscreen windows never really have the keyboard
    box.changeEvent(QEvent(QEvent.ActivationChange))  # it got the keyboard
    assert box.isVisible()
    active[0] = False
    box.changeEvent(QEvent(QEvent.ActivationChange))  # a click on another window
    assert not box.isVisible() and box.input.text() == "полуготовое"
    box.open_by(QRect(800, 400, 166, 218))
    assert box.input.text() == "полуготовое"  # waiting for the next time


def test_it_never_closes_itself_before_it_had_the_keyboard(box):
    box.open_by(QRect(800, 400, 166, 218))
    box._was_active = False  # Windows refused it the keyboard: it waits for Esc or the keys
    box.isActiveWindow = lambda: False
    box.changeEvent(QEvent(QEvent.ActivationChange))
    assert box.isVisible()


def test_up_brings_back_what_was_sent(box):
    box.open_by(QRect(800, 400, 166, 218))
    for words in ("первое", "второе"):
        box.input.setText(words)
        QTest.keyClick(box.input, Qt.Key_Return)
    box.input.setText("пишу")
    QTest.keyClick(box.input, Qt.Key_Up)
    assert box.input.text() == "второе"
    QTest.keyClick(box.input, Qt.Key_Up)
    assert box.input.text() == "первое"
    QTest.keyClick(box.input, Qt.Key_Down)
    QTest.keyClick(box.input, Qt.Key_Down)
    assert box.input.text() == "пишу"


def test_it_wears_every_drones_colour_and_names_her(box):
    from dronedesk.media.theme import accent_for

    for drone in ("uzi", "v", "n", "j", "cyn", "nori"):
        box.restyle(accent_for(drone, "#6fd0ff"))
        assert box.look.accent == accent_for(drone, "#6fd0ff") and box.grab().width() > 0
    i18n.set_language("en")
    box.set_name("Uzi")
    assert box.input.placeholderText() == "Write to Uzi…"


# ------------------------------------------------------------------ in the application


def test_the_keys_bring_up_the_box_by_her_and_its_words_go_to_her_as_text(dronedesk, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(dronedesk.assistant, "submit", lambda text, doubtful=None, via="voice": sent.append((text, via)))
    dronedesk.chat_hotkey.pressed.emit()  # Ctrl+Alt+C
    pump()
    box = dronedesk.type_box
    assert box is not None and box.isVisible() and dronedesk.chat_panel is None  # a field, not the chat window
    assert not box.geometry().intersects(dronedesk.avatar.frameGeometry())
    box.input.setText("который час")
    QTest.keyClick(box.input, Qt.Key_Return)
    assert sent == [("который час", "text")] and box.isVisible()
    dronedesk.chat_hotkey.pressed.emit()  # the keys again: away
    pump()
    assert not box.isVisible()


def test_her_answer_to_typed_words_shows_in_her_bubble_even_with_the_bubble_off(dronedesk, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dronedesk.assistant, "submit", lambda *a, **k: None)
    dronedesk.settings.ui.show_bubble = False
    dronedesk.bubble.hide()
    dronedesk._on_bubble("Сейчас 12:00.", "reply")
    assert not dronedesk.bubble.isVisible()  # she was not typed to: the bubble stays off
    dronedesk._open_box()
    dronedesk.type_box.input.setText("который час")
    dronedesk.type_box._send()
    dronedesk._on_bubble("Сейчас 12:00.", "reply")
    assert dronedesk.bubble.isVisible() and dronedesk.bubble.text == "Сейчас 12:00."
    dronedesk.type_box.close_box()


LONG = "Длинный ответ про что-то важное, на несколько строк. " * 8


def _bubble_at(n, text: str = LONG) -> QRect:
    n.bubble.hide()
    n.bubble.show_text(text, "reply", n.avatar.frameGeometry())
    return n.bubble.geometry()


def _status_at(n) -> QRect:
    n.status_line.hide()
    n.status_line.show_text("Думаю…", n.avatar.frameGeometry())
    return n.status_line.geometry()


def test_her_bubble_and_the_status_line_step_aside_from_the_box(dronedesk):  # noqa: F811
    dronedesk._open_box()
    box = dronedesk.type_box.geometry()
    beside, avoid = dronedesk.bubble.beside, dronedesk.status_line.avoid
    dronedesk.bubble.beside = dronedesk.status_line.avoid = lambda: None
    assert _bubble_at(dronedesk).intersects(box) and _status_at(dronedesk).intersects(box)  # where they stood before
    dronedesk.bubble.beside, dronedesk.status_line.avoid = beside, avoid
    assert not _bubble_at(dronedesk).intersects(box)
    assert not _status_at(dronedesk).intersects(box)
    dronedesk.type_box.close_box()


@pytest.mark.parametrize("dronedesk", [{"media.enabled": False}], indirect=True)
def test_with_music_off_her_bubble_still_steps_aside_from_the_box(dronedesk):  # noqa: F811
    assert dronedesk.player is None  # the player, which used to tell the bubble what to avoid, never started
    dronedesk._open_box()
    box = dronedesk.type_box.geometry()
    beside = dronedesk.bubble.beside
    dronedesk.bubble.beside = lambda: None
    assert _bubble_at(dronedesk).intersects(box)  # where it would stand if it knew nothing of the box
    dronedesk.bubble.beside = beside
    assert not _bubble_at(dronedesk).intersects(box)
    dronedesk.type_box.close_box()


def test_the_box_goes_with_her_when_she_moves(dronedesk):  # noqa: F811
    dronedesk._open_box()
    before = dronedesk.type_box.pos()
    dronedesk.avatar.move(dronedesk.avatar.x() - 300, dronedesk.avatar.y() - 200)
    dronedesk._box_follow()
    assert dronedesk.type_box.pos() != before
    assert not dronedesk.type_box.geometry().intersects(dronedesk.avatar.frameGeometry())
    dronedesk.type_box.close_box()


def test_type_a_command_opens_the_box_with_its_words(dronedesk):  # noqa: F811
    dronedesk._type_command("поставь таймер на ")  # the tray's button, and the examples of "What she can do"
    box = dronedesk.type_box
    assert box.isVisible() and box.input.text() == "поставь таймер на "
    box.close_box()


def test_the_tray_menu_still_opens_the_whole_chat(dronedesk):  # noqa: F811
    action = next(a for a in walk(dronedesk.menu) if a.text() == "История чата…")
    action.trigger()
    assert dronedesk.chat_panel is not None and dronedesk.chat_panel.isVisible()
    dronedesk.chat_panel.close_chat()


def test_a_drone_switch_dresses_the_open_box(dronedesk):  # noqa: F811
    from dronedesk.media.theme import accent_for

    dronedesk._open_box()
    dronedesk._apply_drone("v", load_avatar=False)
    assert dronedesk.type_box.look.accent == accent_for("v", dronedesk.settings.media.nori_accent)
    assert dronedesk.type_box.input.placeholderText() == "Напиши V…"
    dronedesk.type_box.close_box()
