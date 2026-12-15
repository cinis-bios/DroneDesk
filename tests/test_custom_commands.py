"""The user's own commands (dronedesk/commands/custom.py): a phrase that stands for a few ordinary commands."""

import json

import pytest

from dronedesk import i18n
from dronedesk.assistant import Assistant
from dronedesk.commands.custom import MAX_STEPS, CustomStore
from dronedesk.commands.engine import Call, Compound, Engine, NoMatch, Reply
from dronedesk.config import Settings
from dronedesk.tools.base import Param, Registry, Result, Risk, Tool
from dronedesk.ui.dialogs import CommandsDialog

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver


@pytest.fixture
def engine(tmp_path):
    e = Engine(Resolver())
    e.custom = CustomStore(tmp_path / "commands.json")
    return e


# ------------------------------------------------------------------ store


def test_the_store_survives_a_restart_and_is_plain_json(tmp_path):
    path = tmp_path / "commands.json"
    CustomStore(path).save("Рабочий  режим", ["открой телеграм", "", "громкость 30"])
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw == {"commands": [{"phrase": "Рабочий режим", "steps": ["открой телеграм", "громкость 30"]}]}
    again = CustomStore(path)
    assert again.find("рабочий режим").steps == ["открой телеграм", "громкость 30"]
    assert again.remove("рабочий режим") and again.all() == [] and not again.remove("рабочий режим")


def test_renaming_replaces_the_old_phrase(tmp_path):
    store = CustomStore(tmp_path / "c.json")
    store.save("рабочий режим", ["громкость 30"])
    store.save("режим работы", ["громкость 40"], replaces="рабочий режим")
    assert [c.phrase for c in store.all()] == ["режим работы"]


def test_a_broken_file_is_kept_aside_and_not_fatal(tmp_path):
    path = tmp_path / "commands.json"
    path.write_text("{not json", encoding="utf-8")
    assert CustomStore(path).all() == []
    assert list(tmp_path.glob("commands.broken-*.json"))


def test_a_file_edited_by_hand_is_bounded(tmp_path):
    path = tmp_path / "commands.json"
    path.write_text(json.dumps({"commands": [{"phrase": "много", "steps": ["громкость 30"] * 50}, {"phrase": "", "steps": ["x"]},
                                             {"phrase": "пусто", "steps": []}]}), encoding="utf-8")
    store = CustomStore(path)
    assert [c.phrase for c in store.all()] == ["много"] and len(store.all()[0].steps) == MAX_STEPS


# ------------------------------------------------------------------ engine


def test_the_phrase_runs_its_steps_in_order(engine):
    engine.custom.save("рабочий режим", ["открой телеграм", "громкость 30"])
    outcome = engine.match("рабочий режим")
    assert isinstance(outcome, Compound)
    assert [c.tool for c in outcome.calls] == ["apps.open", "volume.set"] and outcome.calls[1].params == {"level": 30}


def test_one_step_is_a_plain_call_and_politeness_is_peeled(engine):
    engine.custom.save("тише", ["громкость 10"])
    for said in ("тише", "пожалуйста тише", "Тише!"):
        outcome = engine.match(said)
        assert isinstance(outcome, Call) and outcome.tool == "volume.set", said


def test_only_the_exact_phrase_starts_it(engine):
    engine.custom.save("рабочий режим", ["громкость 30"])
    assert isinstance(engine.match("рабочий режимчик"), NoMatch)
    assert isinstance(engine.match("расскажи про рабочий режим"), NoMatch)


def test_without_a_store_nothing_changes():
    assert isinstance(Engine(Resolver()).match("рабочий режим"), NoMatch)


def test_a_step_that_stopped_working_runs_nothing(engine):
    engine.custom.save("рабочий режим", ["громкость 30", "сделай мне хорошо как вчера"])
    outcome = engine.match("рабочий режим")
    assert isinstance(outcome, Reply) and not outcome.ok


def test_steps_may_be_written_in_english_and_the_phrase_said_in_english(engine):
    engine.custom.save("work mode", ["open telegram", "set volume to 30"])
    i18n.set_language("en")
    outcome = engine.match("work mode")
    assert isinstance(outcome, Compound) and [c.tool for c in outcome.calls] == ["apps.open", "volume.set"]
    reply = Reply("Один из шагов этой команды я больше не понимаю. Поправь её в списке своих команд.")
    assert "Russian" not in i18n.localize(reply.text) and not i18n.has_russian(i18n.localize(reply.text))


# ------------------------------------------------------------------ what may be saved


def test_check_accepts_ordinary_commands(engine):
    assert engine.check_custom("рабочий режим", ["открой телеграм", "громкость 30"]) == ""


@pytest.mark.parametrize("phrase, steps", [
    ("а", ["громкость 30"]),  # too short
    ("рабочий режим", []),  # nothing to do
    ("рабочий режим", ["громкость 30"] * (MAX_STEPS + 1)),  # too long a chain
    ("рабочий режим", ["расскажи что-нибудь интересное"]),  # not a command
    ("рабочий режим", ["спи"]),  # a command to her herself
    ("рабочий режим", ["выключи компьютер"]),  # one of those that go alone with their own confirmation
    ("стоп", ["громкость 30"]),  # the phrase already controls her
    ("x" * 61, ["громкость 30"]),
])
def test_check_refuses(engine, phrase, steps):
    assert engine.check_custom(phrase, steps) != ""


def test_a_step_cannot_be_another_own_command_and_a_phrase_cannot_repeat(engine):
    engine.custom.save("тише", ["громкость 10"])
    assert "своя команда" in engine.check_custom("рабочий режим", ["тише"])
    assert engine.check_custom("Тише", ["громкость 20"]) == "Такая фраза уже есть."
    assert engine.check_custom("тише", ["громкость 20"], replaces="тише") == ""  # editing itself is fine


def test_every_refusal_has_english(engine):
    engine.custom.save("тише", ["громкость 10"])
    reasons = [engine.check_custom("а", ["громкость 30"]), engine.check_custom("x" * 61, ["громкость 30"]),
               engine.check_custom("тише", ["громкость 30"]), engine.check_custom("стоп", ["громкость 30"]),
               engine.check_custom("режим", []), engine.check_custom("режим", ["громкость 30"] * 9),
               engine.check_custom("режим", ["тише"]), engine.check_custom("режим", ["непонятно что"])]
    assert all(reasons)
    i18n.set_language("en")
    for reason in reasons:
        english = i18n.localize(reason)
        assert english and not i18n.has_russian(english.replace("тише", "").replace("непонятно что", "")), reason


# ------------------------------------------------------------------ through the assistant


@pytest.fixture
def world(tmp_path):
    ran = []
    registry = Registry()
    registry.register(Tool("apps.open", "open", lambda value, label: (ran.append(("open", value)), Result.done(f"Открываю {label}."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("volume.set", "vol", lambda level: (ran.append(("vol", level)), Result.done("Громкость изменена."))[1],
                           {"level": Param(int, minimum=0, maximum=100)}))
    registry.register(Tool("system.lock", "lock", lambda: (ran.append(("lock",)), Result.done("Блокирую."))[1], risk=Risk.HIGH,
                           confirm_text=lambda p: "Заблокировать компьютер?"))
    engine = Engine(Resolver())
    engine.custom = CustomStore(tmp_path / "commands.json")
    ai = FakeAI()
    assistant = Assistant(Settings(), engine, registry, FakeSpeaker(), FakeListener(), FakeUi(), ai=ai, clock=Clock(), threaded=False)
    assistant.start()
    return assistant, engine, ran, ai


def test_said_by_name_it_runs_every_step_without_the_model(world):
    assistant, engine, ran, ai = world
    engine.custom.save("рабочий режим", ["открой телеграм", "громкость 30"])
    assistant.on_final("нори рабочий режим")
    assert ran == [("open", "tg"), ("vol", 30)] and ai.calls == []


def test_a_chain_with_a_step_that_must_be_confirmed_runs_nothing(world):
    """Even if such a step got into the file by hand: the chain is checked as a whole before anything runs."""
    assistant, engine, ran, _ai = world
    engine.custom.save("ухожу", ["громкость 0", "заблокируй компьютер"])
    assert isinstance(engine.match("ухожу"), Compound)
    assistant.on_final("нори ухожу")
    assert ran == []


def test_a_single_step_that_must_be_confirmed_still_asks(world):
    assistant, engine, ran, _ai = world
    engine.custom.save("ухожу", ["заблокируй компьютер"])
    assistant.on_final("нори ухожу")
    assert ran == []
    assistant.on_final("да")
    assert ran == [("lock",)]


# ------------------------------------------------------------------ the editor


def test_the_editor_adds_refuses_edits_and_lists(engine):
    dialog = CommandsDialog(engine.custom, engine.check_custom)
    dialog.phrase.setText("рабочий режим")
    dialog.steps.setPlainText("открой телеграм\n\nгромкость 30\n")
    dialog._save()
    assert engine.custom.find("рабочий режим").steps == ["открой телеграм", "громкость 30"]
    assert dialog.table.rowCount() == 1 and dialog.table.item(0, 1).text() == "открой телеграм → громкость 30"
    assert dialog.phrase.text() == ""  # ready for the next one

    dialog.phrase.setText("вечер")
    dialog.steps.setPlainText("расскажи сказку")
    dialog._save()
    assert engine.custom.find("вечер") is None and "не понимаю" in dialog.note.text()

    dialog.table.selectRow(0)
    assert dialog.phrase.text() == "рабочий режим" and dialog.steps.toPlainText() == "открой телеграм\nгромкость 30"
    dialog.phrase.setText("режим работы")
    dialog._save()
    assert [c.phrase for c in engine.custom.all()] == ["режим работы"]
