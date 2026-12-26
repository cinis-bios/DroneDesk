"""docs/IDEAS_PLAN.md Phase 2, daily usefulness: routines (item 4), focus mode (5), the clipboard helper (6), the file
finder by description (7)."""

from __future__ import annotations

import datetime as dt
import json
import os
import time

import pytest

from dronedesk import i18n
from dronedesk.commands.engine import Call, Engine
from dronedesk.focus import STALE_S, Focus
from dronedesk.productivity.summarize import SummaryError, target_language, translate
from dronedesk.tools.productivity_tools import period_bounds
from test_assistant import Resolver
from test_productivity_acceptance import answer, say, world  # noqa: F401 - the fixture


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


# ---------------------------------------------------------------- 5. focus mode

def test_focus_starts_ends_and_survives_a_restart(tmp_path):
    clock = Clock()
    path = tmp_path / "focus.json"
    focus = Focus(path, clock)
    session = focus.start(50)
    assert focus.active() and focus.left_min() == 50 and session.break_at == 0.0
    clock.now += 20 * 60
    again = Focus(path, clock)  # the program restarted
    assert again.active() and again.left_min() == 30
    clock.now += 31 * 60
    assert again.due() == "end" and not again.active() and not path.exists()
    assert again.due() == ""


def test_a_long_focus_gets_a_break_halfway_once(tmp_path):
    clock = Clock()
    focus = Focus(tmp_path / "focus.json", clock)
    focus.start(120)
    clock.now += 59 * 60
    assert focus.due() == ""
    clock.now += 2 * 60
    assert focus.due() == "break"
    assert focus.due() == ""
    assert Focus(tmp_path / "focus.json", clock).session.break_said  # not said again after a restart


def test_a_long_ended_focus_closes_quietly_on_start(tmp_path):
    clock = Clock()
    Focus(tmp_path / "focus.json", clock).start(30)
    clock.now += 30 * 60 + STALE_S + 1
    assert Focus(tmp_path / "focus.json", clock).session is None


def test_minutes_are_kept_in_bounds_and_a_broken_file_is_ignored(tmp_path):
    focus = Focus(tmp_path / "focus.json", Clock())
    assert focus.start(1).minutes == 5 and focus.start(10_000).minutes == 240
    (tmp_path / "focus.json").write_text("{broken", encoding="utf-8")
    assert Focus(tmp_path / "focus.json", Clock()).session is None


def test_distractions_are_named_once_per_session(tmp_path):
    clock = Clock()
    focus = Focus(tmp_path / "focus.json", clock)
    names = ["YouTube", "Steam", "x"]
    assert focus.distraction("YouTube - Google Chrome", names) == ""  # no session
    focus.start(50)
    assert focus.distraction("Котики — YouTube - Google Chrome", names) == "YouTube"
    assert focus.distraction("Ещё котики — YouTube", names) == ""
    assert focus.distraction("Steam", names) == "Steam"
    assert focus.distraction("x", names) == ""  # too short to mean anything


@pytest.mark.parametrize("phrase, params", [
    ("фокус на 50 минут", {"minutes": 50}),
    ("включи режим фокуса на час", {"minutes": 60}),
    ("режим фокуса на два часа", {"minutes": 120}),
    ("фокус", {}),
])
def test_focus_commands(phrase, params):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "focus.start" and outcome.params == params


def test_focus_stop_and_status_commands_and_english():
    from dronedesk.commands import english

    e = Engine(Resolver())
    assert e.match("выключи фокус").tool == "focus.stop"
    assert e.match("сколько осталось фокуса").tool == "focus.status"
    assert english.to_russian("focus for 50 minutes") == "фокус на 50 минут"
    assert english.to_russian("stop focus mode") == "выключи фокус"
    assert english.to_russian("how much focus time is left") == "сколько осталось фокуса"


def test_focus_end_to_end_mutes_remarks_and_announces(world):
    w = world
    reply = say(w, "n", "фокус на 50 минут")
    assert reply.startswith("Фокус на 50 минут") and w.registry.focus.active()
    assert w.assistant._focused()
    w.assistant._next_idle = 0.0
    w.settings.ui.idle_remarks = True
    before = list(w.ui.bubbles)
    w.assistant._maybe_idle_remark(w.clock.now + 10_000)
    assert w.ui.bubbles == before  # in focus: no remark of her own
    status = say(w, "n", "сколько осталось фокуса")
    assert status.startswith("До конца фокуса")
    w.registry.focus.clock = lambda: time.time() + 3600  # the end has come
    w.speaker.said.clear()
    w.assistant.tick()
    assert any("Фокус закончен" in s for s in w.speaker.said)  # said aloud, like a timer
    assert not w.registry.focus.active()


def test_focus_names_a_distraction_once(world, monkeypatch):
    from dronedesk.tools import winapi

    w = world
    w.settings.focus.distractions = ["YouTube"]
    say(w, "n", "фокус на 50 минут")
    monkeypatch.setattr(winapi, "front_window", lambda: 42)
    monkeypatch.setattr(winapi, "title", lambda hwnd: "Котики — YouTube — Chrome")
    w.assistant._next_distraction_check = 0.0
    w.assistant.tick()
    said = [t for _k, t in w.ui.bubbles if "YouTube" in t]
    assert len(said) == 1 and "До конца фокуса" in said[0]
    w.assistant._next_distraction_check = 0.0
    w.assistant.tick()
    assert len([t for _k, t in w.ui.bubbles if "YouTube" in t]) == 1


def test_focus_results_in_english():
    from dronedesk.i18n_en import translate_sentence as t

    assert t("Фокус на 50 минут. Молчу и не отвлекаю.") == "Focus for 50 minutes. I'll keep quiet."
    assert t("Фокус на 120 минут. Молчу и не отвлекаю. Перерыв через 60 минут.").endswith("A break in 60 minutes.")
    assert t("До конца фокуса 23 минуты.") == "23 min of focus left."


# ---------------------------------------------------------------- 4. routines

def test_a_routine_may_switch_quiet_mode_and_focus(world):
    w = world
    w.engine.custom = w.assistant.engine.custom = _store(w, tmp=w.tmp_path)
    reason = w.engine.check_custom("время учёбы", ["тихий режим", "фокус на 50 минут"])
    assert reason == ""
    w.engine.custom.save("время учёбы", ["тихий режим", "фокус на 50 минут"])
    w.settings.voice.quiet = False
    say(w, "n", "время учёбы")
    assert w.settings.voice.quiet is True
    assert w.registry.focus.active()
    assert ("focus.start", {"minutes": 50}) in w.ran


def test_a_routine_still_refuses_sleep_and_confirmed_steps(world):
    w = world
    w.engine.custom = _store(w, tmp=w.tmp_path)
    assert w.engine.check_custom("спокойной ночи", ["спи"]) != ""
    assert w.engine.check_custom("выключайся", ["выключи компьютер"]) != ""


def _store(w, tmp):
    from dronedesk.commands.custom import CustomStore

    return CustomStore(tmp / "commands.json")


# ---------------------------------------------------------------- 6. the clipboard helper

def test_target_language():
    assert target_language("Привет, как дела?") == "en"
    assert target_language("Hello there, how are you?") == "ru"


def test_translate_sends_only_text_and_reads_the_answer():
    seen = {}

    def post(url, body, timeout):
        seen.update(json.loads(body))
        return json.dumps({"response": "Hello, world."}).encode()

    text, cut = translate("Привет, мир.", post=post)
    assert text == "Hello, world." and not cut
    assert "английский" in seen["system"] and seen["stream"] is False
    long_text, cut = translate("слово " * 400, post=post)
    assert cut


def test_translate_refuses_a_tool_shaped_answer():
    with pytest.raises(SummaryError):
        translate("Привет", post=lambda *a: json.dumps({"response": '{"tool": "send"}'}).encode())


def test_clipboard_summary_and_translation_end_to_end(world):
    w = world
    w.services.clipboard = lambda: "Квартальный отчёт: продажи выросли на 12 процентов, план выполнен."
    w.services.translator = lambda text, to="", **kw: ("Quarterly report: sales grew 12 percent.", False)
    reply = say(w, "n", "перескажи что я скопировал")
    assert "план выполнен" in reply and w.ran[0][0] == "clipboard.summarize"
    reply = say(w, "n", "переведи что я скопировал")
    assert reply.startswith("Перевод: Quarterly report") and w.ran[0][0] == "clipboard.translate"
    assert w.ai.calls == []


def test_an_empty_clipboard_is_said(world):
    w = world
    w.services.clipboard = lambda: "   "
    assert say(w, "n", "переведи что я скопировал").startswith("В буфере нет текста.")  # N may add a line of his own


def test_the_translation_offers_a_copy_chip(world):
    from dronedesk.tools.base import Result

    w = world
    chips = w.assistant._chips_for(Result.done("Перевод: Hello.", data={"text": "Hello."}), "clipboard.translate")
    assert chips == [{"label": "Скопировать перевод", "call": {"tool": "clipboard.write", "params": {"text": "Hello."}}}]


@pytest.mark.parametrize("phrase, tool, params", [
    ("перескажи что я скопировал", "clipboard.summarize", {}),
    ("перескажи буфер обмена", "clipboard.summarize", {}),
    ("переведи что я скопировал", "clipboard.translate", {}),
    ("переведи буфер обмена на английский", "clipboard.translate", {"to": "en"}),
    ("переведи скопированный текст на русский", "clipboard.translate", {"to": "ru"}),
])
def test_clipboard_commands(phrase, tool, params):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == tool and outcome.params == params


def test_clipboard_english():
    from dronedesk.commands import english

    assert english.to_russian("summarize what I copied") == "перескажи что я скопировал"
    assert english.to_russian("translate the clipboard into english") == "переведи что я скопировал на английский"


# ---------------------------------------------------------------- 7. the file finder by description

def test_period_bounds():
    now = dt.datetime(2026, 12, 24, 15, 0)  # a Thursday
    start, end = period_bounds("last_week", now)
    assert dt.datetime.fromtimestamp(start) == dt.datetime(2026, 12, 14) and dt.datetime.fromtimestamp(end) == dt.datetime(2026, 12, 21)
    start, end = period_bounds("yesterday", now)
    assert dt.datetime.fromtimestamp(start) == dt.datetime(2026, 12, 23) and dt.datetime.fromtimestamp(end) == dt.datetime(2026, 12, 24)
    start, end = period_bounds("last_month", now)
    assert dt.datetime.fromtimestamp(start) == dt.datetime(2026, 11, 1) and dt.datetime.fromtimestamp(end) == dt.datetime(2026, 12, 1)
    assert period_bounds("", now) == (None, None)


@pytest.mark.parametrize("phrase, params", [
    ("найди презентацию с прошлой недели про дроны",
     {"words": "дроны", "types": [".ppt", ".pptx"], "period": "last_week", "newest": True}),
    ("найди вчерашний pdf", {"types": [".pdf"], "period": "yesterday"}),
    ("найди отчёт за этот месяц", None),
])
def test_finder_commands(phrase, params):
    outcome = Engine(Resolver()).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == "files.find"
    if params is not None:
        assert outcome.params == params
    else:
        assert outcome.params["period"] == "this_month"


def test_finder_english():
    from dronedesk.commands import english

    ru = english.to_russian("find the presentation from last week about drones")
    outcome = Engine(Resolver()).match(ru)
    assert outcome.params == {"words": "drones", "types": [".ppt", ".pptx"], "period": "last_week", "newest": True}
    assert english.to_russian("show it in the folder") == "покажи в папке"


def test_find_by_period_and_show_in_the_folder(world):
    w = world
    now = dt.datetime.now()
    monday = (now - dt.timedelta(days=now.weekday())).replace(hour=12, minute=0, second=0, microsecond=0)
    last_week = (monday - dt.timedelta(days=3)).timestamp()
    old = (monday - dt.timedelta(days=40)).timestamp()
    for name, when in (("дроны_питч.pptx", last_week), ("дроны_старое.pptx", old), ("кошки.pptx", last_week)):
        path = w.roots["documents"] / name
        path.write_bytes(b"PK")
        os.utime(path, (when, when))
    revealed = []
    w.bundle.files.revealer = revealed.append
    reply = say(w, "n", "найди презентацию с прошлой недели про дроны")
    assert "дроны_питч.pptx" in reply
    assert w.ran[0] == ("files.find", {"words": "дроны", "types": [".ppt", ".pptx"], "period": "last_week", "newest": True})
    chips = w.assistant._chips_for(w.registry.execute("files.find", {"words": "дроны", "period": "last_week", "newest": True}),
                                   "files.find")
    assert [c["label"] for c in chips] == ["Открыть", "Показать в папке"]
    reply = say(w, "n", "покажи его в папке")
    assert reply.startswith("Показываю дроны_питч.pptx в папке") and revealed == [str(w.roots["documents"] / "дроны_питч.pptx")]


def test_nothing_from_that_time_is_said_plainly(world):
    w = world
    reply = say(w, "n", "найди вчерашний pdf")
    assert "подходящих файлов за вчера." in reply  # N speaks of himself as a boy and may add a line


def test_reveal_refuses_outside_the_allowed_folders(world, tmp_path):
    w = world
    outside = tmp_path.parent / "elsewhere.txt"
    outside.write_text("x", encoding="utf-8")
    w.bundle.files.revealer = lambda p: (_ for _ in ()).throw(AssertionError("must not open"))
    result = w.registry.execute("files.reveal", {"path": str(outside)})
    assert not result.ok
