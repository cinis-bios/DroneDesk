"""Performance tiers (dronedesk/tiers.py, 2026-12-22): Light = Piper + RVC, Medium/High = Chatterbox and XTTS."""
import threading

from dronedesk import hardware, tiers
from dronedesk.config import Settings

from test_chatterbox_experiment import _Client, _Rvc, _speaker


OK = lambda _settings, _backend: True  # noqa: E731 - every voice engine installed


def test_a_voice_that_is_not_installed_is_never_chosen():
    settings = Settings()
    settings.voice.backend = "xtts"
    tiers.apply(settings, "light", lambda _s, backend: backend != "rvc")  # no RVC on this PC
    assert settings.voice.backend == "piper"  # plain Piper speaks rather than nothing
    settings.voice.backend = "rvc"
    tiers.apply(settings, "medium", lambda _s, backend: backend == "rvc")  # no XTTS
    assert settings.voice.backend == "rvc"


def test_this_laptop_is_light():
    assert tiers.pick(15.8, None) == "light"  # i7-1185G7, Iris Xe, 16 GB


def test_more_memory_or_an_nvidia_card_moves_up():
    assert tiers.pick(32, None) == "medium"
    assert tiers.pick(16, hardware.Gpu("RTX 3050 Laptop", 4096)) == "medium"
    assert tiers.pick(16, hardware.Gpu("RTX 4060", 8188)) == "high"
    assert tiers.pick(16, hardware.Gpu("MX 150", 2048)) == "light"  # too little card memory counts as none


def test_auto_detects_once_and_keeps_it():
    settings, calls = Settings(), []
    detect = lambda: calls.append(1) or "light"  # noqa: E731
    assert tiers.resolve(settings, detect) == "light"
    assert tiers.resolve(settings, detect) == "light"
    assert calls == [1] and settings.performance.detected == "light"


def test_a_chosen_tier_wins_over_detection():
    settings = Settings()
    settings.performance.tier = "medium"
    assert tiers.resolve(settings, lambda: "light") == "medium"


def test_light_turns_the_heavy_voices_off():
    settings = Settings()
    settings.voice.backend, settings.voice.chatterbox = "xtts", "new"
    changed = tiers.apply(settings, "light", OK)
    assert (settings.voice.backend, settings.voice.chatterbox) == ("rvc", "off")
    assert {"voice.backend", "voice.chatterbox", "performance.applied"} <= set(changed)


def test_medium_turns_them_on():
    settings = Settings()
    settings.voice.backend = "rvc"
    tiers.apply(settings, "medium", OK)
    assert (settings.voice.backend, settings.voice.chatterbox) == ("xtts", "new")


def test_high_takes_the_big_chat_model_but_never_a_hand_picked_one():
    settings = Settings()
    settings.ai.model = hardware.SMALL_LLM
    tiers.apply(settings, "high", OK)
    assert settings.ai.model == hardware.BIG_LLM
    settings.ai.model = "qwen3:4b"
    tiers.apply(settings, "light", OK)
    assert settings.ai.model == "qwen3:4b"


def test_plain_piper_stays_the_users_choice():
    settings = Settings()
    settings.voice.backend = "piper"
    tiers.apply(settings, "medium", OK)
    assert settings.voice.backend == "piper"


def test_a_tier_is_applied_once_so_a_hand_picked_voice_stays():
    settings = Settings()
    assert tiers.settle(settings, lambda: "light", OK)[1]
    settings.voice.backend = "xtts"  # picked by hand in the tray menu afterwards
    assert tiers.settle(settings, lambda: "light", OK) == ("light", [])
    assert settings.voice.backend == "xtts"


def test_settings_keep_the_tier(tmp_path):
    settings = Settings()
    settings.performance.tier, settings.performance.applied = "high", "high"
    settings.save()
    again = Settings.load()
    assert (again.performance.tier, again.performance.applied) == ("high", "high")


def test_lower_and_labels():
    assert tiers.lower("high") == "medium" and tiers.lower("medium") == "light" and tiers.lower("light") is None
    assert tiers.label("light") == ("Лёгкий", "Light")


# ---- the safety net in the voice

class _Stuck(_Client):
    """Chatterbox that never answers (until released)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()

    def speak(self, text, voice):
        self.asked.append(text)
        self.release.wait(5)
        yield from ()


def test_a_reply_chatterbox_is_too_slow_for_goes_through_piper_and_rvc(monkeypatch):
    from dronedesk.speech import tts
    monkeypatch.setattr(tts, "SLOW_REPLY_S", 0.2)
    client = _Stuck()
    sp = _speaker(client)
    try:
        out = list(tts.Speaker._pieces_cbx(sp, "First one. Second one.", _Rvc(), voice="piper", syn=None))
    finally:
        client.release.set()
    assert sp.usual == ["First one. Second one."]  # the whole reply, said once, the fast way
    assert out == [("usual", "First one. Second one.")] and sp._reply_slow


def test_three_slow_replies_of_five_ask_for_a_lighter_tier_once_per_three():
    from dronedesk.speech import tts
    sp = object.__new__(tts.Speaker)
    said = []
    sp.on_slow, sp._slow_replies = lambda: said.append(1), []
    for slow in (True, False, True, False):
        tts.Speaker._note_speed(sp, slow, stored=False)
    assert said == []
    tts.Speaker._note_speed(sp, True, stored=False)
    assert said == [1]
    tts.Speaker._note_speed(sp, False, stored=True)  # a line read from disk says nothing about the model
    assert sp._slow_replies == []


def test_light_closes_a_loaded_chatterbox():
    from dronedesk.speech import tts
    closed = []
    client = _Client()
    client.close = lambda: closed.append(1)
    sp = _speaker(client, chatterbox="off")
    sp._cbx_wanted = lambda: False
    tts.Speaker.follow_chatterbox(sp)
    assert closed == [1] and sp._cbx is None


def test_memory_alone_does_not_make_a_weak_processor_medium():
    assert tiers.pick(32, None, cpu_cores=4) == "light"
    assert tiers.pick(32, None, cpu_cores=8) == "medium"
    assert tiers.pick(32, None) == "medium"  # cores unknown: memory decides, as before
    assert tiers.pick(16, hardware.Gpu("RTX 3060", 6144), cpu_cores=4) == "medium"  # the card carries it
