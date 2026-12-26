"""The personality at work: which of her lines fits this moment, how a command's result is said in her manner, how she
feels about what just happened, and when (rarely) she says something on her own.

Hard rule: the command itself is never touched. This module only decides WORDS, after the tool has run, and every fact
the tool reported survives word for word (see the category kinds in dronedesk/voicelines). A drone with no library, or a
moment her library does not cover, simply keeps the plain wording.

Cheap on purpose: no model call, no file read after the first use of a drone's library; a few regular expressions and a
random choice that avoids the lines said lately.
"""

from __future__ import annotations

import random
import re
from collections import deque
from dataclasses import dataclass
from typing import Callable

from .profiles import Profile, profile
from .voicelines import CATEGORIES, SLOTS, lines_for

MOOD_S = 120.0  # an emotion fades back to neutral after this long without a new reason
REPEAT_S = 60.0  # the same command again within this long is "a repeat" (the engine already drops one within 2 s)
# Looks, not actions: asked again, the answer is about what is there now, so never "Again? Okay." after it (the user
# asked "what's on the screen" twice and got the remark glued to the answer, 2026-12-25).
LOOKS = frozenset({"screen.read"})
WORK_TAILS = {"reminder.add": "reminder_set", "reminder.complete": "task_done", "tasks.finish": "task_done",
              "files.find": "file_found", "files.search_text": "file_found", "docs.new_word": "document_made",
              "docs.save_summary": "document_made", "slides.new": "document_made", "memory.project": "memory_saved",
              "memory.save": "memory_saved"}
WORK_LEADS = {"briefing.today": "briefing", "briefing.evening": "briefing", "memory.list": "memory_review"}
TAIL_CHANCE = 0.55  # a success gets her remark this often: always would make every answer longer
SUCCESS_GENERIC = frozenset({"Готово.", "Сделано.", "Выполнено.", "Сделала.", "Ок.", "Хорошо."})
UNKNOWN = frozenset({"Не поняла команду.", "Не поняла, что нужно сделать.", "Не поняла, что нужно сделать. Скажи подробнее."})


# ------------------------------------------------------------------ what the user said

_NEG = r"(?<!не )"
SOCIAL: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("frustration", re.compile(r"\b(?:почему|чего|что|зачем)\b.*\bне (?:работа\w*|получа\w*|выходит|открыва\w*|включа\w*|слуша\w*|понима\w*)"
                               r"|\b(?:опять|снова|ничего) не работа\w*|\bне работает\b.*\bпочему\b")),
    ("who", re.compile(r"\b(?:кто ты|ты кто|как тебя зовут|кто ты такая|кто ты такой|что ты такое|представься)\b")),
    ("interesting", re.compile(r"\b(?:расскажи|скажи|поведай)\b.*\b(?:интересн\w*|забавн\w*|любопытн\w*|факт\w*)"
                               r"|\bинтересный факт\b")),
    ("boredom", re.compile(r"\b(?:скучно|скукота|скука|нечего делать|развлеки\w*)\b")),
    ("thanks", re.compile(r"\b(?:спасибо|спасибочки|благодарю|спс|сенкс|thanks|thank you)\b")),
    ("criticism", re.compile(r"\b(?:тупая|тупой|тупица|тупишь|глуп\w*|дура|дурак|дурочка|дурацк\w*|бесполезн\w*|ужасн\w*|"
                             r"отстой\w*|бесишь|надоел\w*|кошмарн\w*|странн\w*|плохо работаешь|медленн\w*|никч[её]мн\w*)\b"
                             r"|\bне (?:молодец|умница|умничка)\b")),
    ("compliment", re.compile(_NEG + r"\b(?:молодец|умница|умничка|классн\w*|крут\w*|лучш(?:ая|ий|е всех)|хорош(?:ая|ий|енькая)|"
                              r"прекрасн\w*|красив\w*|гениальн\w*|супер|мил(?:ая|ый|ашка)|чудесн\w*|замечательн\w*|"
                              r"люблю тебя|обожаю тебя)\b")),
    ("farewell", re.compile(r"^(?:ну )?(?:пока\w*|до свидания|до встречи|до завтра|увидимся|бывай|прощай|спокойной ночи)\b")),
    ("greeting", re.compile(r"^(?:привет\w*|здравствуй\w*|здорово|хай|хелло\w*|салют|йо|добр\w+ (?:утро|день|вечер)|"
                            r"доброе утро)\b|^(?:как дела|как ты|как поживаешь|как настроение)(?: (?:у тебя|сегодня|там))?$")),
)
SOCIAL_EN: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("frustration", re.compile(r"\b(?:why|how come)\b.*\b(?:not|doesnt|does not|dont|do not|isnt|is not|wont|will not|cant|cannot)\b"
                               r".*\b(?:work\w*|open\w*|listen\w*|understand\w*|play\w*)|\b(?:still|again|nothing) (?:is )?not working\b|"
                               r"\bit (?:does not|doesnt) work\b")),
    ("who", re.compile(r"\b(?:who are you|what are you|what is your name|introduce yourself|whats your name)\b")),
    ("interesting", re.compile(r"\b(?:tell me|say) (?:something|a fact|an?) ?(?:interesting|fun|funny|cool)?(?: fact)?\b"
                               r"|\b(?:fun|interesting|random) fact\b")),
    ("boredom", re.compile(r"\b(?:i am bored|im bored|bored|so boring|entertain me|nothing to do)\b")),
    ("thanks", re.compile(r"\b(?:thanks|thank you|thank u|thx|cheers|much appreciated)\b")),
    ("criticism", re.compile(r"\b(?:stupid|dumb|idiot|useless|terrible|awful|bad (?:assistant|bot|job)|you suck|annoying|"
                             r"slow|lame|worthless|hate you)\b")),
    ("compliment", re.compile(r"(?<!not )\b(?:good job|well done|great job|nice job|nice work|good girl|good boy|you are (?:the )?best|"
                              r"you are (?:great|awesome|amazing|cool|smart|cute|wonderful)|awesome|amazing|love you|"
                              r"you rock|perfect|brilliant)\b")),
    ("farewell", re.compile(r"^(?:(?:ok|okay) )?(?:goodbye|bye|bye bye|see you|see ya|later|good night|farewell|take care)\b")),
    ("greeting", re.compile(r"^(?:hi|hello|hey|hiya|howdy|good (?:morning|afternoon|evening)|yo|greetings)\b(?: there)?$|"
                            r"^(?:how are you|how is it going|how are things|how do you do|whats up|what is up)(?: today)?$")),
)
_SOCIAL_MAX_WORDS = 9  # a long sentence that happens to contain "хорошо" is a question for the model, not a compliment

EVENT_OF = {"frustration": "frustration", "who": "greeting", "boredom": "boredom", "thanks": "thanks",
            "criticism": "criticism", "compliment": "compliment", "farewell": "farewell", "greeting": "greeting",
            "interesting": "boredom"}


def classify(norm: str) -> str | None:
    """A short social phrase ("спасибо", "ты кто?", "мне скучно"): its kind, or None. Only asked when the command engine
    found no command in the phrase, so it can never take a command away."""
    if not norm or len(norm.split()) > _SOCIAL_MAX_WORDS:
        return None
    from . import i18n

    if i18n.en():
        from .commands.english import normalize_en

        norm = normalize_en(norm)
    for kind, pattern in (SOCIAL_EN if i18n.en() else SOCIAL):
        if pattern.search(norm):
            return kind
    return None


# ------------------------------------------------------------------ male grammar for N

# The tools speak of the assistant in the feminine ("Записала."). N is a he. The words below are the assistant's own
# verbs (found by scanning the tools' replies); "файла", "сначала", a program that "не открылась" are not about her.
_MASCULINE = {
    "нашла": "нашёл", "поняла": "понял", "забыла": "забыл", "отменила": "отменил", "открыла": "открыл", "записала": "записал",
    "создала": "создал", "добавила": "добавил", "услышала": "услышал", "запомнила": "запомнил", "дописала": "дописал",
    "удалила": "удалил", "скопировала": "скопировал", "напечатала": "напечатал", "поставила": "поставил",
    "отправила": "отправил", "отметила": "отметил", "остановила": "остановил", "уточнила": "уточнил", "сделала": "сделал",
    "делала": "делал", "сказала": "сказал", "проверила": "проверил", "нажала": "нажал", "включила": "включил",
    "выключила": "выключил", "сохранила": "сохранил", "свернула": "свернул", "закрыла": "закрыл", "нашлась": "нашёлся",
    "занята": "занят", "готова": "готов", "рада": "рад", "уверена": "уверен", "должна": "должен", "смогла": "смог",
    "могла": "мог", "ответила": "ответил", "ждала": "ждал", "увидела": "увидел", "переключила": "переключил",
    "перевела": "перевёл", "пересказала": "пересказал", "остановилась": "остановился",
    # her journal and memory answers (journal.py, docs/V3_PLAN.md F5/F6)
    "выполнила": "выполнил", "спросила": "спросил", "отказала": "отказал", "запоминала": "запоминал",
}
_MASC_RE = re.compile(r"(?<![А-Яа-яЁё])(" + "|".join(sorted(_MASCULINE, key=len, reverse=True)) + r")(?![А-Яа-яЁё])",
                      re.IGNORECASE)


def masculine(text: str) -> str:
    """"Не поняла команду." -> "Не понял команду."; the capital of the first letter is kept."""
    def swap(m: re.Match[str]) -> str:
        word = m.group(1)
        new = _MASCULINE[word.lower()]
        return new[0].upper() + new[1:] if word[0].isupper() else new

    return _MASC_RE.sub(swap, text)


# ------------------------------------------------------------------ mood

@dataclass
class Mood:
    emotion: str = "neutral"
    since: float = 0.0
    reason: str = ""


# The lasting mood (IDEAS_PLAN item 3): one number per drone, raised by kindness and lowered by rudeness, drifting back to
# neutral on its own (half of it gone every LASTING_HALF_LIFE_S: a strong mood is back to neutral in about 10 minutes, a
# single word of praise in about 5). It only chooses among recorded lines: where a category has a mood-tagged variant
# ("success~warm"), that one is picked; where it has none, the mood changes nothing. Never a fact, never a model call.
LASTING_MOODS = ("warm", "neutral", "cold", "hyped")
LASTING_HALF_LIFE_S = 240.0
LASTING_LIMIT = 3.0
TREATMENT = {"compliment": 1.0, "thanks": 0.5, "greeting": 0.25, "criticism": -1.25, "frustration": -0.5,
             "hushed": -0.5, "ignored": -0.4}
HYPED_FROM, WARM_FROM, COLD_FROM = 1.75, 0.4, -0.4
_MOOD_WORDS = {"warm": ("тёплое настроение", "in a warm mood"), "cold": ("прохладное настроение", "in a cool mood"),
               "hyped": ("в ударе", "fired up")}


class LastingMood:
    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock = clock
        self._scores: dict[str, tuple[float, float]] = {}  # drone id -> (score, when it was last set)

    def score(self, who: str) -> float:
        value, at = self._scores.get(who, (0.0, 0.0))
        if not value:
            return 0.0
        return value * 0.5 ** (max(0.0, self.clock() - at) / LASTING_HALF_LIFE_S)

    def treat(self, who: str, kind: str) -> str:
        """How she was treated just now ("compliment", "criticism", "ignored"...): the mood it leaves her in."""
        weight = TREATMENT.get(kind, 0.0)
        if who and weight:
            value = max(-LASTING_LIMIT, min(LASTING_LIMIT, self.score(who) + weight))
            self._scores[who] = (value, self.clock())
        return self.mood(who)

    def mood(self, who: str) -> str:
        value = self.score(who)
        if value >= HYPED_FROM:
            return "hyped"
        if value >= WARM_FROM:
            return "warm"
        if value <= COLD_FROM:
            return "cold"
        return "neutral"

    def words(self, who: str) -> str:
        """For the tray: "тёплое настроение" ("" when neutral)."""
        from . import i18n

        pair = _MOOD_WORDS.get(self.mood(who))
        return i18n.T(*pair) if pair else ""


_SOUND = re.compile(r"(?:х+м+|м+-?м+|м+-?х+м+|у+г+у+|а+г+а+|х[аеи](?:-х[аеи])+|х[аеи]+|п+ф+|т+ц+|о+х+|а+х+|э+х+|"
                    r"h+m+|m+-?h+m+|m+-?m+|uh-huh|mhm|ha(?:-ha)+|he(?:-he)+|hee+|heh|pf+t*|ugh|tsk|ah+|oh+|ooh+|uh+)",
                    re.IGNORECASE)


def sound_only(line: str) -> bool:
    """A line that is only a sound: a hum, a laugh, a "hm?". It works when heard, not when read."""
    joined = re.sub(r"[\s.,!?…—–~*]+", " ", line).strip()
    if not joined:
        return False
    return all(_SOUND.fullmatch(w) for w in joined.replace(" - ", "-").split())


class Reactions:
    def __init__(self, clock: Callable[[], float], rng: random.Random | None = None, tail_chance: float = TAIL_CHANCE) -> None:
        self.clock = clock
        self.rng = rng or random.Random()
        self.tail_chance = tail_chance
        self.intensity = 1.0  # 0..1, the user's setting (ui.personality): how much of her manner goes around the facts
        self.character_id = ""
        self.profile: Profile | None = None
        self.lines: dict[str, tuple[str, ...]] = {}
        self.mood = Mood()
        self.lasting = LastingMood(clock)  # per drone; a drone switch keeps each one's own
        self.text_only: Callable[[], bool] = lambda: False  # her words are read, not heard (the assistant sets it)
        self._recent: dict[str, deque[str]] = {}
        self._fail_streak = 0
        self._last_call: tuple[str, str, float] | None = None  # (tool, params, when) of the last command that worked
        self.previous_id = ""  # the drone she took over from, for "avatar_switch@<id>"

    # -------------------------------------------------------------- who

    def set_character(self, character, force: bool = False) -> None:
        """A new drone: her library, her profile; nothing of the previous one's mood or recent lines carries over.
        `force`: the same drone again, in another language (her library is the other language's)."""
        if character.id == self.character_id and not force:
            return
        if force and character.id == self.character_id:
            library = getattr(character, "library", None)
            self.lines = dict(library() if library else getattr(character, "lines", {}) or {})
            self._recent.clear()
            return
        self.previous_id = self.character_id
        self.character_id = character.id
        self.profile = profile(character.id)
        library = getattr(character, "library", None)
        self.lines = dict(library() if library else getattr(character, "lines", {}) or {})
        self.mood = Mood(since=self.clock())
        self._recent.clear()
        self._fail_streak = 0
        self._last_call = None

    @property
    def male(self) -> bool:
        from . import i18n

        return self.profile is not None and self.profile.gender == "m" and not i18n.en()  # English has no gendered verbs

    def own_grammar(self, text: str) -> str:
        return masculine(text) if self.male else text

    # -------------------------------------------------------------- mood

    def feel(self, event: str, reason: str = "") -> str:
        """Something happened: her emotion about it (her profile decides), kept for MOOD_S."""
        if self.profile is None:
            return "neutral"
        emotion = self.profile.reacts.get(event, "neutral")
        self.mood = Mood(emotion, self.clock(), reason or event)
        return emotion

    def treat(self, kind: str) -> str:
        """How the user treated her (see TREATMENT): her lasting mood moves; it fades back by itself."""
        return self.lasting.treat(self.character_id, kind)

    def lasting_mood(self) -> str:
        return self.lasting.mood(self.character_id)

    def emotion(self) -> str:
        if self.clock() - self.mood.since > MOOD_S:
            return "neutral"
        return self.mood.emotion

    def mood_note(self) -> str:
        """One line for the language model about how she feels right now ("" when neutral)."""
        from . import i18n

        emotion = self.emotion()
        if self.profile is None or emotion == "neutral" or i18n.en():  # the moods are worded in Russian: none in English
            return ""
        how = self.profile.expression(emotion).how
        # No reason and no label: a small model repeats what it is told about itself ("сухо, по пунктам:" leaked once).
        return f"(Только для тебя, вслух не называй: отвечай {how}.)"

    def delivery(self) -> tuple[float, float]:
        """(speed factor, pause between sentences in seconds) for what she is about to say."""
        if self.profile is None:
            return 1.0, 0.0
        base = self.profile.delivery
        expression = self.profile.expression(self.emotion())
        speed = max(0.9, min(1.1, base.speed * expression.speed))
        return speed, max(0.0, base.pause + expression.pause)

    def eyes(self) -> str | None:
        return None if self.profile is None else self.profile.expression(self.emotion()).eyes

    # -------------------------------------------------------------- lines

    def pick(self, category: str, **slots: str) -> str:
        """One of her lines for this category, not one of those said lately. "" when she has none. A "slot" category
        only offers lines that keep the fact ({label}, {where}); the placeholders are filled here."""
        placeholder = SLOTS.get(category.split("@", 1)[0])

        def usable(key: str) -> tuple[str, ...]:
            found = self.lines.get(key) or ()
            return tuple(o for o in found if placeholder in o) if placeholder else tuple(found)

        options = ()
        mood = self.lasting_mood() if self.character_id else "neutral"
        if mood != "neutral":
            tagged = f"{category}~{mood}"
            options = usable(tagged)  # her line for this mood, where she has one; none: her usual lines
            if options:
                category = tagged
        options = options or usable(category)
        if not options:
            return ""
        if self.text_only():
            # Read, not heard (docs/V3_PLAN.md Part B): a line that is only a sound ("Хм?", "Mm-hm") means nothing on the
            # screen; her worded lines are used instead. When she has nothing else, the sound is kept as it is written.
            worded = tuple(o for o in options if not sound_only(o))
            options = worded or options
        recent = self._recent.setdefault(category, deque(maxlen=max(1, min(6, len(options) - 1))))
        fresh = [o for o in options if o not in recent] or list(options)
        line = self.rng.choice(fresh)
        recent.append(line)
        for name, value in slots.items():
            line = line.replace("{" + name + "}", value)
        return line

    def switch_line(self) -> str:
        """Her first words as the newly chosen drone; a line about the one she replaces when she has it."""
        if self.previous_id:
            special = self.lines.get(f"avatar_switch@{self.previous_id}")
            if special and self.rng.random() < 0.5:
                return self.pick(f"avatar_switch@{self.previous_id}")
        return self.pick("avatar_switch")

    # -------------------------------------------------------------- results

    def present(self, tool: str, params: dict, ok: bool, say: str) -> str:
        """What she says for a command's result. The tool's own sentence is kept, replaced only where it was generic, or
        rebuilt through a slot that carries the same fact. Also notes how she feels about it."""
        if not say:
            return say
        now = self.clock()
        if self.intensity <= 0.0:  # only the facts: the tool's own sentence, nothing of hers around it
            self._fail_streak = 0 if ok else self._fail_streak + 1
            self.feel("success" if ok else "failure")
            return say
        often = self.tail_chance * self.intensity  # her optional remarks come this often
        if not ok:
            self._fail_streak += 1
            if say in UNKNOWN:
                self.feel("unknown")
                return self.pick("unknown") or say
            again = self._fail_streak >= 2
            self.feel("failure_again" if again else "failure")
            if re.search(r"не подключ|Подключите|отключ[её]н\.", say) and self.lines.get("connector_missing"):
                return f"{say} {self.pick('connector_missing')}".strip()
            tail = self.pick("failure_again" if again else "failure")
            return f"{say} {tail}".strip()
        self._fail_streak = 0
        key = (tool, repr(sorted((params or {}).items())))
        repeated = (bool(tool) and tool not in LOOKS and self._last_call is not None and self._last_call[:2] == key
                    and now - self._last_call[2] <= REPEAT_S)
        self._last_call = (*key, now)
        if repeated:
            self.feel("repeat")
            tail = self.pick("repeat")
            return f"{say} {tail}".strip()
        self.feel("success")
        from . import i18n

        label = str((params or {}).get("label", ""))
        if tool in ("apps.open", "web.open", "apps.open_uri", "files.open_folder") and label and say == f"Открываю {label}.":
            if i18n.en():
                from .i18n_en import label as english_label

                return self.pick("app_launch", label=english_label(label)) or say
            return self.pick("app_launch", label=label) or say
        if tool == "web.search" and say == "Ищу.":
            return self.pick("web_search", where="") or say
        if tool == "web.youtube" and say == "Ищу на YouTube.":
            return self.pick("web_search", where=" on YouTube" if i18n.en() else " на YouTube") or say
        if say == "Включаю." and tool in ("web.youtube", "music.play"):
            return self.pick("music") or say
        if say in SUCCESS_GENERIC:
            return self.pick("success") or say
        work = WORK_TAILS.get(tool)
        if work and self.lines.get(work) and self.rng.random() < often:
            return f"{say} {self.pick(work)}".strip()  # the tool's sentence first, whole; her remark after it
        if tool in WORK_LEADS and self.lines.get(WORK_LEADS[tool]):
            return f"{self.pick(WORK_LEADS[tool])} {say}".strip()
        if tool == "memory.recall" and (params or {}).get("what") != "name" and self.lines.get("memory_review"):
            return f"{self.pick('memory_review')} {say}".strip()  # her review of what she remembers; a name is just said
        if tool.startswith("volume.") and self.rng.random() < often:
            return f"{say} {self.pick('volume')}".strip()
        if tool in ("system.time", "system.date", "system.battery") and self.rng.random() < often:
            return f"{say} {self.pick('system_status')}".strip()
        return say

    def lead(self, category: str, fact: str) -> str:
        """Her short lead-in, then the fact ("Так, уточни. На сколько поставить таймер?")."""
        lead = self.pick(category) if self.intensity > 0.0 else ""
        return f"{lead} {fact}".strip() if lead else fact

    # -------------------------------------------------------------- social

    def social(self, kind: str) -> str:
        """Her answer to a social phrase of this kind ("" when she has none: the model answers instead)."""
        self.feel(EVENT_OF.get(kind, "greeting"))
        category = "conversation" if kind == "interesting" else kind
        return self.pick(category)

    def explain_failure(self, last) -> str:
        """For "почему не работает?": what really happened last, in plain words, after her lead-in."""
        self.feel("frustration")
        formal = self.profile is not None and self.profile.formal
        tell, attempt = ("Скажите", "Попробуйте") if formal else ("Скажи", "Попробуй")
        if last is not None and not last.ok:
            fact = f"В прошлый раз не получилось: {self.own_grammar(last.say)}"
            if last.detail and len(last.detail) <= 90:
                fact += f" Причина: {last.detail}."
            return self.lead("frustration", f"{fact} {attempt} сказать по-другому.")
        # nothing failed: no "here is what went wrong" lead-in, she asks instead
        if last is None:
            fact = self.own_grammar(f"Я пока ничего не делала. {tell}, что нужно, и я попробую.")
        else:
            fact = f"Последняя команда сработала. {tell}, что именно не так, и я попробую иначе."
        return self.lead("confusion", fact)


def has_library(character) -> bool:
    return bool(getattr(character, "lines", None)) and any(k in CATEGORIES for k in character.lines)


def library_for(character_id: str, legacy: dict[str, tuple[str, ...]]) -> dict[str, tuple[str, ...]]:
    """The drone's lines: her library file where she has one, her old lines from characters.py for what it lacks."""
    merged = dict(legacy)
    merged.update(lines_for(character_id))
    return merged
