"""Step 3: which model does a task. The rule is code: a fast model for simple tasks, the full one for hard ones and for
the rest of a task the fast one fumbled (agent/brain.py)."""

from __future__ import annotations

import json
import threading

from dronedesk.agent.brain import SettingsBrain, TwoModelBrain, is_hard, make_brain
from dronedesk.config import AgentConfig, AiConfig

GO = threading.Event()


class Scripted:
    def __init__(self, name, *replies):
        self.model, self.replies, self.calls = name, list(replies), 0
        self.error = ""

    def next(self, messages, cancel):
        self.calls += 1
        return self.replies.pop(0) if self.replies else None


def test_what_counts_as_hard():
    assert not is_hard("поставь громкость 30")
    assert not is_hard("set a timer for 10 minutes")
    assert is_hard("найди отчёт и открой его")  # several actions
    assert is_hard("прочитай страницу и скажи погоду")  # reads outside text first
    assert is_hard("посчитай среднее в файле data.csv")
    assert is_hard("summarize this page")


def test_simple_goes_to_the_fast_model_hard_to_the_full():
    fast, full = Scripted("fast", "{}"), Scripted("full", "{}")
    brain = TwoModelBrain(fast, full)
    brain.begin("поставь громкость 30")
    brain.next([], GO)
    brain.begin("прочитай страницу и скажи погоду")
    brain.next([], GO)
    assert (fast.calls, full.calls) == (1, 1)


def test_a_fumble_hands_the_rest_to_the_full_model():
    fast, full = Scripted("fast", "{}"), Scripted("full", "{}", "{}")
    brain = TwoModelBrain(fast, full)
    brain.begin("поставь громкость 30")
    brain.next([], GO)
    brain.escalate()
    brain.next([], GO)
    assert (fast.calls, full.calls) == (1, 1) and brain.model == "full"


def test_a_missing_fast_model_is_not_a_failure():
    fast, full = Scripted("fast"), Scripted("full", '{"answer": "ok"}')
    brain = TwoModelBrain(fast, full)
    brain.begin("поставь громкость 30")
    assert brain.next([], GO) == '{"answer": "ok"}'


def test_settings_decide_one_or_two_models():
    ai, agent = AiConfig(), AgentConfig()
    assert not isinstance(make_brain(ai, agent), TwoModelBrain)
    agent.fast_model = "qwen3:1.7b"
    two = make_brain(ai, agent)
    assert isinstance(two, TwoModelBrain) and two.fast.model == "qwen3:1.7b" and two.full.model == ai.model
    agent.fast_model = ai.model
    assert not isinstance(make_brain(ai, agent), TwoModelBrain)


def test_a_new_setting_applies_to_the_next_task():
    made = []

    def make(ai, agent):
        made.append(agent.fast_model)
        return Scripted(agent.fast_model or "full", "{}")

    agent = AgentConfig()
    brain = SettingsBrain(AiConfig(), agent, make=make)
    brain.begin("a")
    agent.fast_model = "qwen3:1.7b"
    brain.begin("b")
    assert made == ["", "qwen3:1.7b"]


def test_the_loop_switches_models_on_a_bad_reply():
    from tests.test_agent import make_registry

    from dronedesk.agent.loop import AgentRun
    from dronedesk.productivity.permissions import Permissions

    registry, ran = make_registry()
    fast = Scripted("fast", "это не json")
    full = Scripted("full", json.dumps({"tool": "volume.set", "params": {"level": 30}}), json.dumps({"answer": "Готово."}))
    brain = TwoModelBrain(fast, full)
    run = AgentRun("поставь громкость 30", brain, registry, Permissions(), [registry.get("volume.set")])
    turn = run.start(GO)
    assert ran == [("vol", 30)] and fast.calls == 1 and full.calls == 2 and turn.text == "Готово."
