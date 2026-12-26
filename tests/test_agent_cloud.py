"""The Local / Cloud switch (agent/cloud.py). A fake client stands in for Anthropic: no network, no key, no cost."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from dronedesk.agent import cloud
from dronedesk.agent.brain import OllamaBrain, SettingsBrain, TwoModelBrain, make_brain
from dronedesk.config import AgentConfig, AiConfig
from dronedesk.productivity.credentials import MemoryVault
from tests.test_agent import desk  # noqa: F401 - the fixture  # pyflakes: ignore

GO = threading.Event()


class FakeClient:
    def __init__(self, text='{"answer": "ok"}', stop="end_turn", error=None, delay=0.0):
        self.calls = []
        self.text, self.stop, self.error, self.delay = text, stop, error, delay
        self.messages = SimpleNamespace(create=self._create)
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="thinking", thinking=""),
                                                               SimpleNamespace(type="text", text=self.text)])


def test_the_chat_becomes_claudes_request():
    system, turns = cloud.to_claude([
        {"role": "system", "content": "rules"},
        {"role": "user", "content": "task"},
        {"role": "user", "content": "more"},
        {"role": "assistant", "content": "{}"},
        {"role": "user", "content": "result"},
    ])
    assert system == "rules"
    assert [t["role"] for t in turns] == ["user", "assistant", "user"] and turns[0]["content"] == "task\n\nmore"


def test_a_reply_is_the_text_and_the_request_is_right():
    client = FakeClient()
    brain = cloud.ClaudeBrain("claude-opus-5-5", client=client, key="x")
    assert brain.next([{"role": "system", "content": "s"}, {"role": "user", "content": "t"}], GO) == '{"answer": "ok"}'
    sent = client.calls[0]
    assert sent["model"] == "claude-opus-5-5" and sent["system"] == "s" and sent["fallbacks"] == "default"
    assert sent["output_config"] == {"effort": "medium"} and "temperature" not in sent and "thinking" not in sent


def test_haiku_goes_without_fallbacks():
    client = FakeClient()
    cloud.ClaudeBrain("claude-haiku-5-5", client=client, key="x").next([{"role": "user", "content": "t"}], GO)
    assert "fallbacks" not in client.calls[0] and "betas" not in client.calls[0]


def test_failures_are_words_not_crashes():
    brain = cloud.ClaudeBrain(client=FakeClient(error=RuntimeError("boom")), key="x")
    assert brain.next([{"role": "user", "content": "t"}], GO) is None and brain.error == "RuntimeError"
    refused = cloud.ClaudeBrain(client=FakeClient(stop="refusal"), key="x")
    assert refused.next([{"role": "user", "content": "t"}], GO) is None and refused.error == "refused"
    no_key = cloud.ClaudeBrain(key="")
    assert no_key.next([{"role": "user", "content": "t"}], GO) is None and no_key.error == "no key"


def test_stop_does_not_wait_for_the_cloud():
    cancel = threading.Event()
    brain = cloud.ClaudeBrain(client=FakeClient(delay=2.0), key="x")
    threading.Timer(0.1, cancel.set).start()
    started = time.time()
    assert brain.next([{"role": "user", "content": "t"}], cancel) is None and time.time() - started < 1.0


def test_the_key_lives_in_the_vault_only():
    vault = MemoryVault()
    assert cloud.load_key(vault) == ""
    cloud.save_key("  sk-test  ", vault)
    assert cloud.load_key(vault) == "sk-test"
    assert "sk-test" not in json.dumps(AgentConfig().__dict__)
    assert cloud.forget_key(vault) and cloud.load_key(vault) == ""


def test_the_switch_picks_local_or_cloud():
    ai, agent = AiConfig(), AgentConfig()
    assert isinstance(make_brain(ai, agent), OllamaBrain)
    agent.backend = "cloud"
    two = make_brain(ai, agent)
    assert isinstance(two, TwoModelBrain) and two.fast.model == "claude-haiku-5-5" and two.full.model == "claude-opus-5-5"
    agent.cloud_fast_model = ""
    one = make_brain(ai, agent)
    assert isinstance(one, cloud.ClaudeBrain) and one.model == "claude-opus-5-5"


def test_switching_applies_to_the_next_task():
    agent = AgentConfig()
    brain = SettingsBrain(AiConfig(), agent)
    brain.begin("поставь громкость 30")
    assert isinstance(brain.inner, OllamaBrain)
    agent.backend = "cloud"
    brain.begin("поставь громкость 30")
    assert isinstance(brain.inner, TwoModelBrain) and brain.model == "claude-haiku-5-5"


def test_cloud_mode_without_a_key_says_so(desk, monkeypatch):
    assistant, ran, speaker, _state = desk
    assistant.brain = SettingsBrain(assistant.settings.ai, assistant.settings.agent)
    assistant.settings.agent.backend = "cloud"
    monkeypatch.setattr(type(assistant), "cloud_key", lambda self: "")
    assistant._run_agent("поставь громкость 30 и запиши заметку купить хлеб")
    assert ran == [] and "ключ" in speaker.said[-1]


def test_cloud_mode_needs_no_local_model(desk):
    assistant, _ran, _speaker, _state = desk
    assistant.brain = SettingsBrain(assistant.settings.ai, assistant.settings.agent)
    assistant.settings.ai.enabled = False
    assert not assistant._agent_ready()
    assistant.settings.agent.backend = "cloud"
    assert assistant._agent_ready()


def test_the_settings_switch_shows_one_side_and_keeps_the_key_out_of_settings(monkeypatch):
    from PySide6.QtWidgets import QApplication

    from dronedesk.config import Settings
    from dronedesk.ui.dialogs import SettingsDialog

    vault = MemoryVault()
    monkeypatch.setattr(cloud, "vault", lambda: vault)
    QApplication.instance() or QApplication([])
    settings = Settings()
    dialog = SettingsDialog(settings, [], "ok", lambda _m: "ready")
    local_rows, cloud_rows = dialog._backend_rows
    assert all(not r.isHidden() for r in local_rows) and all(r.isHidden() for r in cloud_rows)
    dialog._pick(dialog.agent_backend, "cloud")
    assert all(r.isHidden() for r in local_rows) and all(not r.isHidden() for r in cloud_rows)
    dialog._filter("модель")  # the search must not bring the hidden side back
    assert all(r.isHidden() for r in local_rows)
    dialog._filter("")
    dialog.cloud_key.setText("sk-ant-secret")
    dialog.apply()
    assert settings.agent.backend == "cloud" and cloud.load_key(vault) == "sk-ant-secret"
    assert dialog.cloud_key.text() == ""
    from dataclasses import asdict

    assert "sk-ant-secret" not in json.dumps(asdict(settings), ensure_ascii=False)  # exactly what save() writes


def test_tests_never_write_the_real_settings_file():
    """Pressing Apply in a test saves settings.json: that must land in the test's own folder, never in %APPDATA%."""
    from dronedesk.config import Settings

    real = Path(os.environ.get("APPDATA", "")) / "NORI2" / "settings.json"
    assert Settings.path().resolve() != real.resolve()
