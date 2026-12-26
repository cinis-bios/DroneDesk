"""The settings window keeps what it does not change, and fits a small screen."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from dronedesk.config import Settings  # noqa: E402
from dronedesk.ui.dialogs import SettingsDialog  # noqa: E402


def settle(d, seconds=3.0):
    """The check of the local model runs on a thread: wait for its answer."""
    import time

    end = time.time() + seconds
    while d._ai_busy and time.time() < end:
        QApplication.processEvents()
        time.sleep(0.005)
    assert not d._ai_busy


def dialog(settings):
    QApplication.instance() or QApplication([])
    return SettingsDialog(settings, ["Микрофон"], "Голос загружен", lambda _m: "ready")


def test_each_animation_mode_survives_opening_and_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    for mode in ("enhanced", "full", "reduced", "off"):  # "enhanced" used to turn into "full" here
        settings = Settings()
        settings.ui.animation = mode
        d = dialog(settings)
        d.apply()
        assert settings.ui.animation == mode


def test_calendar_settings_are_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    d = dialog(settings)
    d.remind_minutes.setValue(25)
    d.ics.setText(" https://calendar.example/a.ics , C:/b.ics ")
    d.ai_remember.setChecked(False)
    d.apply()
    assert settings.calendar.remind_minutes == 25
    assert settings.calendar.ics == ["https://calendar.example/a.ics", "C:/b.ics"]
    assert settings.ai.remember_chat is False
    assert Settings.load().calendar.ics == settings.calendar.ics


def test_the_window_is_not_taller_than_the_screen(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    d = dialog(Settings())
    area = d.screen().availableGeometry()
    assert d.height() <= area.height()


def test_the_shared_style_covers_every_kind_of_control_the_windows_use():
    """Found on the screen (phase 8): a control the style did not name fell back to the grey system look inside a violet
    window (the scrolling area of the settings, the number box, the steps field, the row numbers of the tables)."""
    from pathlib import Path

    from dronedesk.ui import dialogs

    for control in ("QScrollArea", "QScrollBar", "QSpinBox", "QPlainTextEdit", "QCheckBox::indicator", "QListWidget",
                    "QTableCornerButton", "QComboBox QAbstractItemView", "QTabBar::tab", "QToolTip", ":focus", ":disabled"):
        assert control in dialogs.STYLE, control
    for name in ("check.png", "check@2x.png", "down.png", "up.png"):  # the pictures the style points at exist
        assert name.split("@")[0].split(".")[0] in dialogs.STYLE and (Path(dialogs.__file__).parent / "assets" / name).is_file(), name


def test_a_refusal_in_the_commands_editor_looks_like_one(tmp_path):
    from dronedesk.commands.custom import CustomStore
    from dronedesk.ui.dialogs import CommandsDialog

    QApplication.instance() or QApplication([])
    d = CommandsDialog(CustomStore(tmp_path / "c.json"), lambda phrase, steps, replaces: "" if steps else "Нужен хотя бы один шаг.")
    d.phrase.setText("вечер")
    d._save()
    assert d.note.property("role") == "error" and d.note.text()
    d.steps.setPlainText("громкость 10")
    d._save()
    assert d.note.property("role") == "note"
    assert d.table.verticalHeader().isHidden()


def test_windows_take_the_active_drones_colour_and_keep_the_default_otherwise():
    from dronedesk.ui import dialogs

    try:
        assert dialogs.style() == dialogs.STYLE and dialogs.ACCENT in dialogs.menu_style()
        dialogs.set_accent("#F2C230")
        ink = dialogs.ink_of("#f2c230")  # her colour, darkened until it reads on the grey windows
        assert dialogs.accent() == ink and ink != "#f2c230"
        assert ink in dialogs.style() and dialogs.ACCENT not in dialogs.style() and ink in dialogs.menu_style()
        dialogs.set_accent("yellow")  # not a colour code: ignored, never a broken style sheet
        assert dialogs.accent() == ink
    finally:
        dialogs.set_accent(dialogs.ACCENT)


def test_an_empty_list_says_so_and_stops_saying_it_when_filled():
    from PySide6.QtWidgets import QListWidget

    from dronedesk.ui.dialogs import EmptyHint

    QApplication.instance() or QApplication([])
    items = QListWidget()
    hint = EmptyHint(items, "Пока пусто.")
    assert not hint.isHidden()
    items.addItem("раз")
    assert hint.isHidden()  # by itself: nobody has to remember to call refresh()
    items.clear()
    assert not hint.isHidden()


def test_her_name_in_the_bubble_is_in_her_colour_but_meanings_keep_theirs():
    from dronedesk.ui.bubble import ACCENT, Bubble

    QApplication.instance() or QApplication([])
    bubble = Bubble()
    bubble.kind = "reply"
    assert bubble._tone() == ACCENT["reply"]  # no drone's colour known yet
    bubble.set_accent("#f2c230")
    assert bubble._tone() != ACCENT["reply"] and bubble._tone().name() == __import__("dronedesk.ui.dialogs", fromlist=["x"]).ink_of("#f2c230")
    for kind in ("error", "success", "heard", "diag"):
        bubble.kind = kind
        assert bubble._tone() == ACCENT[kind], kind


def test_settings_are_in_sections_and_every_setting_explains_itself(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    d = dialog(Settings())
    assert d.sections.count() == d.pages.count() >= 6  # Voice, Calendar and Battery are parts of other pages
    d.sections.setCurrentRow(3)
    assert d.pages.currentIndex() == 3
    assert dialog(Settings()).sections.currentRow() == 3  # the section opened last is the one opened next
    assert all(words.strip() for _page, _row, words in d._rows)


def test_the_search_leaves_only_what_matches_and_says_when_nothing_does(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    d = dialog(Settings())
    d.search.setText("Горячая")
    shown = [row for _page, row, _words in d._rows if not row.isHidden()]
    assert len(shown) >= 1 and all("горячая" in words for _p, row, words in d._rows if not row.isHidden())
    listed = [i for i in range(d.sections.count()) if not d.sections.item(i).isHidden()]
    assert listed and d.sections.currentRow() in listed and d.nothing.isHidden()
    d.search.setText("ъъъ")
    assert not d.nothing.isHidden() and all(d.sections.item(i).isHidden() for i in range(d.sections.count()))
    d.search.setText("")
    other_side = set(d._backend_rows[1])  # the agent's Cloud rows stay hidden while Local is chosen
    assert d.nothing.isHidden() and not any(row.isHidden() for p, row, _w in d._rows
                                            if p != d._look_index and row not in other_side)
    assert all(row.isHidden() for row in other_side)


def test_restoring_a_page_touches_only_that_page_and_saves_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.voice.speed, settings.media.duck_level, settings.ui.language = 1.4, 80, "en"
    d = dialog(settings)
    d.sections.setCurrentRow([i for i in range(d.sections.count()) if d.pages.widget(i).isAncestorOf(d.speed)][0])
    d.restore_page()
    assert d.speed.value() == 100 and d.media_duck_level.value() == 80
    assert settings.voice.speed == 1.4  # nothing is written until Save
    d.apply()
    assert settings.voice.speed == 1.0 and settings.media.duck_level == 80 and settings.ui.language == "en"


def test_the_model_status_says_what_to_do_and_enter_does_not_close_the_window(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QPushButton

    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    QApplication.instance() or QApplication([])
    d = SettingsDialog(Settings(), [], "ok", lambda _m: "not_installed")
    settle(d)
    assert "ollama pull granite" in d.ai_advice.text()
    assert not any(b.isDefault() or b.autoDefault() for b in d.findChildren(QPushButton))
    assert not d.media_duck_level.isEnabledTo(d) or d.media_duck.isChecked()
    d.media_duck.setChecked(False)
    assert not d.media_duck_level.isEnabledTo(d)
