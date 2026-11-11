"""The settings window keeps what it does not change, and fits a small screen."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from nori.config import Settings  # noqa: E402
from nori.ui.dialogs import SettingsDialog  # noqa: E402


def dialog(settings):
    QApplication.instance() or QApplication([])
    return SettingsDialog(settings, ["Микрофон"], "Голос загружен", lambda _m: "ready")


def test_each_animation_mode_survives_opening_and_saving(tmp_path, monkeypatch):
    monkeypatch.setenv("NORI_DATA_DIR", str(tmp_path))
    for mode in ("enhanced", "full", "reduced", "off"):  # "enhanced" used to turn into "full" here
        settings = Settings()
        settings.ui.animation = mode
        d = dialog(settings)
        d.apply()
        assert settings.ui.animation == mode


def test_calendar_settings_are_saved(tmp_path, monkeypatch):
    monkeypatch.setenv("NORI_DATA_DIR", str(tmp_path))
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
    monkeypatch.setenv("NORI_DATA_DIR", str(tmp_path))
    d = dialog(Settings())
    area = d.screen().availableGeometry()
    assert d.height() <= area.height()


def test_the_shared_style_covers_every_kind_of_control_the_windows_use():
    """Found on the screen (phase 8): a control the style did not name fell back to the grey system look inside a violet
    window (the scrolling area of the settings, the number box, the steps field, the row numbers of the tables)."""
    from pathlib import Path

    from nori.ui import dialogs

    for control in ("QScrollArea", "QScrollBar", "QSpinBox", "QPlainTextEdit", "QCheckBox::indicator", "QListWidget",
                    "QTableCornerButton", "QComboBox QAbstractItemView", "QTabBar::tab", "QToolTip", ":focus", ":disabled"):
        assert control in dialogs.STYLE, control
    for name in ("check.png", "check@2x.png", "down.png", "up.png"):  # the pictures the style points at exist
        assert name.split("@")[0].split(".")[0] in dialogs.STYLE and (Path(dialogs.__file__).parent / "assets" / name).is_file(), name


def test_a_refusal_in_the_commands_editor_looks_like_one(tmp_path):
    from nori.commands.custom import CustomStore
    from nori.ui.dialogs import CommandsDialog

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
    from nori.ui import dialogs

    try:
        assert dialogs.style() == dialogs.STYLE and dialogs.ACCENT in dialogs.menu_style()
        dialogs.set_accent("#F2C230")
        assert dialogs.accent() == "#f2c230"
        assert "#f2c230" in dialogs.style() and dialogs.ACCENT not in dialogs.style() and "#f2c230" in dialogs.menu_style()
        dialogs.set_accent("yellow")  # not a colour code: ignored, never a broken style sheet
        assert dialogs.accent() == "#f2c230"
    finally:
        dialogs.set_accent(dialogs.ACCENT)


def test_an_empty_list_says_so_and_stops_saying_it_when_filled():
    from PySide6.QtWidgets import QListWidget

    from nori.ui.dialogs import EmptyHint

    QApplication.instance() or QApplication([])
    items = QListWidget()
    hint = EmptyHint(items, "Пока пусто.")
    assert not hint.isHidden()
    items.addItem("раз")
    assert hint.isHidden()  # by itself: nobody has to remember to call refresh()
    items.clear()
    assert not hint.isHidden()


def test_her_name_in_the_bubble_is_in_her_colour_but_meanings_keep_theirs():
    from nori.ui.bubble import ACCENT, Bubble

    QApplication.instance() or QApplication([])
    bubble = Bubble()
    bubble.kind = "reply"
    assert bubble._tone() == ACCENT["reply"]  # no drone's colour known yet
    bubble.set_accent("#f2c230")
    assert bubble._tone() != ACCENT["reply"] and bubble._tone().red() > 200
    for kind in ("error", "success", "heard", "diag"):
        bubble.kind = kind
        assert bubble._tone() == ACCENT[kind], kind
