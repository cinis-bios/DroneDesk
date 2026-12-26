"""docs/V3_PLAN.md F4: watches and repeats. Fake folders (a dict per path), a fake clock, no thread, no real disk except
watches.json in tmp_path. The assistant parts run in the acceptance world of test_productivity_acceptance.py."""

from __future__ import annotations

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk import i18n  # noqa: E402
from dronedesk.commands import english  # noqa: E402
from dronedesk.commands.outcomes import Call, Reply  # noqa: E402
from dronedesk.watches import MAX_WATCHES, Watches, every_words, interval_seconds  # noqa: E402

from test_productivity_acceptance import answer, world  # noqa: E402,F401
from test_productivity_acceptance import say as say_now  # noqa: E402

DOWNLOADS = "C:/Users/x/Downloads"


class Disk:
    """Folders as dicts: path -> {name: size}."""

    def __init__(self):
        self.folders = {DOWNLOADS: {"old.zip": 10}, "C:/Users/x/Desktop": {}, "D:/work": {"a.txt": 1}}
        self.looks = 0

    def scan(self, folder):
        self.looks += 1
        if folder not in self.folders:
            raise OSError("no such folder")
        return dict(self.folders[folder])

    def known(self, key):
        return {"downloads": DOWNLOADS, "desktop": "C:/Users/x/Desktop"}.get(key)


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


def book(tmp_path, disk=None, clock=None, known=None, **kw):
    disk = disk or Disk()
    return Watches(tmp_path / "watches.json", clock or Clock(), scan=disk.scan, known=known or disk.known,
                   exists=lambda path: path in disk.folders, what=lambda tool: {"system.screenshot": "сделать снимок экрана"}.get(tool, ""),
                   **kw), disk


# ---------------------------------------------------------------------- the folder watches

def test_a_new_file_is_told_once_it_holds_still(tmp_path):
    w, disk = book(tmp_path)
    ok, words = w.add({"kind": "new_file", "where": "загрузках"})
    assert ok and words == "Хорошо, скажу, когда в папке «Загрузки» появится новый файл."
    disk.folders[DOWNLOADS]["report.pdf"] = 100
    w.look()
    assert w.pop_seen() == []  # seen once: it may still be copying
    w.look()
    assert w.pop_seen() == ["Новый файл в папке «Загрузки»: «report.pdf»."]
    assert w.items == []  # "tell me when" ends once told


def test_a_growing_file_waits_and_old_files_never_count(tmp_path):
    w, disk = book(tmp_path)
    w.add({"kind": "folder", "where": "загрузки"})
    disk.folders[DOWNLOADS]["big.iso"] = 100
    w.look()
    disk.folders[DOWNLOADS]["big.iso"] = 200  # still growing
    w.look()
    assert w.pop_seen() == []
    w.look()
    assert w.pop_seen() == ["Новый файл в папке «Загрузки»: «big.iso»."]
    w.look()
    assert w.pop_seen() == [] and len(w.items) == 1  # "следи за папкой" keeps going; each file told once


def test_several_files_at_once_are_one_sentence(tmp_path):
    w, disk = book(tmp_path)
    w.add({"kind": "folder", "where": "загрузки"})
    for name in ("c.txt", "a.txt", "b.txt"):
        disk.folders[DOWNLOADS][name] = 1
    w.look()
    w.look()
    assert w.pop_seen() == ["В папке «Загрузки» 3 новых файла, первый — «a.txt»."]


def test_a_download_is_told_when_it_finishes_not_while_partial(tmp_path):
    w, disk = book(tmp_path)
    ok, words = w.add({"kind": "download"})
    assert ok and words == "Хорошо, скажу, когда закончится загрузка."
    disk.folders[DOWNLOADS]["setup.exe.crdownload"] = 50
    w.look()
    w.look()
    assert w.pop_seen() == []
    del disk.folders[DOWNLOADS]["setup.exe.crdownload"]
    disk.folders[DOWNLOADS]["setup.exe"] = 90
    w.look()
    w.look()
    assert w.pop_seen() == ["Загрузка закончилась: «setup.exe»."]
    assert w.items == []


def test_hidden_and_office_temp_files_are_ignored():
    from dronedesk.watches import IGNORED

    assert IGNORED.match("~$report.docx") and IGNORED.match("desktop.ini") and IGNORED.match(".hidden")
    assert not IGNORED.match("report.docx")


def test_unknown_or_missing_folders_are_refused(tmp_path):
    w, _disk = book(tmp_path)
    assert w.add({"kind": "folder", "where": "собой"}) == (False, "Не знаю папку «собой».")
    w2, disk2 = book(tmp_path / "x", known=lambda key: "C:/nowhere")
    assert w2.add({"kind": "folder", "where": "загрузки"}) == (False, "Папки «Загрузки» нет на этом компьютере.")


def test_a_named_folder_of_the_user(tmp_path):
    w, _disk = book(tmp_path, resolve=lambda words: ("D:/work", "Работа") if words == "работа" else None)
    ok, words = w.add({"kind": "folder", "where": "папку работа"})
    assert ok and "«Работа»" in words


def test_the_same_watch_twice_and_the_limit(tmp_path):
    w, _disk = book(tmp_path)
    assert w.add({"kind": "folder", "where": "загрузки"})[0]
    assert w.add({"kind": "folder", "where": "загрузок"}) == (False, "За этим я уже слежу.")
    for n in range(MAX_WATCHES - 1):
        assert w.add({"kind": "remind", "every": 60 * (n + 2), "what": f"дело {n}"})[0]
    ok, words = w.add({"kind": "remind", "every": 600, "what": "ещё"})
    assert not ok and "десяти" in words


def test_a_folder_that_vanishes_for_a_moment_is_looked_at_again(tmp_path):
    w, disk = book(tmp_path)
    w.add({"kind": "folder", "where": "загрузки"})
    saved = disk.folders.pop(DOWNLOADS)
    w.look()
    disk.folders[DOWNLOADS] = saved
    saved["new.txt"] = 3
    w.look()
    w.look()
    assert w.pop_seen() == ["Новый файл в папке «Загрузки»: «new.txt»."]


def test_a_one_shot_watch_gives_up_after_half_a_day(tmp_path):
    clock = Clock()
    w, _disk = book(tmp_path, clock=clock)
    w.add({"kind": "download"})
    clock.now += 13 * 3600
    w.look()
    assert w.items == [] and w.pop_seen() == []


# ---------------------------------------------------------------------- repeats

def test_repeats_come_round_and_a_missed_one_runs_once(tmp_path):
    clock = Clock()
    w, _disk = book(tmp_path, clock=clock)
    ok, words = w.add({"kind": "repeat", "every": 600, "tool": "system.screenshot", "params": {}})
    assert ok and words == "Хорошо, каждые 10 минут буду делать это: сделать снимок экрана."
    assert w.due() == []
    clock.now += 600
    assert [x.tool for x in w.due()] == ["system.screenshot"]
    assert w.due() == []
    clock.now += 5 * 3600  # the PC slept through thirty of them
    assert len(w.due()) == 1 and w.due() == []


def test_too_often_is_refused(tmp_path):
    w, _disk = book(tmp_path)
    assert w.add({"kind": "remind", "every": 30, "what": "вода"}) == (False, "Чаще раза в минуту не повторяю.")


def test_watches_are_kept_in_the_file_and_rebaselined(tmp_path):
    clock = Clock()
    w, disk = book(tmp_path, clock=clock)
    w.add({"kind": "folder", "where": "загрузки"})
    w.add({"kind": "remind", "every": 1800, "what": "попить воды"})
    saved = json.loads((tmp_path / "watches.json").read_text(encoding="utf-8"))
    assert [x["kind"] for x in saved["watches"]] == ["folder", "remind"]
    disk.folders[DOWNLOADS]["while_off.txt"] = 5  # came while DroneDesk was off: not announced after the restart
    again = Watches(tmp_path / "watches.json", clock, scan=disk.scan, known=disk.known, exists=lambda p: True)
    assert [x.kind for x in again.items] == ["folder", "remind"]
    again.look()
    again.look()
    assert again.pop_seen() == []


def test_a_broken_file_starts_empty(tmp_path):
    (tmp_path / "watches.json").write_text("{not json", encoding="utf-8")
    w, _disk = book(tmp_path)
    assert w.items == []


def test_describe_and_stop(tmp_path):
    w, _disk = book(tmp_path)
    assert w.describe() == "Сейчас я ни за чем не слежу и ничего не повторяю."
    w.add({"kind": "folder", "where": "загрузки"})
    w.add({"kind": "remind", "every": 1800, "what": "попить воды"})
    assert w.describe() == ("Сейчас я слежу за папкой «Загрузки» и каждые полчаса напоминаю: попить воды. "
                            "Остановить: «перестань следить».")
    assert w.stop("воду") == (False, "За «воду» я не слежу.")
    assert w.stop("загрузками") == (True, "Готово, больше не слежу за папкой «Загрузки».")
    assert w.stop("") == (True, "Готово, больше не напоминаю: попить воды.")
    assert w.items == []
    assert w.stop("") == (False, "Я и так ни за чем не слежу.")


@pytest.mark.parametrize("seconds, words", [(60, "каждую минуту"), (120, "каждые 2 минуты"), (600, "каждые 10 минут"),
                                            (1800, "каждые полчаса"), (3600, "каждый час"), (7200, "каждые 2 часа"),
                                            (1260, "каждые 21 минуту")])
def test_every_words(seconds, words):
    assert every_words(seconds) == words


@pytest.mark.parametrize("words, seconds", [("10 минут", 600), ("полчаса", 1800), ("час", 3600), ("минуту", 60),
                                            ("2 часа", 7200), ("пять минут", 300), ("half an hour", 1800)])
def test_interval_seconds(words, seconds):
    assert interval_seconds(words) == seconds


def test_english_words(tmp_path):
    i18n.set_language("en", "auto")
    w, disk = book(tmp_path)
    assert w.add({"kind": "new_file", "where": "downloads"}) == (True, "Okay, I'll tell you when a new file appears in “Downloads”.")
    disk.folders[DOWNLOADS]["x.pdf"] = 1
    w.look()
    w.look()
    assert w.pop_seen() == ["A new file in “Downloads”: “x.pdf”."]
    assert every_words(600) == "every 10 minutes"


# ---------------------------------------------------------------------- the phrases

@pytest.fixture
def engine():
    from dronedesk.commands.engine import Engine
    from test_assistant import Resolver

    return Engine(Resolver())


@pytest.mark.parametrize("phrase, tool, params", [
    ("скажи, когда закончится загрузка", "assistant.watch", {"kind": "download", "where": "загрузки"}),
    ("скажи когда в загрузках появится файл", "assistant.watch", {"kind": "new_file", "where": "загрузках"}),
    ("следи за папкой работа", "assistant.watch", {"kind": "folder", "where": "работа"}),
    ("следи за загрузками", "assistant.watch", {"kind": "folder", "where": "загрузками"}),
    ("что ты отслеживаешь", "assistant.watches", {}),
    ("перестань следить", "assistant.unwatch", {"about": ""}),
    ("перестань следить за загрузками", "assistant.unwatch", {"about": "загрузками"}),
    ("хватит напоминать про воду", "assistant.unwatch", {"about": "воду"}),
    ("останови повторы", "assistant.unwatch", {"about": ""}),
    ("выключи все повторы", "assistant.unwatch", {"about": ""}),
    ("каждые полчаса напоминай попить воды", "assistant.watch", {"kind": "remind", "every": 1800, "what": "попить воды"}),
    ("раз в час напоминай размяться", "assistant.watch", {"kind": "remind", "every": 3600, "what": "размяться"}),
])
def test_russian_phrases(engine, phrase, tool, params):
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call), outcome
    assert (outcome.tool, outcome.params) == (tool, params)


def test_a_repeat_of_a_command_carries_its_action(engine):
    outcome = engine.match("каждые 10 минут сделай скриншот")
    assert isinstance(outcome, Call) and outcome.tool == "assistant.watch"
    assert outcome.params["kind"] == "repeat" and outcome.params["every"] == 600
    assert outcome.params["tool"] == "system.screenshot"


def test_a_repeat_of_no_command_is_refused(engine):
    outcome = engine.match("каждые 10 минут расскажи анекдот")
    assert isinstance(outcome, Reply) and not outcome.ok


@pytest.mark.parametrize("phrase", ["следи за собой", "каждый день в 9 напоминай пить таблетки", "хватит повторять"])
def test_other_phrases_are_left_alone(engine, phrase):
    outcome = engine.match(phrase)
    assert not (isinstance(outcome, Call) and outcome.tool in ("assistant.watch", "assistant.unwatch", "assistant.watches"))


@pytest.mark.parametrize("phrase", ["выключи повтор", "убери повтор", "отключи повтор", "выключи повторы"])
def test_the_players_repeat_off_stays_the_players(engine, phrase):
    """Found by the player-settings session: the stop rule took these from the player."""
    outcome = engine.match(phrase)
    assert isinstance(outcome, Call) and (outcome.tool, outcome.params) == ("player.repeat", {"mode": "off"})


def test_repeat_off_in_english_is_the_players_too(engine):
    outcome = engine.match(english.to_russian("repeat off"))
    assert isinstance(outcome, Call) and outcome.tool == "player.repeat"


@pytest.mark.parametrize("phrase, expected", [
    ("tell me when the download finishes", "скажи когда закончится загрузка"),
    ("tell me when a new file appears in downloads", "скажи когда в папке downloads появится файл"),
    ("watch the downloads folder", "следи за папкой downloads"),
    ("what are you watching", "что ты отслеживаешь"),
    ("stop watching downloads", "перестань следить за downloads"),
    ("every 10 minutes take a screenshot", "каждые 10 минут сделай скриншот"),
    ("every half hour remind me to drink water", "каждые полчаса напоминай drink water"),
])
def test_english_phrases(phrase, expected):
    assert english.to_russian(phrase) == expected


# ---------------------------------------------------------------------- with the assistant

@pytest.fixture
def w(world, tmp_path):  # noqa: F811
    disk = Disk()
    world.disk = disk
    world.watches = Watches(tmp_path / "w.json", world.clock, scan=disk.scan, known=disk.known,
                            exists=lambda path: path in disk.folders,
                            what=lambda tool: world.assistant._what(world.registry.get(tool)) if world.registry.get(tool) else "")
    world.assistant.watches = world.watches
    world.assistant.countdown_s = 0
    return world


def say(w, drone, phrase):
    w.clock.now += 30
    return say_now(w, drone, phrase)


def test_a_watch_by_voice_and_her_announcement(w):
    said = say(w, "uzi", "скажи, когда в загрузках появится файл")
    assert "Хорошо, скажу, когда в папке «Загрузки» появится новый файл." in said
    w.disk.folders[DOWNLOADS]["photo.jpg"] = 7
    w.watches.look()
    w.watches.look()
    w.speaker.said.clear()
    w.assistant.tick()
    assert any("Новый файл в папке «Загрузки»: «photo.jpg»." in s for s in w.speaker.said)


def test_a_repeat_that_needs_a_yes_is_refused(w):
    said = say(w, "uzi", "каждые 10 минут удали сохранённое воспоминание")
    assert "просит «да»" in said and w.watches.items == []


def test_a_reminder_repeat_is_said_on_time(w):
    say(w, "uzi", "каждые полчаса напоминай попить воды")
    assert len(w.watches.items) == 1
    w.clock.now += 1800
    w.speaker.said.clear()
    w.assistant.tick()
    assert any("Напоминаю: попить воды." in s for s in w.speaker.said)


def test_a_repeat_runs_its_command_when_she_is_free(w):
    say(w, "uzi", "каждые 10 минут сделай скриншот")
    assert [x.tool for x in w.watches.items] == ["system.screenshot"]
    ran = []
    w.assistant.run_call = lambda call, shown="": ran.append(call)
    w.clock.now += 600
    w.assistant.tick()
    assert [(c.tool, c.intent) for c in ran] == [("system.screenshot", "repeat")]


def test_a_repeat_whose_rule_became_ask_stops_for_good(w):
    from dronedesk.productivity.permissions import Rule

    say(w, "uzi", "каждые 10 минут сделай скриншот")
    w.assistant.permissions.set_rule(w.registry.get("system.screenshot"), Rule.ASK)
    w.clock.now += 600
    w.speaker.said.clear()
    w.assistant.tick()
    assert w.watches.items == [] and any("Повтор остановлен." in s for s in w.speaker.said)


def test_listing_and_stopping_by_voice(w):
    say(w, "uzi", "следи за загрузками")
    assert "Сейчас я слежу за папкой «Загрузки»." in say(w, "uzi", "что ты отслеживаешь")
    assert "больше не слежу за папкой «Загрузки»" in say(w, "uzi", "перестань следить")
    assert w.watches.items == []
