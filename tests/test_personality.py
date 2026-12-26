"""The personality system (profiles.py, voicelines/, reactions.py): five drones that sound like themselves, while every
command runs exactly as before and every fact a tool reports survives word for word.

MOCKED: the tools (a fake registry), the speaker, the microphone, the language model (urlopen). Nothing real is opened.
"""

import os
import random
import re
import threading

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from dronedesk.ai import LocalAI  # noqa: E402
from dronedesk.assistant import Assistant  # noqa: E402
from dronedesk.characters import BY_ID, ROSTER, find_character  # noqa: E402
from dronedesk.commands.engine import Engine  # noqa: E402
from dronedesk.config import AiConfig, Settings  # noqa: E402
from dronedesk.profiles import EMOTIONS, EVENTS, PROFILES  # noqa: E402
from dronedesk.reactions import MOOD_S, Reactions, classify, masculine  # noqa: E402
from dronedesk.tools.base import Param, Registry, Result, Tool  # noqa: E402
from dronedesk.voicelines import CATEGORIES, SLOTS, lines_for  # noqa: E402

from test_ai_memory import ask, sent  # noqa: E402,F401  (fixture)
from test_avatar_desk import desk_avatar, grab, qt  # noqa: E402,F401  (fixtures)
from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi, Resolver  # noqa: E402

DRONES = ("uzi", "n", "v", "j", "cyn")
CALL = {"uzi": "узи", "n": "эн", "v": "ви", "j": "джей", "cyn": "син"}
MAIN = ("startup", "greeting", "wake", "success", "failure", "unknown", "app_launch", "web_search", "music", "volume",
        "idle", "compliment", "criticism", "confusion", "farewell", "avatar_switch", "system_status", "conversation",
        "thanks", "who", "boredom", "frustration", "repeat", "failure_again")


# ------------------------------------------------------------------ 1. profiles and libraries load


@pytest.mark.parametrize("drone", DRONES)
def test_every_drone_has_a_profile_and_a_full_library(drone):
    profile = PROFILES[drone]
    assert set(profile.reacts) >= set(EVENTS) - {"switch"} and set(profile.reacts.values()) <= set(EMOTIONS)
    assert set(profile.emotions) == set(EMOTIONS)
    assert any(e.kind == "canon" for e in profile.evidence)  # traceable to the documents
    lines = lines_for(drone)
    for category in MAIN:
        assert len(lines.get(category, ())) >= 6, f"{drone}: {category}"
    for category in lines:
        assert category.split("@")[0] in CATEGORIES, f"{drone}: unknown category {category}"


@pytest.mark.parametrize("drone", DRONES)
def test_library_lines_are_clean(drone):
    for category, options in lines_for(drone).items():
        assert len(options) == len(set(options)), f"{drone}: a line twice in {category}"
        placeholder = SLOTS.get(category.split("@")[0])
        for line in options:
            assert line.strip() == line and line[-1] in ".!?…»:", f"{drone}/{category}: {line!r}"
            assert len(line) <= 150, f"{drone}/{category}: too long to say: {line!r}"
            if placeholder:
                assert placeholder in line, f"{drone}/{category}: loses the fact: {line!r}"
            else:
                assert "{" not in line, f"{drone}/{category}: stray placeholder: {line!r}"


def test_no_line_is_shared_by_two_drones():
    owner: dict[str, str] = {}
    for drone in DRONES:
        for category, options in lines_for(drone).items():
            if category in ("volume", "system_status", "wake", "listening", "confusion", "repeat", "music", "web_search"):
                continue  # a bare "Готово." or "Ну?" may well be said by two of them
            for line in options:
                assert owner.setdefault(line, drone) == drone, f"{line!r}: {owner[line]} and {drone}"


def test_n_speaks_of_himself_as_a_he_and_the_girls_as_shes():
    feminine_self = re.compile(r"\b(?:я|Я)\s+(?:\w+\s)?(?:поняла|сделала|рада|готова|нашла|старалась|ждала|сказала)\b")
    masculine_self = re.compile(r"\b(?:я|Я)\s+(?:\w+\s)?(?:понял|сделал|рад|готов|нашёл|старался|ждал|сказал)\b")
    for line in (line for options in lines_for("n").values() for line in options):
        assert not feminine_self.search(line), line
    for drone in ("uzi", "v", "j", "cyn"):
        for line in (line for options in lines_for(drone).values() for line in options):
            assert not masculine_self.search(line), f"{drone}: {line}"


def test_j_and_cyn_always_say_vy_and_the_others_ty():
    informal = re.compile(r"(?<![А-Яа-яЁё])(ты|тебя|тебе|тобой|твой|твоя|скажи|попробуй|позови|давай|смотри|держи)(?![А-Яа-яЁё])",
                          re.IGNORECASE)
    for drone in DRONES:
        assert PROFILES[drone].formal == (drone in ("j", "cyn"))
        assert ("на «вы»" in BY_ID[drone].persona()) == PROFILES[drone].formal
    for drone in ("j", "cyn"):
        for line in (line for options in lines_for(drone).values() for line in options):
            assert not informal.search(line), f"{drone}: {line}"


def test_the_drones_are_told_apart_by_their_lines():
    """Remove the name: the same moments still sound like five different drones."""
    for category in ("greeting", "failure", "app_launch", "compliment", "criticism", "who", "farewell", "boredom"):
        firsts = {lines_for(d)[category][0] for d in DRONES}
        assert len(firsts) == len(DRONES), category


# ------------------------------------------------------------------ 2. switching, 10. wake words


@pytest.mark.parametrize("drone", DRONES)
def test_each_wake_name_maps_to_its_drone(drone):
    assert find_character(CALL[drone]).id == drone


def test_switching_changes_lines_mood_and_persona_at_once(world):
    assistant, _ran, speaker, _ui, ai, clock = world
    assistant.set_character(BY_ID["uzi"])
    assistant.on_final("узи открой фотошоп")  # fails: Uzi is annoyed now
    assert assistant.reactions.emotion() == "annoyed"
    assistant.on_final("узи переключись на эн")
    assert assistant.character.id == "n" and assistant.reactions.character_id == "n"
    assert assistant.reactions.emotion() in ("neutral", "happy")  # Uzi's annoyance did not carry over
    said = speaker.said[-1]
    assert said in {*BY_ID["n"].lines["avatar_switch"], *BY_ID["n"].lines["avatar_switch@uzi"]}
    assert "Ты — N" in BY_ID["n"].persona() and "мужском" in BY_ID["n"].persona()
    assert "Ты — Узи" in BY_ID["uzi"].persona() and "женском" in BY_ID["uzi"].persona()


def test_history_is_kept_per_drone_so_no_manner_leaks(sent):
    ai = LocalAI(AiConfig())
    ai.character_id = "j"
    ask(ai, "расскажи про планы")
    ai.character_id = "n"
    ask(ai, "как дела")
    sent_to_n = sent.bodies[-1]["messages"]
    assert all("планы" not in m["content"] for m in sent_to_n[1:-1])  # J's exchange is not shown to N
    assert all(set(m) == {"role", "content"} for m in sent_to_n)  # the model gets only what it knows


# ------------------------------------------------------------------ 3/12. command results: her words, the same facts


@pytest.fixture
def world():
    ran = []
    registry = Registry()
    registry.register(Tool("apps.open", "open", lambda value, label: (ran.append(("open", value)), Result.done(f"Открываю {label}."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.open", "site", lambda value, label: (ran.append(("web", value)), Result.done(f"Открываю {label}."))[1],
                           {"value": Param(str), "label": Param(str)}))
    registry.register(Tool("web.search", "s", lambda query: (ran.append(("search", query)), Result.done("Ищу."))[1],
                           {"query": Param(str)}))
    registry.register(Tool("volume.set", "vol", lambda level: (ran.append(("vol", level)), Result.done(f"Громкость {level} процентов."))[1],
                           {"level": Param(int, minimum=0, maximum=100)}))
    registry.register(Tool("system.time", "t", lambda: Result.done("Сейчас 14:05.")))
    clock = Clock()
    speaker, ui, ai = FakeSpeaker(), FakeUi(), FakeAI()
    assistant = Assistant(Settings(), Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), ui, ai=ai, clock=clock,
                          threaded=False)
    assistant.reactions.rng = random.Random(7)
    assistant.start()
    return assistant, ran, speaker, ui, ai, clock


def say(world, drone, text):
    assistant, _ran, speaker, _ui, _ai, clock = world
    if assistant.character.id != drone:
        assistant.set_character(BY_ID[drone])
    clock.now += 30
    assistant.on_final(f"{CALL[drone]} {text}")
    assistant.speech_finished()
    return speaker.said[-1]


@pytest.mark.parametrize("drone", DRONES)
def test_opening_an_app_runs_the_same_command_in_her_words(world, drone):
    _assistant, ran, *_ = world
    said = say(world, drone, "открой телеграм")
    assert ran[-1] == ("open", "tg")  # the command, untouched
    assert "Telegram" in said and said in {line.replace("{label}", "Telegram") for line in lines_for(drone)["app_launch"]}


@pytest.mark.parametrize("drone", DRONES)
def test_a_failure_keeps_the_fact_first(world, drone):
    said = say(world, drone, "открой фотошоп")  # nothing called that: the engine's own reply
    fact = re.match(r"^(Не нашла|Не нашёл)[^.]*\.", said)
    assert fact, said
    if drone == "n":
        assert said.startswith("Не нашёл")  # N speaks as a he
    tail = said[fact.end():].strip()
    assert tail in lines_for(drone)["failure"]


def test_a_second_failure_in_a_row_is_said_differently(world):
    say(world, "uzi", "открой фотошоп")
    said = say(world, "uzi", "открой фотошоп")
    assert any(said.endswith(t) for t in lines_for("uzi")["failure_again"])


def test_facts_with_numbers_are_never_rewritten(world):
    assistant, ran, *_ = world
    assistant.reactions.tail_chance = 1.0
    said = say(world, "j", "поставь громкость 40")
    assert ran[-1] == ("vol", 40) and said.startswith("Громкость 40 процентов.")


def test_a_search_keeps_its_query_and_tool(world):
    _assistant, ran, *_ = world
    said = say(world, "v", "найди рецепт борща")
    assert ran[-1] == ("search", "рецепт борща")
    assert said in {line.replace("{where}", "") for line in lines_for("v")["web_search"]}


def test_the_same_command_again_is_noticed(world):
    say(world, "n", "открой телеграм")
    said = say(world, "n", "открой телеграм")  # 30 s later: a repeat, not the 2-second double hearing
    assert said.startswith("Открываю Telegram.") and any(said.endswith(t) for t in lines_for("n")["repeat"])


# ------------------------------------------------------------------ 4. a drone without a library


def test_a_drone_without_a_library_keeps_the_plain_wording(world):
    assistant, ran, speaker, *_ = world
    assistant.set_character(BY_ID["nori"])
    assistant.on_final("нори открой телеграм")
    assert ran[-1] == ("open", "tg") and speaker.said[-1] == "Открываю Telegram."
    assert Reactions(Clock()).pick("anything") == ""


# ------------------------------------------------------------------ 5. contextual reactions without the model


@pytest.mark.parametrize("text,kind", [("привет", "greeting"), ("спасибо", "thanks"), ("ты кто", "who"),
                                       ("ты сегодня странная", "criticism"), ("ты молодец", "compliment"),
                                       ("мне скучно", "boredom"), ("почему команда не работает", "frustration"),
                                       ("расскажи что-нибудь интересное", "interesting"), ("пока", "farewell"),
                                       ("хорошо", None), ("как ты думаешь сколько звёзд на небе", None)])
def test_social_phrases_are_recognised(text, kind):
    from dronedesk.commands.normalize import normalize

    assert classify(normalize(text)) == kind


@pytest.mark.parametrize("drone", DRONES)
@pytest.mark.parametrize("text,category", [("привет", "greeting"), ("спасибо", "thanks"), ("ты кто", "who"),
                                           ("ты сегодня странная", "criticism"), ("мне скучно", "boredom"),
                                           ("пока", "farewell")])
def test_she_answers_small_talk_herself_without_waiting_for_the_model(world, drone, text, category):
    _assistant, _ran, _speaker, _ui, ai, _clock = world
    said = say(world, drone, text)
    assert ai.calls == []  # instant: no model
    assert said in lines_for(drone)[category]


def test_why_does_it_not_work_explains_the_real_failure(world):
    say(world, "j", "открой фотошоп")
    said = say(world, "j", "почему команда не работает")
    assert "Не нашла «фотошоп»" in said and said.split(" ")[0] in " ".join(lines_for("j")["frustration"])


def test_when_nothing_failed_she_asks_instead_of_explaining(world):
    say(world, "j", "открой телеграм")
    said = say(world, "j", "почему команда не работает")
    assert "Последняя команда сработала. Скажите, что именно не так" in said  # J's "вы"
    assert not any(said.startswith(lead) for lead in lines_for("j")["frustration"])  # no "here is what went wrong"


def test_something_interesting_comes_from_her_checked_lines_and_real_questions_go_to_the_model(world):
    _assistant, _ran, _speaker, _ui, ai, _clock = world
    said = say(world, "uzi", "расскажи что-нибудь интересное")
    assert said in lines_for("uzi")["conversation"] and ai.calls == []  # small local models invented facts for this
    say(world, "uzi", "что такое чёрная дыра")
    assert ai.calls == ["что такое черная дыра"]  # a real question: the model, in her persona (ё normalised)
    assert ai.character_id == "uzi"


def test_a_clarifying_question_gets_her_lead_in(world):
    assistant, *_ = world
    assistant.set_character(BY_ID["cyn"])
    assistant.on_final("син поставь таймер")
    asked = assistant.ui.bubbles[-1][1]
    assert asked.endswith("На сколько поставить таймер?") and asked != "На сколько поставить таймер?"


# ------------------------------------------------------------------ 6. emotions


def test_the_same_event_is_felt_through_each_character():
    clock = Clock()
    felt = {}
    for drone in DRONES:
        r = Reactions(clock)
        r.set_character(BY_ID[drone])
        felt[drone] = r.feel("failure")
    assert felt["uzi"] == "annoyed" and felt["n"] == "concerned" and felt["cyn"] == "neutral"


def test_a_mood_fades_and_shows_in_eyes_pace_and_prompt():
    clock = Clock()
    r = Reactions(clock)
    r.set_character(BY_ID["n"])
    r.feel("failure")
    assert r.eyes() == "sad" and r.delivery()[1] > PROFILES["n"].delivery.pause and "тихо и заботливо" in r.mood_note()
    clock.now += MOOD_S + 1
    assert r.emotion() == "neutral" and r.mood_note() == "" and r.eyes() is None


def test_her_mood_shows_in_the_avatars_own_eyes_and_fades(qt, desk_avatar, monkeypatch):
    """Offscreen render of a tiny PNGtuber whose "wide" eyes are red: the mood eyes appear, a missing set falls back to her
    usual eyes without an error, and after a few seconds the mood is gone."""
    import dronedesk.ui.avatar as avatar_module

    clock = [5000.0]
    monkeypatch.setattr(avatar_module, "_now", lambda: clock[0])
    from dronedesk.assistant import State

    desk_avatar.set_animation("full")
    desk_avatar.set_state(State.WAITING)  # awake: asleep, her eyes stay closed and show no mood

    def red(image):
        pixels = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
        b, g, r = pixels[:, 0::4][:, :image.width()], pixels[:, 1::4][:, :image.width()], pixels[:, 2::4][:, :image.width()]
        return int(((r > 200) & (g < 60) & (b < 60)).sum())

    assert red(grab(desk_avatar)) == 0
    desk_avatar.react("eyes:wide")
    assert red(grab(desk_avatar)) > 0
    desk_avatar.react("eyes:angry")  # this little model has no angry eyes: her usual ones, no crash
    assert red(grab(desk_avatar)) == 0
    desk_avatar.react("eyes:wide")
    clock[0] += avatar_module.MOOD_EYES_S + 0.5
    assert red(grab(desk_avatar)) == 0


def test_the_eyes_event_reaches_the_avatar(world):
    assistant, *_ = world
    events = []
    assistant.on_event = events.append
    say(world, "uzi", "открой фотошоп")
    assert "eyes:angry" in events


# ------------------------------------------------------------------ 7/8. the model prompt (Qwen and Granite alike)


@pytest.mark.parametrize("model", ["qwen3:1.7b", "granite4.1:3b"])
@pytest.mark.parametrize("drone", DRONES)
def test_the_prompt_carries_her_profile_and_mood_for_any_model(sent, model, drone):
    ai = LocalAI(AiConfig(model=model))
    ai.persona = BY_ID[drone].persona()
    ai.character_id = drone
    ai.mood_note = "Твоё настроение сейчас: раздражена."
    ask(ai, "что такое дерево")
    body = sent.bodies[-1]
    system, question = body["messages"][0]["content"], body["messages"][-1]["content"]
    assert body["model"] == model and body["think"] is False
    assert system.startswith(f"Ты — {BY_ID[drone].name}") and "Действия:" in system  # persona first, the rules still there
    assert "раздражена" in question and "раздражена" not in system  # the changing part goes with the question
    assert len(BY_ID[drone].persona()) < 1600  # short enough for a processor


# ------------------------------------------------------------------ 9. delivery


def test_delivery_stays_within_what_one_voice_can_do():
    for drone in DRONES:
        p = PROFILES[drone]
        assert 0.95 <= p.delivery.speed <= 1.05 and 0.0 <= p.delivery.pause <= 0.5
        for emotion in EMOTIONS:
            assert 0.95 <= p.expression(emotion).speed <= 1.05
    assert PROFILES["cyn"].delivery.pause > PROFILES["j"].delivery.pause > PROFILES["n"].delivery.pause


def test_the_assistant_sets_her_delivery_before_she_speaks(world):
    assistant, _ran, speaker, *_ = world
    delivered = []
    speaker.set_delivery = lambda speed, pause: delivered.append((speed, pause))
    say(world, "cyn", "открой телеграм")
    assert delivered and delivered[-1][1] >= PROFILES["cyn"].delivery.pause


def test_speaker_clamps_the_delivery():
    from dronedesk.speech.tts import Speaker, silence

    speaker = Speaker.__new__(Speaker)
    speaker.set_delivery(3.0, 5.0)
    assert speaker._delivery == (1.1, 0.8)
    assert len(silence(0.25, 24000)) == 6000 and not silence(0.25, 24000).any()


def test_a_prerendered_line_is_used_at_a_nearby_speed(tmp_path):
    from dronedesk.speech.xtts_client import XttsClient, line_key

    voice = tmp_path / "cyn"
    (voice / "lines").mkdir(parents=True)
    audio = np.linspace(-0.1, 0.1, 100, dtype=np.float32)
    np.save(voice / "lines" / f"{line_key('Привет.', 1.0)}.npy", audio)
    client = XttsClient("python-not-started", str(tmp_path), "worker")
    got = list(client.speak("Привет.", str(voice), 0.98))  # the user's speed: used to miss and synthesise again
    assert len(got) == 1 and np.allclose(got[0], audio) and client._proc is None  # from disk, no model started


# ------------------------------------------------------------------ 11. no repeats


@pytest.mark.parametrize("drone", DRONES)
def test_lines_do_not_repeat_soon(drone):
    r = Reactions(Clock(), rng=random.Random(1))
    r.set_character(BY_ID[drone])
    picked = [r.pick("idle") for _ in range(40)]
    window = min(6, len(lines_for(drone)["idle"]) - 1)
    for i in range(len(picked) - window):
        assert len(set(picked[i:i + window + 1])) == window + 1, picked[i:i + window + 1]


# ------------------------------------------------------------------ idle remarks


def test_idle_remarks_are_rare_quiet_and_can_be_switched_off(world):
    assistant, _ran, speaker, ui, _ai, clock = world
    assistant.set_character(BY_ID["v"])
    before = len(ui.bubbles)
    clock.now += 60
    assistant.tick()
    assert len(ui.bubbles) == before  # not yet: a remark waits 15-30 minutes
    clock.now += 31 * 60
    assistant.tick()
    remark = ui.bubbles[-1]
    assert remark[0] == "reply" and remark[1] in lines_for("v")["idle"]
    assert remark[1] not in speaker.said  # shown, not said: ui.idle_voice is off by default
    assistant.tick()
    assert ui.bubbles[-1] == remark  # one, not a stream
    assistant.settings.ui.idle_remarks = False
    clock.now += 31 * 60
    assistant.tick()
    assert ui.bubbles[-1] == remark


def test_no_idle_remark_while_she_is_busy(world):
    assistant, _ran, speaker, ui, _ai, clock = world
    assistant.set_character(BY_ID["uzi"])
    speaker.speaking = True
    assistant._speech_busy = lambda: True
    clock.now += 31 * 60
    before = len(ui.bubbles)
    assistant.tick()
    assert len(ui.bubbles) == before


# ------------------------------------------------------------------ grammar


def test_n_says_the_tools_words_as_a_he():
    assert masculine("Не поняла команду. Записала. Я занята.") == "Не понял команду. Записал. Я занят."
    assert masculine("Программа не открылась. Нет файла.") == "Программа не открылась. Нет файла."  # not about him


def test_the_model_and_the_command_engine_still_get_ordinary_commands(world):
    """Personality never takes a command: a polite command is still the command, and the model is not asked."""
    _assistant, ran, _speaker, _ui, ai, _clock = world
    say(world, "uzi", "открой телеграм пожалуйста")
    assert ran[-1] == ("open", "tg") and ai.calls == []



def test_small_talk_typed_while_she_sleeps_is_said_aloud(world):
    """Found 2026-12-20 driving the real app: "who are you?" typed while she slept was shown but never said."""
    assistant, _ran, speaker, _ui, ai, clock = world
    assistant.set_character(BY_ID["uzi"])
    assistant.sleep()
    before = len(speaker.said)
    clock.now += 30
    assistant.submit("ты кто")
    assert len(speaker.said) == before + 1 and speaker.said[-1] in lines_for("uzi")["who"]
    assert ai.calls == []


def test_put_to_sleep_while_a_command_runs_she_stays_quiet(world):
    assistant, _ran, speaker, _ui, _ai, _clock = world
    before = len(speaker.said)
    from dronedesk.assistant import State
    assistant._mine.began_asleep = False
    assistant.state = State.SLEEPING  # what a sleep in the middle leaves behind
    from dronedesk.tools.base import Result
    assistant._finish(Result.done("Готово."))
    assert len(speaker.said) == before
