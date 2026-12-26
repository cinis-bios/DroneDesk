"""Settings safety, strict voice configuration, missing models, aliases, registry."""

import json

import pytest

from dronedesk.config import Settings, SttConfig, VoiceConfig
from dronedesk.memory import AliasStore
from dronedesk.speech.stt import SttError, check_model
from dronedesk.speech.tts import Speaker, VoiceError, check_voice, clean_for_speech
from dronedesk.tools.base import Param, Registry, Result, Tool
from dronedesk.ui.hotkey import parse


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    return tmp_path


# ------------------------------------------------------------------- voice


def test_configured_voice_exists_and_is_russian():
    config = VoiceConfig()
    check_voice(config)  # the real model shipped in models/piper
    assert config.model_path.endswith("ru_RU-dmitri-medium.onnx")
    meta = json.loads(open(config.model_path + ".json", encoding="utf-8").read())
    assert meta["language"]["code"] == "ru_RU"


def test_missing_voice_is_an_error_not_a_substitution(tmp_path):
    config = VoiceConfig(model_path=str(tmp_path / "nope.onnx"))
    with pytest.raises(VoiceError, match="Голос не найден"):
        check_voice(config)
    with pytest.raises(VoiceError):
        Speaker(config)  # refuses to start at all - no other voice is ever tried


@pytest.mark.parametrize("backend", ["sapi", "edge", "elevenlabs", "auto", "browser"])
def test_only_piper_is_accepted(backend):
    with pytest.raises(VoiceError, match="не поддерживается"):
        check_voice(VoiceConfig(backend=backend))


def test_allow_fallback_does_not_enable_any_fallback(tmp_path):
    with pytest.raises(VoiceError):
        check_voice(VoiceConfig(model_path=str(tmp_path / "nope.onnx"), allow_fallback=True))


def test_no_cloud_speech_libraries_are_installed_or_imported():
    import importlib.util

    # anthropic is allowed since 2026-12-21: the user chose an opt-in Cloud mode for the agent (agent/cloud.py). It must
    # never load unless that mode is used: test_cloud_library_loads_only_when_chosen.
    for module in ("edge_tts", "elevenlabs", "speech_recognition", "openai", "google.cloud"):
        try:
            found = importlib.util.find_spec(module) is not None
        except ModuleNotFoundError:
            found = False
        assert not found, f"cloud library {module} must not be part of the runtime"


def test_cloud_library_loads_only_when_chosen():
    import subprocess
    import sys

    probe = ("import sys; import dronedesk.app, dronedesk.assistant, dronedesk.agent.brain, dronedesk.agent.cloud; "
             "from dronedesk.agent.brain import make_brain; from dronedesk.config import Settings; s = Settings(); "
             "make_brain(s.ai, s.agent); print('anthropic' in sys.modules)")
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=120)
    assert out.stdout.strip() == "False", out.stderr[-500:]


def test_clean_for_speech_drops_markup_and_links():
    spoken = clean_for_speech("**Готово** — см. https://example.com ```code``` [ссылка]")
    assert spoken == "Готово — см. ссылка"
    assert "*" not in spoken and "http" not in spoken and "`" not in spoken


def test_stt_missing_model(tmp_path):
    with pytest.raises(SttError, match="не установлена"):
        check_model(SttConfig(model_path=str(tmp_path)))


def test_stt_real_model_present():
    check_model(SttConfig())


# ---------------------------------------------------------------- settings


def test_settings_roundtrip(data):
    settings = Settings.load()
    settings.ui.x, settings.ui.y = 100, 200
    settings.voice.speed = 1.2
    settings.save()
    again = Settings.load()
    assert (again.ui.x, again.ui.y, again.voice.speed) == (100, 200, 1.2)


def test_broken_settings_file_is_kept_not_overwritten(data):
    (data / "settings.json").write_text("{ not json", encoding="utf-8")
    settings = Settings.load()
    assert settings.voice.backend == "piper"
    assert any(p.name.startswith("settings.broken-") for p in data.iterdir())
    assert (data / "settings.json").read_text(encoding="utf-8") == "{ not json"


def test_unknown_keys_are_ignored(data):
    (data / "settings.json").write_text(json.dumps({"voice": {"speed": 0.9, "bogus": 1}, "zzz": 2}), encoding="utf-8")
    assert Settings.load().voice.speed == 0.9


def test_local_ai_points_at_localhost_by_default():
    from dronedesk.config import AiConfig

    assert AiConfig().url.startswith("http://127.0.0.1")


# ------------------------------------------------------------------ memory


def test_alias_store_persists_and_inflects(tmp_path):
    store = AliasStore(tmp_path / "aliases.json")
    store.add("музыка", "url", "https://music.youtube.com", "YouTube Music")
    again = AliasStore(tmp_path / "aliases.json")
    assert again.find("музыку").value == "https://music.youtube.com"
    assert again.remove("музыку") is not None
    assert AliasStore(tmp_path / "aliases.json").find("музыка") is None


# ---------------------------------------------------------------- registry


def test_registry_never_raises():
    registry = Registry()

    def boom():
        raise RuntimeError("x")

    registry.register(Tool("t.boom", "boom", boom))
    registry.register(Tool("t.none", "none", lambda: None))
    registry.register(Tool("t.int", "int", lambda n: Result.done(str(n)), {"n": Param(int, minimum=0, maximum=10)}))
    assert not registry.execute("t.boom", {}).ok
    assert not registry.execute("t.none", {}).ok  # a tool that returns nothing is not a success
    assert not registry.execute("t.int", {"n": True}).ok  # bool is not an int
    assert not registry.execute("t.int", {"n": 3, "extra": 1}).ok  # invented params refused
    assert registry.execute("t.int", {"n": 3.0}).say == "3"


def test_hotkey_parse():
    assert parse("ctrl+alt+space") is not None
    assert parse("ctrl+bogus") is None
