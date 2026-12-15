"""The English version (ui.language = "en"): English phrases reach the same tools with the same parameters, her questions
take English answers, everything she says or shows is English, her English lines are complete, the clock follows the
setting, and the Russian version is untouched.

MOCKED: tools that would act on the computer are fakes that return the real tools' Russian sentences, so what is tested
is exactly what the English user would hear for them.
"""

import re

import pytest

from dronedesk import i18n
from dronedesk.assistant import Assistant
from dronedesk.characters import BY_ID, ROSTER, voice_for
from dronedesk.commands import english
from dronedesk.commands.engine import Ask, Call, Compound, Engine, NoMatch, Reply, Target
from dronedesk.commands.names import candidates
from dronedesk.config import MODELS_DIR, Settings, VoiceConfig
from dronedesk.i18n_en import translate_sentence
from dronedesk.tools.base import Param, Registry, Result, Risk, Tool
from dronedesk.voicelines import CATEGORIES, SLOTS, lines_for

from test_assistant import Clock, FakeAI, FakeListener, FakeSpeaker, FakeUi

CYRILLIC = re.compile("[А-Яа-яЁё]")
NOW = 1793800000.0
DRONES = ("uzi", "n", "v", "j", "cyn")


@pytest.fixture
def en():
    i18n.set_language("en", "auto")


class Resolver:
    table = {"telegram": Target("app", "tg", "Telegram"), "youtube": Target("url", "https://www.youtube.com", "YouTube"),
             "discord": Target("app", "discord", "Discord"), "браузер": Target("app", "chrome", "Google Chrome"),
             "папку загрузок": Target("folder", "C:/Users/x/Downloads", "Загрузки"),
             "загрузок": Target("folder", "C:/Users/x/Downloads", "Загрузки"),
             "youtube music": Target("url", "https://music.youtube.com", "YouTube Music")}

    def resolve(self, name):
        for c in candidates(name):
            if c in self.table:
                return self.table[c]
        return None

    def has_alias(self, name):
        return False


# ------------------------------------------------------------------ phrases -> tools

CASES = [
    ("open telegram", "apps.open", {"value": "tg"}),
    ("launch the browser", "apps.open", {"value": "chrome"}),
    ("open the downloads folder", "files.open_folder", {"label": "Загрузки"}),
    ("close discord", "apps.close", {"value": "discord"}),
    ("pause", "media.pause", {}),
    ("pause the music", "media.pause", {}),
    ("resume the music", "media.play", {}),
    ("next track", "media.next", {}),
    ("previous song", "media.previous", {}),
    ("what's playing", "media.now_playing", {}),
    ("go to 3:14", "media.seek", {"seconds": 194}),
    ("skip to three minutes fourteen seconds", "media.seek", {"seconds": 194}),
    ("start from minute 27", "media.seek", {"seconds": 1620}),
    ("rewind 10 seconds", "media.seek_relative", {"seconds": -10}),
    ("skip ahead thirty seconds", "media.seek_relative", {"seconds": 30}),
    ("turn the volume down", "volume.change", {"delta": -10}),
    ("volume up", "volume.change", {"delta": 10}),
    ("set the volume to 50", "volume.set", {"level": 50}),
    ("mute", "volume.mute", {"on": True}),
    ("unmute", "volume.mute", {"on": False}),
    ("make the screen darker", "brightness.change", {"delta": -10}),
    ("set brightness to 70", "brightness.set", {"level": 70}),
    ("press control shift escape", "keys.press", {"keys": ["ctrl", "shift", "esc"]}),
    ("minimize the window", "windows.minimize", {}),
    ("switch to the next window", "windows.switch", {}),
    ("new tab", "keys.press", {"keys": ["ctrl", "t"]}),
    ("move the window to the other screen", "windows.other_screen", {}),
    ("pin the window on top", "windows.on_top", {"on": True}),
    ("take a screenshot", "system.screenshot", {}),
    ("what time is it", "system.time", {}),
    ("what's the date", "system.date", {}),
    ("what's slowing down my computer", "system.load", {}),
    ("lock the computer", "system.lock", {}),
    ("how much battery is left", "system.battery", {}),
    ("search the web for borscht recipe", "web.search", {"query": "borscht recipe"}),
    ("find music for focus on youtube", "web.youtube", {"query": "music for focus"}),
    ("play imagine dragons", "web.youtube", {"query": "imagine dragons", "play": True}),
    ("type hello world", "keys.type", {"text": "hello world"}),
    ("send a telegram message to mom saying hi", "telegram.send", {"chat": "mom", "text": "hi"}),
    ("remember YouTube Music as music", "memory.save_alias", {"alias": "music", "label": "YouTube Music"}),
    ("set a timer for 5 minutes", "timer.set", {"seconds": 300, "kind": "timer"}),
    ("set a timer for five minutes", "timer.set", {"seconds": 300}),
    ("timer for half an hour", "timer.set", {"seconds": 1800}),
    ("a 10 minute timer", "timer.set", {"seconds": 600}),
    ("set a timer for an hour and a half", "timer.set", {"seconds": 5400}),
    ("remind me in an hour to call mom", "reminder.add", {"text": "call mom"}),
    ("in ten minutes remind me to turn off the stove", "reminder.add", {"text": "turn off the stove"}),
    ("remind me at 6:30 pm to buy bread", "reminder.add", {"text": "buy bread"}),
    ("remind me to buy bread tomorrow at 9 am", "reminder.add", {"text": "buy bread"}),
    ("cancel the reminder about mom", "reminder.cancel", {"about": "mom"}),
    ("set an alarm for 7:30 am", "timer.set", {"kind": "alarm"}),
    ("wake me up at 6:45", "timer.set", {"kind": "alarm"}),
    ("how much time is left", "timer.status", {}),
    ("what timers do I have", "timer.status", {}),
    ("cancel all timers", "timer.cancel", {"everything": True}),
    ("start the stopwatch", "stopwatch.start", {}),
    ("how much is on the stopwatch", "stopwatch.status", {}),
    ("stop the stopwatch", "stopwatch.stop", {}),
    ("repeat that", "assistant.repeat", {}),
    ("shut down the computer", "system.shutdown", {}),
    ("cancel the shutdown", "system.power_cancel", {}),
    ("quiet mode", "assistant.quiet", {"on": True}),
    ("speak out loud", "assistant.quiet", {"on": False}),
    ("speak louder", "assistant.voice_volume", {"delta": 0.2}),
    ("take a note buy milk", "notes.add", {"text": "buy milk"}),
    ("read my notes", "notes.read", {}),
    ("add a task write the report", "tasks.add", {"text": "write the report"}),
    ("what are my tasks", "tasks.list", {}),
    ("task report done", "tasks.finish", {"about": "report"}),
    ("remember that I love coffee", "memory.remember", {"fact": "i love coffee"}),
    ("what do you know about me", "memory.recall", {}),
    ("forget about coffee", "memory.forget", {"about": "coffee"}),
    ("add a meeting tomorrow at 3 pm with Pete", "schedule.add", {}),
    ("what do I have tomorrow", "schedule.day", {}),
    ("when is my next meeting", "schedule.next", {}),
    ("every day at 9 am remind me to take pills", "reminder.add", {"text": "take pills", "repeat": "daily"}),
    ("on weekdays at 10 am remind me to exercise", "reminder.add", {"repeat": "weekdays"}),
    ("every friday at 6 pm remind me to send the report", "reminder.add", {"repeat": "weekly"}),
    ("switch to V", "assistant.character", {"id": "v"}),
    ("change character to J", "assistant.character", {"id": "j"}),
    ("let me talk to Cyn", "assistant.character", {"id": "cyn"}),
    ("are you real", "assistant.easter", {"key": "real"}),
    ("who is the best", "assistant.easter", {"key": "best"}),
    ("tell me a secret", "assistant.easter", {"key": "secret"}),
    ("sing a song", "assistant.easter", {"key": "sing"}),
    ("go to sleep", "assistant.sleep", {}),
    ("bye", "assistant.sleep", {}),
    ("stop", "assistant.stop", {}),
    ("what can you do", "assistant.help", {}),
    ("create a document called report", "office.new_doc", {"name": "report"}),
    ("create a spreadsheet called expenses", "office.new_sheet", {"name": "expenses"}),
    ("new google doc", "google.new", {"what": "doc"}),
    ("open google drive", "google.home", {"what": "drive"}),
    ("Could you open YouTube, please?", "web.open", {}),
]


@pytest.mark.parametrize("phrase,tool,params", CASES)
def test_english_phrase_reaches_the_same_tool(en, phrase, tool, params):
    outcome = Engine(Resolver(), clock=lambda: NOW).match(phrase)
    assert isinstance(outcome, Call), (phrase, outcome)
    assert outcome.tool == tool, (phrase, outcome)
    for key, value in params.items():
        assert outcome.params.get(key) == value, (phrase, key, outcome.params)


def test_the_web_open_case_is_youtube(en):
    outcome = Engine(Resolver(), clock=lambda: NOW).match("Could you open YouTube, please?")
    assert outcome.params.get("value") == "https://www.youtube.com"


@pytest.mark.parametrize("phrase", ["tell me what a black hole is", "how are you", "what is love", "i think it is fine",
                                    "the weather is nice today", "my mom said hi"])
def test_ordinary_speech_is_no_command(en, phrase):
    assert isinstance(Engine(Resolver(), clock=lambda: NOW).match(phrase), NoMatch)


def test_calculations(en):
    engine = Engine(Resolver(), clock=lambda: NOW)
    assert engine.match("what is twelve plus three times two") == Reply("18.")
    assert engine.match("what's 15 percent of 2000") == Reply("300.")
    assert engine.match("what is five squared") == Reply("25.")
    assert i18n.localize("3 целых 5 десятых.") == "3.5."


def test_two_commands_joined_by_and(en):
    outcome = Engine(Resolver(), clock=lambda: NOW).match("pause and take a screenshot")
    assert isinstance(outcome, Compound)
    assert [c.tool for c in outcome.calls] == ["media.pause", "system.screenshot"]


def test_her_question_takes_an_english_answer(en):
    engine = Engine(Resolver(), clock=lambda: NOW)
    ask = engine.match("set a timer")
    assert isinstance(ask, Ask)
    assert i18n.localize(ask.question) == "How long should the timer be?"
    done = ask.resume("five minutes")
    assert isinstance(done, Call) and done.tool == "timer.set" and done.params["seconds"] == 300
    alarm = engine.match("set an alarm")
    assert isinstance(alarm, Ask)
    assert alarm.resume("7:30 am").params["kind"] == "alarm"


def test_drone_question_takes_an_english_name(en):
    ask = Engine(Resolver(), clock=lambda: NOW).match("switch character")
    assert isinstance(ask, Ask)
    assert i18n.localize(ask.question) == "Which drone: Uzi, V, N, J or Cyn?"
    assert ask.resume("Vee") == Call("assistant.character", {"id": "v"}, intent="assistant.character")


# ------------------------------------------------------------------ the pieces of the bridge

@pytest.mark.parametrize("said,expected", [
    ("twenty five minutes", "25 minutes"), ("one hundred and twenty", "120"), ("seven thirty pm", "7:30 pm"),
    ("What's the time?", "what is the time"), ("Please open YouTube, thanks", "open youtube"),
])
def test_normalising(said, expected):
    assert english.normalize_en(said) == expected


@pytest.mark.parametrize("said,clock", [
    ("7:30 pm", "19:30"), ("7 am", "7:00"), ("noon", "12:00"), ("midnight", "0:00"), ("half past six", "6:30"),
    ("quarter to eight", "7:45"), ("quarter past 9", "9:15"), ("9 at night", "21:00"), ("2 at night", "2:00"),
    ("12 am", "0:00"), ("12 pm", "12:00"), ("6 in the evening", "18:00"), ("10 past 4", "4:10"), ("7:61", None),
])
def test_clock_readings(said, clock):
    assert english.clock_24(english.normalize_en(said)) == clock


@pytest.mark.parametrize("said,ru", [
    ("5 minutes", "5 минут"), ("an hour", "1 часов"), ("half an hour", "30 минут"), ("an hour and a half", "90 минут"),
    ("1 hour 30 minutes", "1 часов 30 минут"), ("2 and a half minutes", "150 секунд"), ("forty seconds", None),
])
def test_durations(said, ru):
    assert english.duration_ru(english.normalize_en(said) if said[0].isalpha() and not said[0].isdigit() else said) == ru \
        or english.duration_ru(said) == ru


@pytest.mark.parametrize("said,ru", [("yes", "да"), ("yeah sure", "да"), ("go ahead", "да"), ("no", "нет"),
                                     ("not now", "нет"), ("the second one", "второй"), ("five minutes", "5 минут"),
                                     ("tomorrow at 9 am", "завтра в 9:00"), ("Jay", "джей"), ("call mom", "call mom")])
def test_answers(said, ru):
    assert english.answer_ru(said) == ru


# ------------------------------------------------------------------ what she says

TRANSLATIONS = [
    ("Готово.", "Done."), ("Не поняла команду.", "I didn't understand that command."),
    ("Открываю Telegram.", "Opening Telegram."), ("Открываю Загрузки.", "Opening Downloads."),
    ("Таймер на 1 час 30 минут запущен.", "Timer set for 1 hour 30 minutes."),
    ("Таймер на 5 минут сработал.", "Your timer for 5 minutes is done."),
    ("Хорошо, напомню через 10 минут: turn off the stove.", "Okay, I'll remind you in 10 minutes: turn off the stove."),
    ("Хорошо, напомню завтра в 21:30: buy bread.", "Okay, I'll remind you tomorrow at 9:30 PM: buy bread."),
    ("Будильник завтра на 7:30.", "Alarm set for 7:30 AM tomorrow."),
    ("Осталось 4 минуты 12 секунд до будильника.", "4 minutes 12 seconds left until the alarm."),
    ("Громкость 40 процентов.", "Volume 40 percent."), ("Звук выключен.", "Sound off."),
    ("Заряд 81 процент, компьютер на зарядке.", "Battery at 81 percent, charging."),
    ("Сегодня суббота, 7 ноября.", "Today is Saturday, November 7."),
    ("Ставлю на 3:14.", "Going to 3:14."), ("Играет «Believer», Imagine Dragons.", "Playing “Believer” by Imagine Dragons."),
    ("Выключить компьютер?", "Shut down the computer?"), ("Скажи «да» или «нет».", "Say “yes” or “no”."),
    ("Отправить в Telegram, чат «mom»: «hi»?", "Send to Telegram, chat “mom”: “hi”?"),
    ("Я помню: пользователя зовут Sardor; i love coffee.", "I remember: your name is Sardor; i love coffee."),
    ("Записала: завтра в 15:00, встреча с Pete.", "Noted: tomorrow at 3:00 PM, meeting with Pete."),
    ("Буду напоминать по будням в 10:00: exercise.", "I'll remind you on weekdays at 10:00 AM: exercise."),
    ("Не нашла «zzz» среди программ, сайтов и папок.", "I couldn't find “zzz” among your programs, sites and folders."),
    ("Секундомер пошёл.", "Stopwatch started."), ("На секундомере 1 минута 5 секунд.", "1 minute 5 seconds on the stopwatch."),
    ("Процессор загружен на 12 процентов, память на 63.", "The processor is at 12 percent, memory at 63 percent."),
    ("Какого дрона: Узи, V, N, J или Cyn?", "Which drone: Uzi, V, N, J or Cyn?"),
]


@pytest.mark.parametrize("ru,expected", TRANSLATIONS)
def test_her_sentences_in_english(en, ru, expected):
    assert i18n.localize(ru) == expected


def test_a_mixed_reply_keeps_her_line_and_translates_the_fact(en):
    assert i18n.localize("Done. You're welcome. Громкость 40 процентов.") == "Done. You're welcome. Volume 40 percent."


def test_an_unknown_russian_sentence_is_never_spoken(en):
    said = i18n.localize("Совершенно новая фраза без перевода.")
    assert said == "I can't say that in English yet."
    assert "Совершенно новая фраза без перевода." in i18n.missed()
    assert i18n.localize("Ещё одна неизвестная фраза.", "error") == "Sorry, that didn't work."
    assert i18n.localize("Готово. Неизвестное продолжение.") == "Done."


def test_russian_is_untouched():
    for ru, _ in TRANSLATIONS:
        assert i18n.localize(ru) == ru


# ------------------------------------------------------------------ the clock

def test_clock_defaults_follow_the_language():
    assert i18n.clock(19, 30) == "19:30"
    i18n.set_language("en", "auto")
    assert i18n.clock(19, 30) == "7:30 PM" and i18n.clock(0, 5) == "12:05 AM" and i18n.clock(12, 0) == "12:00 PM"
    i18n.set_language("en", "24h")
    assert i18n.clock(19, 30) == "19:30"
    assert i18n.localize("Сейчас 19:30.") == "It's 19:30."
    i18n.set_language("ru", "12h")
    assert i18n.clock(19, 30) == "7:30 вечера" and i18n.clock(9, 0) == "9:00 утра" and i18n.clock(2, 0) == "2:00 ночи"


def test_russian_twelve_hour_clock_changes_times_of_day_only():
    i18n.set_language("ru", "12h")
    assert i18n.localize("Сейчас 19:30.") == "Сейчас 7:30 вечера."
    assert i18n.localize("Хорошо, напомню завтра в 9:00: позвонить.") == "Хорошо, напомню завтра в 9:00 утра: позвонить."
    assert i18n.localize("Будильник на 7:30.") == "Будильник на 7:30 утра."
    assert i18n.localize("Ставлю на 3:14.") == "Ставлю на 3:14."  # a position in a video is not a time of day
    assert i18n.localize("Осталось 4:12.") == "Осталось 4:12."


def test_english_time_tool_reads_twelve_hours(en):
    assert i18n.localize("Сейчас 19:30.") == "It's 7:30 PM."
    assert i18n.localize("Сейчас 9:05.") == "It's 9:05 AM."


# ------------------------------------------------------------------ her English lines

CORE = ("startup", "greeting", "wake", "success", "failure", "failure_again", "unknown", "app_launch", "web_search", "music",
        "volume", "system_status", "idle", "compliment", "criticism", "thanks", "who", "boredom", "frustration",
        "confusion", "repeat", "conversation", "farewell", "avatar_switch", "listening", "processing", "delay", "sleep",
        "timer", "alarm", "reminder", "battery_low", "battery_ok", "quiet_on", "quiet_off")
EGG_KEYS = ("real", "best", "secret", "sing", "annoyed", "glitch", "missed", "arrive")


@pytest.mark.parametrize("drone", DRONES)
def test_every_drone_has_a_complete_english_library(drone):
    lines = lines_for(drone, "en")
    for category in CORE:
        assert lines.get(category), (drone, category)
    for other in DRONES:
        if other != drone:
            assert lines.get(f"avatar_switch@{other}"), (drone, other)
    for key in EGG_KEYS:
        assert lines.get(f"egg@{key}"), (drone, key)
    for category, options in lines.items():
        base = category.split("@", 1)[0]
        assert base in CATEGORIES or base == "egg", category
        assert len(set(options)) == len(options), (drone, category, "a line twice")
        for line in options:
            assert not CYRILLIC.search(line), (drone, line)
            assert line == line.strip() and line, (drone, line)
            if base in SLOTS:
                assert SLOTS[base] in line, (drone, category, line)


def test_no_line_is_said_by_two_drones():
    seen = {}
    for drone in DRONES:
        for category, options in lines_for(drone, "en").items():
            for line in options:
                assert line not in seen or category.startswith(("listening", "wake")), (line, seen.get(line), drone)
                seen[line] = drone


SHOW_QUOTES = ("bite me", "robo-jesus", "synergistic liability", "senior informant", "light sip", "sheepish nod",
               "giggle, i am so naughty", "tick tock", "j's awesome", "annoyed expression", "corporate's spoken",
               "lowest body count", "go doors", "the flesh demands", "criss-cross, applesauce", "best monologue ever")


def test_lines_are_her_own_words_not_quotes_from_the_show():
    for drone in DRONES:
        for options in lines_for(drone, "en").values():
            for line in options:
                low = line.lower()
                assert not any(q in low for q in SHOW_QUOTES), (drone, line)


def test_j_calls_the_user_boss_on_success_and_cyn_says_her_actions():
    success = lines_for("j", "en")["success"]
    assert sum("boss" in line for line in success) >= 3
    assert sum("boss" in line for line in success) < len(success)  # not every time
    assert any(re.search(r"\b(?:wave|nod|curtsy|hum|clap)\b", line, re.I) for line in lines_for("cyn", "en")["success"])


def test_n_loves_dogs_in_english_too():
    assert any("dog" in line.lower() or "retriever" in line.lower() for line in lines_for("n", "en")["idle"])


# ------------------------------------------------------------------ the assistant, end to end

def russian_tools():
    """Fakes that answer with the real tools' Russian sentences."""
    ran = []
    r = Registry()

    def tool(tool_id, say, params=None, **kw):
        def run(**p):
            ran.append((tool_id, p))
            return Result.done(say(p) if callable(say) else say)
        r.register(Tool(tool_id, tool_id, run, params or {}, **kw))

    tool("apps.open", lambda p: f"Открываю {p['label']}.", {"value": Param(str), "label": Param(str)})
    tool("web.open", lambda p: f"Открываю {p['label']}.", {"value": Param(str), "label": Param(str)})
    tool("files.open_folder", lambda p: f"Открываю {p['label']}.", {"value": Param(str), "label": Param(str)})
    tool("system.time", "Сейчас 19:30.")
    tool("system.date", "Сегодня суббота, 7 ноября.")
    tool("system.battery", "Заряд 81 процент, компьютер на зарядке.")
    tool("volume.set", lambda p: f"Громкость {p['level']} процентов.", {"level": Param(int, minimum=0, maximum=100)})
    tool("media.pause", "Пауза.")
    tool("system.screenshot", "Скриншот сохранён.")
    tool("timer.set", lambda p: "Таймер на 5 минут запущен." if p.get("kind") == "timer" else "Будильник на 7:30.",
         {"seconds": Param(int), "kind": Param(str), "label": Param(str, required=False)})
    tool("telegram.send", lambda p: f"Отправила в чат «{p['chat']}».", {"chat": Param(str), "text": Param(str)},
         risk=Risk.HIGH, confirm_text=lambda p: f"Отправить в Telegram, чат «{p['chat']}»: «{p['text']}»?")
    return r, ran


@pytest.fixture
def english_world(en):
    registry, ran = russian_tools()
    settings = Settings()
    settings.ui.character = "uzi"
    clock = Clock()
    clock.now = NOW
    speaker, listener, ui = FakeSpeaker(), FakeListener(), FakeUi()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, listener, ui, ai=FakeAI("A black hole is a region light cannot leave."),
                          clock=clock, threaded=False)
    assistant.on_character = lambda _id: None
    assistant.set_character(BY_ID["uzi"])
    assistant.start()
    return assistant, ran, speaker, ui, clock


def settle(assistant, speaker, clock):
    speaker.speaking = False
    assistant.speech_finished()
    clock.now += 30
    assistant.tick()


def test_nothing_russian_is_said_or_shown(english_world):
    assistant, ran, speaker, ui, clock = english_world
    for phrase in ("Uzi, open YouTube", "uzi what time is it", "uzi what's the date", "uzi how much battery is left",
                   "uzi set the volume to 40", "uzi pause", "uzi take a screenshot", "uzi set a timer for 5 minutes",
                   "uzi what can you do", "uzi thanks", "uzi who are you", "uzi tell me what a black hole is",
                   "uzi are you real", "uzi repeat that", "uzi blorp the flibber"):
        assistant.on_final(phrase)
        settle(assistant, speaker, clock)
        clock.now += 5  # the same phrase twice within 2 s is dropped on purpose
    assert ("apps.open", {"value": "https://www.youtube.com", "label": "YouTube"}) in ran or any(t == "web.open" for t, _ in ran)
    assert len(speaker.said) >= 12
    for text in speaker.said:
        assert not CYRILLIC.search(text), text
    for _kind, text in ui.bubbles:
        assert not CYRILLIC.search(i18n.localize(text, _kind)), text
    assert any("7:30 PM" in text for text in speaker.said)
    assert any(text.startswith("I can open programs") for text in speaker.said)


def test_confirmation_in_english(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("uzi send a telegram message to mom saying hi")
    assert any("Send to Telegram" in t for t in speaker.said)
    assert not ran
    assistant.on_final("yes")
    assert ("telegram.send", {"chat": "mom", "text": "hi"}) in ran
    assert any("Sent to the chat “mom”" in t for t in speaker.said)


def test_no_cancels_in_english(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("uzi send a telegram message to mom saying hi")
    assistant.on_final("no")
    assert not ran
    assert speaker.said[-1] == "Okay, I won't."


def test_her_english_name_wakes_her_and_another_drone_does_not(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("Vee, take a screenshot")
    assert not any(t == "system.screenshot" for t, _ in ran)  # V's name does not wake Uzi
    assistant.on_final("hey uzi take a screenshot")
    assert any(t == "system.screenshot" for t, _ in ran)


def test_n_answers_to_n_and_a_weak_and_only_before_a_command(en):
    registry, ran = russian_tools()
    settings = Settings()
    settings.ui.character = "n"
    clock = Clock()
    clock.now = NOW
    speaker, ui = FakeSpeaker(), FakeUi()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), ui, ai=FakeAI(),
                          clock=clock, threaded=False)
    assistant.set_character(BY_ID["n"])
    assistant.start()
    assert assistant._strip_wake("N, pause") == ("strong", "pause")
    assert assistant._strip_wake("hey en pause") == ("strong", "pause")
    assert assistant._strip_wake("and pause")[0] == "weak"
    assistant.on_final("and so it goes on and on")
    assert not ran


def test_switching_drones_in_english(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("uzi switch to V")
    assert assistant.character.id == "v"
    v_lines = {line for k, opts in lines_for("v", "en").items() if k.startswith("avatar_switch") for line in opts}
    assert speaker.said[-1] in v_lines


def test_english_easter_egg(english_world):
    assistant, ran, speaker, ui, clock = english_world
    assistant.on_final("uzi tell me a secret")
    assert speaker.said[-1] in lines_for("uzi", "en")["egg@secret"]


# ------------------------------------------------------------------ voice, settings

def test_voice_of_the_language(tmp_path):
    for drone in DRONES:
        (tmp_path / "rvc" / "en" / BY_ID[drone].rvc).mkdir(parents=True)
        (tmp_path / "rvc" / "en" / BY_ID[drone].rvc / "model.pth").write_bytes(b"x")
    voice = VoiceConfig()
    assert voice_for(BY_ID["uzi"], voice, tmp_path) == (str(tmp_path / "rvc" / "uzi"), 3)
    i18n.set_language("en")
    assert voice_for(BY_ID["uzi"], voice, tmp_path) == (str(tmp_path / "rvc" / "en" / "uzi"), 1)
    assert voice_for(BY_ID["n"], voice, tmp_path) == (str(tmp_path / "rvc" / "en" / "n"), -2)
    voice.rvc_pitch_by_character_en = {"n": 1}
    assert voice_for(BY_ID["n"], voice, tmp_path)[1] == 1
    empty = tmp_path / "none"
    assert voice_for(BY_ID["v"], voice, empty) == (None, 2)  # no English model: the plain base voice


def test_english_models_are_installed():
    for drone in DRONES:
        folder = MODELS_DIR / "rvc" / "en" / BY_ID[drone].rvc
        assert any(folder.glob("*.pth")) and any(folder.glob("*.index")), drone
    assert (MODELS_DIR / "piper" / "en_US-amy-low.onnx").is_file()
    assert (MODELS_DIR / "piper" / "en_US-amy-low.onnx.json").is_file()


def test_speaker_takes_the_english_base_and_rvc_instead_of_xtts():
    from dronedesk.speech.tts import backend_of, base_model

    voice = VoiceConfig(backend="xtts")
    assert base_model(voice).endswith("ru_RU-dmitri-medium.onnx") and backend_of(voice) == "xtts"
    i18n.set_language("en")
    assert base_model(voice).endswith("en_US-amy-low.onnx") and backend_of(voice) == "rvc"
    assert backend_of(VoiceConfig(backend="piper")) == "piper"


def test_settings_keep_language_and_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    s = Settings()
    s.ui.language, s.ui.clock_format = "en", "24h"
    s.save()
    back = Settings.load()
    assert (back.ui.language, back.ui.clock_format) == ("en", "24h")
    assert Settings().ui.language == "ru" and Settings().ui.clock_format == "auto"


def test_settings_dialog_offers_language_and_clock(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONEDESK_DATA_DIR", str(tmp_path))
    from dronedesk.ui.dialogs import SettingsDialog

    s = Settings()
    dialog = SettingsDialog(s, [], "ok", lambda _m: "ready")
    dialog.language.setCurrentIndex(dialog.language.findData("en"))
    dialog.clock_format.setCurrentIndex(dialog.clock_format.findData("12h"))
    dialog.apply()
    assert (s.ui.language, s.ui.clock_format) == ("en", "12h")
    i18n.set_language("en")
    english = SettingsDialog(Settings(), [], "ok", lambda _m: "ready")
    assert english.cancel.text() == "Cancel"


def test_roster_has_english_names_and_calls():
    i18n.set_language("en")
    calls = {c.id: c.call_name for c in ROSTER if c.selectable}
    assert calls == {"uzi": "Uzi", "v": "V", "n": "N", "j": "J", "cyn": "Cyn"}
    assert BY_ID["uzi"].display_name == "Uzi"
    assert "Uzi" in BY_ID["uzi"].persona() and "Answer" not in BY_ID["uzi"].persona()


# ------------------------------------------------------------------ the real tools, in English

HARMLESS = ("timer.", "notes.", "tasks.", "memory.", "schedule.", "stopwatch.", "reminder.", "system.time", "system.date",
            "system.battery", "assistant.", "briefing.")
SWEEP = """set a timer for 5 minutes|set a timer for an hour and a half|how much time is left|what timers do I have
|cancel the timer|set an alarm for 7:30 am|cancel the alarm|remind me in 10 minutes to call mom
|remind me at 6:30 pm to buy bread|remind me tomorrow at 9 am to send the report|every day at 9 am remind me to take pills
|cancel the reminder about mom|cancel the reminder about nothing|take a note buy milk|read my notes|show notes about milk
|add a task write the report|what are my tasks|what is my current task|task report done|task zzz done
|remember that I love coffee|my name is Sardor|what do you know about me|forget about coffee|forget about zzz
|add a meeting tomorrow at 3 pm with Pete|what do I have tomorrow|what is my schedule for friday|when is my next meeting
|cancel the meeting with Pete|start the stopwatch|how much is on the stopwatch|stop the stopwatch|stop the stopwatch
|what time is it|what's the date|how much battery is left|what is twelve plus three times two|what is 7 divided by 2
|what is 5 divided by 0|repeat that|quiet mode|quiet mode|speak out loud|speak louder|speak quieter|are you real
|who is the best|tell me a secret|sing a song|what can you do|forget our conversation|thanks|who are you|I'm bored
|good job|you are useless|hello|why is it not working|tell me something interesting|switch character""".replace("\n", "").split("|")


@pytest.mark.parametrize("drone", DRONES)
def test_the_real_tools_say_nothing_untranslated(en, drone):
    from dronedesk.knowledge import Knowledge
    from dronedesk.schedule import Schedule
    from dronedesk.timers import TimerBook
    from dronedesk.tools import build_registry

    clock = Clock()
    clock.now = NOW
    timers, knowledge, schedule = TimerBook(None, clock), Knowledge(None, clock), Schedule(None, clock)
    registry = build_registry(aliases=None, screenshot_dir=".", timers=timers, knowledge=knowledge, schedule=schedule)
    for tool_id in list(registry._tools):
        if not tool_id.startswith(HARMLESS):
            registry._tools.pop(tool_id)  # nothing here may touch the computer
    settings = Settings()
    settings.ui.character = drone
    speaker = FakeSpeaker()
    assistant = Assistant(settings, Engine(Resolver(), clock=clock), registry, speaker, FakeListener(), FakeUi(),
                          ai=FakeAI("Sure."), clock=clock, threaded=False, timers=timers, schedule=schedule)
    assistant.on_character = lambda _id: None
    assistant.set_character(BY_ID[drone])
    assistant.start()
    before = set(i18n.missed())
    name = BY_ID[drone].en_wake_words[0]
    for phrase in SWEEP:
        assistant.on_final(f"{name} {phrase}")
        speaker.speaking = False
        assistant.speech_finished()
        clock.now += 10
        assistant.tick()
    assert len(speaker.said) >= len(SWEEP) - 5
    assert [t for t in speaker.said if CYRILLIC.search(t)] == []
    assert set(i18n.missed()) - before == set()
    assert not any(t == "Sure." for t in speaker.said[:40]), "a command went to the language model"


def test_apostrophes_survive_the_assistants_own_normalising(en):
    from dronedesk.commands.normalize import normalize

    for said, ru in (("what's the date", "какое сегодня число"), ("what's slowing down my computer", "что грузит компьютер"),
                     ("set an alarm for 7 o'clock", "поставь будильник на 7:00")):
        assert english.to_russian(normalize(said)) == ru


def test_two_different_answers_of_her_own_are_no_repeat():
    from dronedesk.reactions import Reactions

    r = Reactions(clock=lambda: 100.0)
    r.set_character(BY_ID["uzi"])
    r.tail_chance = 0.0
    assert r.present("", {}, True, "Я и так говорю вслух.") == "Я и так говорю вслух."
    assert r.present("", {}, True, "Хорошо, тише.") == "Хорошо, тише."  # not "Опять?": no command was repeated
    first = r.present("volume.set", {"level": 40}, True, "Громкость 40 процентов.")
    again = r.present("volume.set", {"level": 40}, True, "Громкость 40 процентов.")
    assert first == "Громкость 40 процентов." and again != first  # the same command again is still a repeat


# ------------------------------------------------------------------ Word/Excel, files, memory, Google, Yandex, connections

MORE = [
    ("Создала документ «отчёт».", "Created the document “отчёт”."),
    ("Документ «report» открыт в другой программе. Закрой его, и я допишу.",
     "The document “report” is open in another program. Close it and I'll add the text."),
    ("Документов пока нет. Скажи: создай документ.", "There are no documents yet. Say: create a document."),
    ("Добавила строку в «expenses».", "Added a row to “expenses”."),
    ("Строк: 3. Последние: bread, 50.", "Rows: 3. The last ones: bread, 50."),
    ("Не нашла подходящих файлов в папке «Загрузки».", "I couldn't find any matching files in Downloads."),
    ("Нашла несколько: 1) a.docx; 2) b.docx. Какой?", "I found several: 1) a.docx; 2) b.docx. Which one?"),
    ("Нашла: report.docx (изменён 5.11 в 14:30).", "Found: report.docx (changed November 5 at 2:30 PM)."),
    ("Удалить в корзину «old.txt»?", "Move “old.txt” to the Recycle Bin?"),
    ("Переименовать «a.txt» в «b.txt»?", "Rename “a.txt” to “b.txt”?"),
    ("Заменила 3 раз в копии «report (2).docx».", "Replaced 3 times in the copy “report (2).docx”."),
    ("Запомнила проект AeroCash — сайт обменника. Папка: C:/Users/x/aerocash.",
     "Remembered the project AeroCash: сайт обменника. Folder: C:/Users/x/aerocash."),
    ("Проекта «Nori» я не знаю. Скажите: «запомни, что Nori — мой проект …».",
     "I don't know the project “Nori”. Say: “remember that Nori is my project …”."),
    ("Помню 2: проект AeroCash; coffee.", "I remember 2: project AeroCash; coffee."),
    ("Сегодня — напоминания: в 9:00 call mom; открытые задачи (2): report, milk.",
     "Today: reminders: at 9:00 AM call mom; open tasks (2): report, milk."),
    ("Завтра ничего не запланировано, открытых задач нет.", "Tomorrow: nothing planned, no open tasks."),
    ("Итоги дня: выполнено: 2 (a, b); осталось задач: 1 (c).", "Today's results: done: 2 (a, b); tasks left: 1 (c)."),
    ("Подходит несколько: завтра в 9:00 — call mom; сегодня в 18:00 — call dad. Скажите, какое: «отмени напоминание про …».",
     "Several fit: tomorrow at 9:00 AM: call mom; today at 6:00 PM: call dad. Say which one: “cancel the reminder about …”."),
    ("Google Диск не подключён. Подключите аккаунт в меню «Подключения».",
     "Google Drive isn't connected. Connect the account in the “Connections” window."),
    ("Включила: Google Диск, Gmail.", "Turned on: Google Drive, Gmail."),
    ("Не нашла «believer» в Яндекс Музыке.", "I couldn't find “believer” in Yandex Music."),
    ("Включаю Believer.", "Playing Believer."),
    ("Непрочитанных: 5+. Последнее от Anna, 5 декабря в 10:00: «Report».",
     "Unread: 5+. The latest is from Anna, December 5 at 10:00 AM: “Report”."),
    ("Нашла 2: от Anna: «Invoice»; от Bob: «без темы».", "Found 2: from Anna: “Invoice”; from Bob: “no subject”."),
    ("Подготовила черновик ответа для Anna. Отправлю только по вашей команде.",
     "I've drafted a reply to Anna. I'll send it only when you say so."),
    ("Отправить письмо на anna@example.com с темой «Hi»?", "Send the email to anna@example.com with the subject “Hi”?"),
    ("Добавила в Google Календарь: Standup, завтра в 10:00, 30 мин. Пересекается с «Lunch».",
     "Added to Google Calendar: Standup, tomorrow at 10:00 AM, 30 min. It overlaps with “Lunch”."),
    ("Удалить «Standup» на завтра в 10:00?", "Delete “Standup” (tomorrow at 10:00 AM)?"),
    ("Изменить «Standup» на завтра в 11:00?", "Change “Standup” to tomorrow at 11:00 AM?"),
    ("Свободно с 9:00 до 10:30, с 14:00 до 18:00.", "Free from 9:00 AM to 10:30 AM, from 2:00 PM to 6:00 PM."),
    ("На Google Диске нашла 2: plan, изменён 2026-11-01.", "Found 2 on Google Drive: plan, changed 2026-11-01."),
    ("Нашла 3 раз. Первое: …the plan is…", "Found 3 times. The first: …the plan is…"),
    ("Таблица «Budget», листы: Sheet1, Sheet2.", "The spreadsheet “Budget”, sheets: Sheet1, Sheet2."),
    ("«milk» в столбце «item»: 2 из 10.", "“milk” in the column “item”: 2 of 10."),
    ("Добавить строку (bread, 50) в таблицу Google?", "Add the row (bread, 50) to the Google spreadsheet?"),
    ("Когда напомнить: «call mom»?", "When should I remind you about “call mom”?"),
]


@pytest.mark.parametrize("ru,expected", MORE)
def test_the_rest_of_the_tools_in_english(en, ru, expected):
    assert i18n.localize(ru) == expected


PRODUCTIVITY = [
    ("what reminders do I have today", "reminder.list", {"scope": "today"}),
    ("any overdue reminders", "reminder.list", {"scope": "overdue"}),
    ("cancel the last reminder", "reminder.cancel", {"which": "last"}),
    ("snooze it for 15 minutes", "reminder.snooze", {"minutes": 15}),
    ("i did it", "reminder.complete", {}),
    ("what are my tasks for today", "briefing.today", {}),
    ("sum up the day", "briefing.evening", {}),
    ("do I have free time this afternoon", "gcal.free", {"after": 13}),
    ("what services are connected", "connectors.status", {}),
    ("turn on google drive", "connectors.enable", {"name": "google.drive", "on": True}),
    ("disable gmail", "connectors.enable", {"name": "google.gmail", "on": False}),
    ("do I have new emails", "gmail.unread", {}),
    ("find the email from Anna", "google.search_mail", {"query": "from:anna"}),
    ("find emails with a pdf", "google.search_mail", {}),
    ("draft a reply to this email", "gmail.draft_reply", {}),
    ("send the draft", "gmail.send", {}),
    ("read the last email", "gmail.read", {}),
    ("summarize the email", "gmail.summarize", {}),
    ("remember that AeroCash is my project about an exchange site", "memory.project",
     {"name": "aerocash", "description": "an exchange site"}),
    ("what do you remember", "memory.list", {}),
    ("forget the last memory", "memory.delete", {"which": "last"}),
    ("find the file report", "files.find", {"words": "report"}),
    ("find the presentation called pitch", "files.find", {"words": "pitch", "types": [".ppt", ".pptx"]}),
    ("summarize this document", "docs.summarize", {}),
]


@pytest.mark.parametrize("phrase,tool,params", PRODUCTIVITY)
def test_productivity_phrases_in_english(en, phrase, tool, params):
    outcome = Engine(Resolver(), clock=lambda: NOW).match(phrase)
    assert isinstance(outcome, Call) and outcome.tool == tool, (phrase, outcome)
    for key, value in params.items():
        assert outcome.params.get(key) == value, (phrase, key, outcome.params)


def test_turn_off_still_means_the_sound_when_it_is_no_service(en):
    assert Engine(Resolver()).match("turn off the sound") == Call("volume.mute", {"on": True}, intent="volume.mute")
