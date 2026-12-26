"""What a fresh install needs to be sure of: the readiness report, settings that survive a moved folder, the first-run
recogniser, and the setup script's list of files. Nothing here downloads or records anything."""

import importlib.util
import json
import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk import selfcheck  # noqa: E402
from dronedesk.characters import BY_ID  # noqa: E402
from dronedesk.config import Settings, repair_paths  # noqa: E402
from dronedesk.power import Power  # noqa: E402
from dronedesk.selfcheck import FAIL, OK, WARN, run_checks  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


def checks_for(settings=None, **kwargs):
    base = dict(character=BY_ID["uzi"], devices=lambda: ["Микрофон (USB)"], ai_status=lambda: "ready",
                power=Power(80, False), autostart=lambda: None)
    base.update(kwargs)
    return run_checks(settings or Settings(), **base)


def by_name(checks):
    return {c.name: c for c in checks}


# ----------------------------------------------------------------- the report

def test_a_missing_recogniser_is_an_error_with_the_way_out(tmp_path):
    settings = Settings()
    settings.stt.backend, settings.stt.qwen_model_path = "qwen", str(tmp_path / "nothing")
    check = by_name(checks_for(settings))["Распознавание речи"]
    assert check.status == FAIL and "Настроить заново" in check.fix


def test_a_missing_voice_is_an_error_and_says_what_it_does_to_her(tmp_path):
    settings = Settings()
    settings.voice.model_path = str(tmp_path / "no.onnx")
    check = by_name(checks_for(settings))["Голос"]
    assert check.status == FAIL and "Настроить заново" in check.fix


def test_a_broken_drone_voice_points_at_the_switch_that_gives_the_plain_voice_back(tmp_path):
    settings = Settings()
    settings.voice.backend = "rvc"
    settings.voice.rvc_python = str(tmp_path / "python.exe")
    piper = tmp_path / "v.onnx"
    piper.write_bytes(b"x")
    (tmp_path / "v.onnx.json").write_text("{}", encoding="utf-8")
    settings.voice.model_path = str(piper)
    check = by_name(checks_for(settings))["Голос"]
    assert check.status == FAIL and "RVC" in check.fix


def test_no_microphone_is_an_error_a_vanished_chosen_one_a_warning():
    assert by_name(checks_for(devices=lambda: []))["Микрофон"].status == FAIL
    settings = Settings()
    settings.stt.input_device = "Гарнитура"
    warn = by_name(checks_for(settings))["Микрофон"]
    assert warn.status == WARN and "Микрофон (USB)" in warn.detail

    def broken():
        raise OSError("no audio stack")

    assert by_name(checks_for(devices=broken))["Микрофон"].status == FAIL


def test_the_local_ai_is_optional_so_it_is_only_ever_a_warning():
    for state in ("not_installed", "unavailable", "unknown"):
        check = by_name(checks_for(ai_status=lambda s=state: state))["Нейросеть для разговоров"]
        assert check.status == WARN and "команды работают" in check.fix
    off = Settings()
    off.ai.enabled = False
    assert by_name(checks_for(off, ai_status=lambda: pytest.fail("must not be asked")))["Нейросеть для разговоров"].status == OK


def test_missing_pictures_are_a_warning_not_an_error(tmp_path):
    check = by_name(checks_for(data=tmp_path))["Персонаж"]
    assert check.status == WARN and "THIRD_PARTY_NOTICES.md" in check.fix
    folder = tmp_path / "avatar" / BY_ID["uzi"].avatar
    folder.mkdir(parents=True)
    (folder / "avatar.json").write_text("{}", encoding="utf-8")
    assert by_name(checks_for(data=tmp_path))["Персонаж"].status == OK


def test_the_battery_line_says_what_the_saver_will_do():
    detail = by_name(checks_for(power=Power(15, True)))["Батарея"].detail
    assert "15%" in detail and "от батареи" in detail and "20%" in detail
    assert "нет батареи" in by_name(checks_for(power=Power(None, False)))["Батарея"].detail


def test_an_autostart_entry_pointing_elsewhere_is_noticed():
    settings = Settings()
    assert "Автозапуск" not in by_name(checks_for(settings))  # not switched on: nothing to say
    settings.start_with_windows = True
    assert by_name(checks_for(settings, autostart=lambda: None))["Автозапуск"].status == WARN
    assert by_name(checks_for(settings, autostart=lambda: '"C:\\old\\pythonw.exe" "C:\\old\\start_dronedesk.pyw"'))["Автозапуск"].status == WARN
    here = str(ROOT / "start_dronedesk.pyw")
    assert by_name(checks_for(settings, autostart=lambda: f'"pythonw.exe" "{here}"'))["Автозапуск"].status == OK


def test_short_memory_is_a_warning_with_the_way_out():
    settings = Settings()
    settings.voice.backend = "xtts"
    check = by_name(checks_for(settings, available_gb=lambda: 1.0))["Память"]
    assert check.status == WARN and "RVC" in check.fix
    assert by_name(checks_for(settings, available_gb=lambda: 8.0))["Память"].status == OK


def test_the_verdict_names_what_is_wrong():
    assert selfcheck.verdict([selfcheck.Check("Голос", OK, "ok")]) == "Всё готово."
    text = selfcheck.verdict([selfcheck.Check("Голос", FAIL, "x"), selfcheck.Check("Нейросеть", WARN, "y")])
    assert text.startswith("Не готово") and "голос" in text and "нейросеть" not in text
    assert "замечания" in selfcheck.verdict([selfcheck.Check("Нейросеть", WARN, "y")])


def test_the_report_to_send_hides_the_users_folder_name():
    home = str(Path.home())
    checks = [selfcheck.Check("Папка данных", OK, home + "\\AppData\\Roaming\\NORI2")]
    assert home not in selfcheck.report(checks) and "~\\AppData" in selfcheck.report(checks)
    assert home in selfcheck.report(checks, redact=False)


def test_the_console_check_exits_nonzero_only_on_an_error(monkeypatch, capsys):
    monkeypatch.setattr(selfcheck.Settings, "load", classmethod(lambda cls: Settings()))
    monkeypatch.setattr(selfcheck, "run_checks", lambda settings: [selfcheck.Check("a", WARN, "w")])
    assert selfcheck.cli() == 0
    monkeypatch.setattr(selfcheck, "run_checks", lambda settings: [selfcheck.Check("a", FAIL, "f")])
    assert selfcheck.cli() == 1
    assert "[ОШИБКА] a: f" in capsys.readouterr().out


def test_the_window_shows_every_check_and_copies_the_same_report(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from dronedesk.ui.selfcheck_dialog import SelfCheckDialog

    checks = [selfcheck.Check("Голос", OK, "Piper"), selfcheck.Check("Микрофон", FAIL, "нет", "Подключите микрофон")]
    dialog = SelfCheckDialog(lambda: checks)
    text = dialog.rows.text()
    assert "Голос" in text and "Подключите микрофон" in text and "ОШИБКА" in text
    assert "Не готово" in dialog.verdict.text()
    dialog.copy.click()
    assert QApplication.clipboard().text() == selfcheck.report(checks)


# --------------------------------------------------------------- the settings

def moved_settings(tmp_path):
    """A settings file written by an installation in another folder."""
    old = tmp_path / "old"
    settings = Settings()
    settings.voice.model_path = str(old / "models" / "piper" / "v.onnx")
    settings.stt.qwen_model_path = str(old / "models" / "qwen")
    settings.stt.model_path = str(old / "models" / "giga")
    return settings


def test_paths_to_a_folder_that_is_gone_fall_back_to_where_this_installation_keeps_them(tmp_path):
    settings = moved_settings(tmp_path)
    defaults = Settings()
    here = {defaults.voice.model_path, defaults.stt.qwen_model_path, defaults.stt.model_path, defaults.voice.rvc_python,
            defaults.stt.english_model_path}
    changed = repair_paths(settings, exists=lambda p: p in here)
    assert sorted(changed) == ["stt.model_path", "stt.qwen_model_path", "voice.model_path"]
    assert settings.voice.model_path == defaults.voice.model_path and settings.stt.qwen_model_path == defaults.stt.qwen_model_path


def test_a_path_that_still_exists_is_never_touched(tmp_path):
    settings = moved_settings(tmp_path)
    kept = settings.voice.model_path
    assert repair_paths(settings, exists=lambda p: True) == [] and settings.voice.model_path == kept


def test_nothing_is_invented_when_the_model_is_nowhere(tmp_path):
    settings = moved_settings(tmp_path)
    kept = settings.stt.qwen_model_path
    assert repair_paths(settings, exists=lambda p: False) == [] and settings.stt.qwen_model_path == kept


def test_loading_repairs_a_moved_install(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    settings = Settings()
    settings.voice.model_path = str(tmp_path / "gone" / "v.onnx")
    (tmp_path / "settings.json").write_text(json.dumps(__import__("dataclasses").asdict(settings)), encoding="utf-8")
    loaded = Settings.load()
    default = Settings().voice.model_path
    # fixed only when the real model is on this machine (it is on the development one, not necessarily on CI)
    assert loaded.voice.model_path == (default if os.path.exists(default) else settings.voice.model_path)


def test_a_first_run_takes_the_recogniser_that_is_installed(tmp_path, monkeypatch):
    from dronedesk.speech import qwen_asr

    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(qwen_asr, "available", lambda folder: True)
    first = Settings.load()
    assert first.stt.backend == "qwen" and first.stt.qwen_language == "Russian"
    (tmp_path / "settings.json").unlink()
    monkeypatch.setattr(qwen_asr, "available", lambda folder: False)
    assert Settings.load().stt.backend == "gigaam"


def test_an_existing_settings_file_keeps_its_recogniser(tmp_path, monkeypatch):
    from dronedesk.speech import qwen_asr

    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"stt": {"backend": "gigaam"}}), encoding="utf-8")
    monkeypatch.setattr(qwen_asr, "available", lambda folder: True)
    assert Settings.load().stt.backend == "gigaam"


# ---------------------------------------------------------------- the setup

@pytest.fixture(scope="module")
def setup_models():
    spec = importlib.util.spec_from_file_location("setup_models", ROOT / "scripts" / "setup_models.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_setup_fetches_every_file_the_recogniser_needs(setup_models):
    from dronedesk.speech import qwen_asr

    assert set(qwen_asr.FILES) <= set(setup_models.QWEN_FILES)  # what available() checks for is what is downloaded
    assert not any(name.endswith(".onnx") and ".int4." not in name for name in setup_models.QWEN_FILES)  # no FP32 copies
    assert "multilingual_large_ctc.int8.onnx" in setup_models.GIGAAM_FILES


def test_setup_asks_which_recogniser_and_defaults_to_qwen(setup_models, monkeypatch):
    assert setup_models.choose_recogniser(["--stt", "gigaam"]) == "gigaam"
    assert setup_models.choose_recogniser(["--stt", "both"]) == "both"
    monkeypatch.setattr(setup_models.sys, "stdin", None)
    assert setup_models.choose_recogniser([]) == "qwen"  # nobody to ask (a script): the recommended one
    class Tty:
        def isatty(self):
            return True

    monkeypatch.setattr(setup_models.sys, "stdin", Tty())
    for typed, expected in (("", "qwen"), ("1", "qwen"), ("2", "gigaam"), ("3", "both"), ("абв", "qwen")):
        monkeypatch.setattr("builtins.input", lambda _prompt, t=typed: t)
        assert setup_models.choose_recogniser([]) == expected


def test_setup_installs_only_what_was_chosen(setup_models, monkeypatch):
    done = []
    for name in ("install_qwen", "install_gigaam", "install_voice"):
        monkeypatch.setattr(setup_models, name, lambda n=name: done.append(n))
    setup_models.main(["--stt", "gigaam"])
    assert done == ["install_gigaam", "install_voice"]
    done.clear()
    setup_models.main(["--stt", "both"])
    assert done == ["install_qwen", "install_gigaam", "install_voice"]


def test_the_quality_gate_of_prerendered_phrases():
    spec = importlib.util.spec_from_file_location("prerender_voices", ROOT / "scripts" / "prerender_voices.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.score("Таймер на 5 минут запущен.", "Таймер на 5 минут запущен.")[0]
    assert module.score("Привет! Чем помочь?", "привет чем помочь")[0]  # punctuation and case do not matter
    assert not module.score("Таймер запущен.", "Таймер запущен, Тоня.")[0]  # the stray syllable
    assert not module.score("Таймер запущен.", "Совсем другое")[0]
    assert module.score("Таймер запущен.", "Таймер запущен.") > module.score("Таймер запущен.", "Таймер запущен, Тоня.")
    lines = module.phrases_of("uzi")
    assert len(lines) == len(set(lines)) and "Таймер на 5 минут запущен." in lines


def test_the_batch_files_use_the_product_name_and_the_check_exists():
    for name in ("setup.bat", "run.bat"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "НОРИ" not in text, name
    assert "DroneDesk" in (ROOT / "setup.bat").read_text(encoding="utf-8")
