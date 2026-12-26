"""The V3 interface pass: the segmented bar follows its surface, the voice name is readable, windows fade only when a
person closes them, painted controls follow the accent as it is shown."""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget

from dronedesk.ui import design, dialogs, widgets
from dronedesk.ui.utility_motion import UtilityDialog


def _app():
    return QApplication.instance() or QApplication([])


def test_segmented_is_light_only_under_the_light_page():
    _app()
    dark_parent, light_parent = QWidget(), QWidget()
    light_parent.setStyleSheet(f"QWidget#content {{ background: {design.LIGHT}; }}")
    dark, light = widgets.Segmented(dark_parent, joined=True), widgets.Segmented(light_parent, joined=True)
    assert not dark._on_light()
    assert light._on_light()


def test_piper_model_reads_as_words():
    assert dialogs._piper_words("C:/x/ru_RU-dmitri-medium.onnx").startswith("Piper · Dmitri (")
    assert dialogs._piper_words("") == "Piper"


def test_a_close_from_the_program_is_instant():
    _app()
    dialog = UtilityDialog()
    dialog.show()
    dialog.close()
    assert not dialog.isVisible()


def test_escape_from_code_rejects_at_once():
    _app()
    dialog = UtilityDialog()
    dialog.show()
    QApplication.sendEvent(dialog, QKeyEvent(QEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
    assert not dialog.isVisible()


def test_a_fade_closes_the_window_in_the_end():
    _app()
    dialog = UtilityDialog()
    dialog.show()
    closed = []
    assert dialog._fade_out(lambda: closed.append(True))
    assert dialog._fade_out(lambda: closed.append(True))  # a second press while leaving changes nothing
    dialog._leaving.setCurrentTime(dialog._leaving.duration())
    assert closed == [True]
    assert dialog.windowOpacity() == 1.0


def test_shown_accent_follows_a_change_with_no_window_open():
    dialogs.set_accent("#ffaa00")
    assert dialogs.shown_accent() == dialogs.ink_of("#ffaa00")
    dialogs.set_accent(dialogs.ACCENT)
    assert dialogs.shown_accent() == dialogs.ACCENT


def test_every_listed_action_has_an_english_name():
    from dronedesk.ui.action_titles_en import EN_TITLES

    assert all(title and not any("а" <= c.lower() <= "я" for c in title) for title in EN_TITLES.values())
    assert len(EN_TITLES) >= 100


def test_an_empty_list_offers_its_next_step():
    from PySide6.QtWidgets import QListWidget

    _app()
    view = QListWidget()
    pressed = []
    hint = dialogs.EmptyHint(view, "Empty.", ("Open library", lambda: pressed.append(1)))
    view.resize(300, 200)
    view.show()
    assert not hint.isHidden() and not hint.button.isHidden()
    hint.button.click()
    view.addItem("a song")
    assert pressed == [1] and hint.isHidden() and hint.button.isHidden()
    view.close()
