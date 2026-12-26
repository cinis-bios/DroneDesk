"""docs/IDEAS_PLAN.md items 19 and 20: the crash catcher (her voice or hearing stopped: said once, restarted quietly, given
up after repeated failures) and the readiness check's one-click fixes."""

from __future__ import annotations

import threading

import pytest

from dronedesk import health as health_module
from dronedesk import i18n, selfcheck
from dronedesk.config import Settings, SttConfig, VoiceConfig
from dronedesk.health import LIMIT, WINDOW_S, Health
from dronedesk.selfcheck import FAIL, OK, WARN, Check, run_checks


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# ---------------------------------------------------------------- 20. the decisions

def test_said_once_restarted_quietly_then_given_up():
    clock = Clock()
    h = Health(clock)
    first = h.failed("voice", "RuntimeError: boom")
    assert first.restart and "Голос сбился" in first.say
    for _ in range(LIMIT - 1):
        clock.now += 5
        again = h.failed("voice", "RuntimeError: boom")
        assert again.restart and again.say == ""  # quietly
    clock.now += 5
    last = h.failed("voice", "RuntimeError: boom")
    assert not last.restart and "Проверке готовности" in last.say and h.gave_up("voice")
    clock.now += 5
    assert h.failed("voice") == health_module.Decision(False)  # nothing more to say or do
    assert h.state("voice") == ("fail", "RuntimeError: boom")
    assert h.state("hearing") == ("ok", "")  # the other part is its own


def test_after_a_quiet_while_a_failure_is_news_again():
    clock = Clock()
    h = Health(clock)
    h.failed("hearing", "x")
    clock.now += WINDOW_S + 1
    assert h.state("hearing") == ("ok", "")
    again = h.failed("hearing", "y")
    assert again.restart and "Слух сбился" in again.say


def test_the_fix_button_forgets_and_allows_restarts():
    clock = Clock()
    h = Health(clock)
    for _ in range(LIMIT + 1):
        h.failed("hearing", "x")
    assert h.gave_up("hearing")
    h.reset("hearing")
    assert not h.gave_up("hearing") and h.state("hearing") == ("ok", "")
    assert h.failed("hearing", "x").restart


def test_english():
    i18n.set_language("en")
    try:
        h = Health(Clock())
        assert h.failed("voice", "x").say.startswith("My voice glitched")
    finally:
        i18n.set_language("ru")


# ---------------------------------------------------------------- 20. the voice outlives an error

def test_the_voice_worker_reports_an_error_and_serves_again(monkeypatch):
    from dronedesk.speech import tts

    s = tts.Speaker(VoiceConfig(backend="piper"))
    crashes, ended = [], []
    s.on_crash, s.on_end = crashes.append, ended.append
    calls = []
    done = threading.Event()

    def work():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("a broken phrase")
        done.set()  # the second time: served again, then closing
        return None

    monkeypatch.setattr(tts.time, "sleep", lambda _s: None)
    s._work = work
    worker = threading.Thread(target=s._worker, daemon=True)
    worker.start()
    assert done.wait(5)
    worker.join(5)
    assert crashes == ["RuntimeError: a broken phrase"] and ended == [False] and len(calls) == 2
    s.close()


def test_held_the_voice_shows_words_only(monkeypatch):
    from dronedesk.speech import tts

    s = tts.Speaker(VoiceConfig(backend="piper"))
    ended = []
    s.on_end = ended.append
    s.hold(True)
    assert s.held
    s._requests.put((s._generation, "Привет.", (1.0, 0.0), False))
    s._requests.put(None)
    s._work()  # returns at the None: the phrase was skipped, nothing waited for a model
    assert ended == [False]
    s.hold(False)
    assert not s.held
    s.close()


# ---------------------------------------------------------------- 20. hearing reports a crash and lets go of its models

def test_a_hearing_crash_is_reported_once_and_released(monkeypatch):
    from dronedesk.speech import stt

    li = stt.Listener(SttConfig(), lambda _t: None, lambda *a: None, lambda _l: None, lambda _m: None)
    crashes = []
    li.on_crash = crashes.append

    def boom():
        raise OSError("the device went away")

    li._run = boom
    li.run()
    assert crashes == ["OSError: the device went away"] and li._stop.is_set()


def test_a_listener_shut_down_on_purpose_is_no_crash(monkeypatch):
    from dronedesk.speech import stt

    li = stt.Listener(SttConfig(), lambda _t: None, lambda *a: None, lambda _l: None, lambda _m: None)
    crashes = []
    li.on_crash = crashes.append
    li.shutdown()

    def boom():
        raise OSError("closing")

    li._run = boom
    li.run()
    assert crashes == []


# ---------------------------------------------------------------- 19. the checks carry their one-click fix

def _checks(**kw):
    from dronedesk.power import Power

    base = dict(character=None, devices=lambda: ["USB mic"], ai_status=lambda: "ready", power=Power(None, False),
                autostart=lambda: None, available_gb=lambda: 8.0)
    base.update(kw)
    return run_checks(kw.pop("settings", None) or Settings(), **base)


def _named(checks, name):
    return next(c for c in checks if c.name == name)


def test_no_microphone_opens_the_windows_page():
    assert _named(_checks(devices=lambda: []), "Микрофон").action == "mic_privacy"


def test_a_missing_chosen_microphone_offers_the_default():
    settings = Settings()
    settings.stt.input_device = "Old headset"
    check = _named(run_checks(settings, character=None, devices=lambda: ["USB mic"], ai_status=lambda: "ready",
                              power=None, autostart=lambda: None, available_gb=lambda: 8.0), "Микрофон")
    assert check.status == WARN and check.action == "mic_default"


@pytest.mark.parametrize("installed, action", [(True, "ollama_start"), (False, "ollama_download")])
def test_ollama_not_running(monkeypatch, installed, action):
    monkeypatch.setattr(selfcheck, "ollama_program", lambda: "C:/Ollama/ollama app.exe" if installed else "")
    settings = Settings()
    settings.ai.enabled = True
    check = _named(run_checks(settings, character=None, devices=lambda: ["m"], ai_status=lambda: "unavailable",
                              power=None, autostart=lambda: None, available_gb=lambda: 8.0), "Нейросеть для разговоров")
    assert check.action == action


def test_a_missing_ollama_model_is_pulled_in_a_window_the_user_sees(monkeypatch):
    launched = []
    monkeypatch.setattr(selfcheck, "launch", lambda args, console: launched.append((args, console)))
    monkeypatch.setattr(selfcheck, "ollama_program", lambda: "C:/Ollama/ollama app.exe")
    settings = Settings()
    settings.ai.enabled, settings.ai.model = True, "granite3.3:2b"
    check = _named(run_checks(settings, character=None, devices=lambda: ["m"], ai_status=lambda: "not_installed",
                              power=None, autostart=lambda: None, available_gb=lambda: 8.0), "Нейросеть для разговоров")
    assert check.action == "ollama_pull"
    said = selfcheck.run_fix("ollama_pull", settings)
    from pathlib import Path

    assert launched == [(["cmd", "/k", str(Path("C:/Ollama/ollama.exe")), "pull", "granite3.3:2b"], True)]  # a visible console
    assert "granite3.3:2b" in said


def test_a_strange_model_name_is_never_given_to_a_console(monkeypatch):
    launched = []
    monkeypatch.setattr(selfcheck, "launch", lambda args, console: launched.append(args))
    monkeypatch.setattr(selfcheck, "ollama_program", lambda: "C:/Ollama/ollama.exe")
    settings = Settings()
    settings.ai.model = "qwen & calc"
    assert "Не получилось" in selfcheck.run_fix("ollama_pull", settings) and launched == []


def test_start_and_pages(monkeypatch):
    launched, opened = [], []
    monkeypatch.setattr(selfcheck, "launch", lambda args, console: launched.append((args, console)))
    monkeypatch.setattr(selfcheck, "open_target", opened.append)
    monkeypatch.setattr(selfcheck, "ollama_program", lambda: "C:/Ollama/ollama app.exe")
    assert "Запускаю Ollama" in selfcheck.run_fix("ollama_start", Settings())
    assert launched == [(["C:/Ollama/ollama app.exe"], False)]
    selfcheck.run_fix("mic_privacy", Settings())
    selfcheck.run_fix("ollama_download", Settings())
    assert opened == ["ms-settings:privacy-microphone", selfcheck.OLLAMA_PAGE]


def test_voice_and_hearing_at_work_rows():
    clock = Clock()
    h = Health(clock)
    rows = {c.name: c for c in _checks(health=h)}
    assert rows["Сбои голоса"].status == OK and rows["Сбои слуха"].status == OK
    h.failed("voice", "RuntimeError: x")
    for _ in range(LIMIT + 1):
        h.failed("hearing", "OSError: y")
    rows = {c.name: c for c in _checks(health=h)}
    assert rows["Сбои голоса"].status == WARN and rows["Сбои голоса"].action == "restart_voice"
    assert rows["Сбои слуха"].status == FAIL and rows["Сбои слуха"].action == "restart_hearing"


def test_english_keeps_the_action():
    check = selfcheck.english(Check("Микрофон", FAIL, "ни одного микрофона не найдено", "", "mic_privacy"))
    assert check.name == "Microphone" and check.action == "mic_privacy"


# ---------------------------------------------------------------- 19. the window

def test_the_window_has_a_button_for_each_fixable_problem(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from dronedesk.ui import selfcheck_dialog
    from dronedesk.ui.selfcheck_dialog import SelfCheckDialog

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(selfcheck_dialog, "AGAIN_MS", 0)
    asked = []
    checks = [Check("Микрофон", FAIL, "ни одного микрофона не найдено", "", "mic_privacy"),
              Check("Сбои голоса", WARN, "сбоил", "", "restart_voice"),
              Check("Память", OK, "свободно 8 ГБ", "", "")]
    d = SelfCheckDialog(lambda: checks, fix=lambda action: asked.append(action) or "Готово.")
    try:
        assert set(d.buttons) == {"mic_privacy", "restart_voice"}
        assert d.buttons["mic_privacy"].text() == "Открыть настройки микрофона"
        d.buttons["restart_voice"].click()
        assert asked == ["restart_voice"] and d.result.text() == "Готово." and not d.result.isHidden()
        assert "Память" in d.text()
    finally:
        d.close()


def test_without_the_app_only_the_simple_fixes_have_buttons():
    from PySide6.QtWidgets import QApplication

    from dronedesk.ui.selfcheck_dialog import SelfCheckDialog

    QApplication.instance() or QApplication([])
    checks = [Check("Микрофон", FAIL, "нет", "", "mic_privacy"), Check("Сбои слуха", FAIL, "стоп", "", "restart_hearing")]
    d = SelfCheckDialog(lambda: checks, settings=Settings())
    try:
        assert set(d.buttons) == {"mic_privacy"}
    finally:
        d.close()


# ---------------------------------------------------------------- 20. the app: one place decides, restarts, tells

def test_the_app_says_it_once_restarts_and_gives_up(dronedesk, monkeypatch):  # noqa: F811
    from test_app_wiring import pump

    bubbles, restarted = [], []
    monkeypatch.setattr(dronedesk, "_on_bubble", lambda text, kind="": bubbles.append(text))
    monkeypatch.setattr(dronedesk, "_restart_part", lambda part: restarted.append(part) or "")
    for _ in range(LIMIT + 2):
        dronedesk.bridge.part_failed.emit("hearing", "OSError: gone")
        pump(0.05)
    assert restarted == ["hearing"] * LIMIT
    assert len(bubbles) == 2 and "Слух сбился" in bubbles[0] and "Проверке готовности" in bubbles[1]


def test_the_fix_button_restarts_a_part_given_up(dronedesk, monkeypatch):  # noqa: F811
    restarted = []
    monkeypatch.setattr(dronedesk, "_restart_part", lambda part: restarted.append(part) or "ok")
    for _ in range(LIMIT + 1):
        dronedesk.health.failed("voice", "x")
    assert dronedesk.health.gave_up("voice")
    assert dronedesk.fix("restart_voice") == "ok"
    assert restarted == ["voice"] and not dronedesk.health.gave_up("voice")


def test_the_default_microphone_fix_saves_it(dronedesk, monkeypatch):  # noqa: F811
    dronedesk.settings.stt.input_device = "Old headset"
    monkeypatch.setattr(dronedesk, "_restart_part", lambda part: "")
    said = dronedesk.fix("mic_default")
    assert dronedesk.settings.stt.input_device == "" and "по умолчанию" in said


from test_app_wiring import dronedesk  # noqa: E402,F401  (fixture)
