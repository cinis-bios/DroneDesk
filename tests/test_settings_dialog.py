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
