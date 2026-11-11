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
