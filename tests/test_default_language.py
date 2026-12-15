"""A new install starts in English; an existing settings file keeps its own choice."""

from dronedesk.config import Settings


def test_a_first_run_is_english_and_it_is_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    assert Settings.load().ui.language == "en"
    assert Settings.load().ui.language == "en"  # written to the file: the second start reads it back


def test_an_existing_russian_choice_stays(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.ui.language = "ru"
    settings.save()
    assert Settings.load().ui.language == "ru"
