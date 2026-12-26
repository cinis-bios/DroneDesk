"""Hidden events: the Murder Drones world inside the assistant, and the one place that decides how often any of it shows.

What it adds (the lines are in dronedesk/voicelines/hidden.py, each traced to the character documents):

- answers to phrases the command engine does not know: what she thinks of another drone, the Absolute Solver, Tessa,
  Nori, Khan, Lizzy, Thad ("about"); the world (humans, Copper 9, the colony, JCJenson, the drones); themes of the
  documents (dogs, the JCJenson pen, V's glasses, the basement, the railgun...); odd requests ("свари кофе");
- a short dialogue chain per drone, two or three steps, started by its own phrase;
- moments the session creates: the same command a third time, a program opened a third time, five commands in a row
  without a failure, the first command after half an hour away, her name called again and again, the first command
  after one at night; a fifth switch of drone in five minutes, coming back to a drone soon after leaving her, a switch
  in the middle of the work, and a line about the very drone she took over from;
- the time of day: her greeting at night or in the morning, a remark after "который час", fewer and shorter words at
  night; J opens and closes the working day;
- a few words when a song of the show's soundtrack that is about her begins to play (voicelines/songs.py): the user chose
  the song, so it has a switch of its own (`media.song_remarks`) and is not stopped by the minimal mode; text only, at
  most one in five minutes and one about the same song in three hours;
- rare lines (1.5 % of the plain confirmations, 2 % of the greetings), and the weekly count of what was opened through
  her, only when the user switched that count on.

Rules it keeps, in this order:
1. A command always wins. Everything here runs only for a phrase the engine found no command in, or after a command
   ran, as words around its result; the tool's own sentence is never touched.
2. A direct question gets its answer every time: no dice for "что ты думаешь о V?" (only which of her lines).
3. Everything nobody asked for goes through one gate: the master switch (`ui.easter_eggs`), the minimal mode
   (`ui.egg_mode = "minimal"`: answers to direct phrases only), a cooldown per event, at most one extra remark per
   answer, none at night but the night's own one, and said aloud only with `ui.idle_voice`.
4. Nothing leaves the session but the opt-in count (`ui.usage_stats`), which keeps the names of the programs SHE opened
   and how many times, in the data folder; nothing is read from other programs.
5. No language model, no file read after start, no thread, no polling of its own: called by the assistant's events and
   its existing tick.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import random
import re
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)


def system_now() -> dt.datetime:
    """The local time of the system (Windows' own clock and time zone)."""
    return dt.datetime.now()


NIGHT = (23, 5)  # local hours, from - to: fewer and shorter words (avatar.py has the same night)
MORNING = (5, 11)
SHIFT = (9, 18)  # J's working day: opened after 9, closed after 18, on weekdays, once each

RARE_CHANCE = 0.015  # a plain "Готово." becomes one of her rare lines
STARTUP_RARE_CHANCE = 0.02
SWITCH_ABOUT_CHANCE = 0.7  # a new drone speaks of the one she took over from (her other line otherwise)
GLANCE_GAP_S = 2700.0  # one remark about the screen in 45 minutes at most (docs/IDEAS_PLAN.md item 10)
GLANCE_SAME_S = 3 * 3600.0  # and one about the same kind of window in three hours
LATE = (2, 5)  # "still awake at 3 a.m.": local hours
SWITCH_TALK_CHANCE = 0.25  # the drone leaving says her goodbye in her own voice first (docs/IDEAS_PLAN.md item 9)

COOLDOWN_S = {
    "switch_spam": 600.0, "switch_back": 300.0, "switch_midwork": 300.0, "repeat_many": 1800.0, "streak": 3600.0,
    "welcome_back": 7200.0, "called_often": 1800.0, "rare": 3600.0, "chain": 1800.0, "usage_week": 6 * 86400.0,
    "switch_talk": 1800.0, "glance": GLANCE_GAP_S,
}
SWITCH_SPAM = (4, 300.0)  # this many switches within this many seconds
SWITCH_BACK_S = 900.0
MIDWORK_S = 90.0
REPEAT_MANY = (3, 600.0)
APP_AGAIN = 3
STREAK = (5, 900.0)
WELCOME_BACK_S = 1800.0
CALLED_OFTEN = (10, 1800.0)
SONG_GAP_S, SAME_SONG_S = 300.0, 10800.0
CHAIN_TTL_S = 45.0  # an unanswered step is dropped after this; nothing waits for it
MAX_WORDS = 10  # a longer sentence is a real question for the model, not a hidden phrase

GENERIC_SUCCESS = frozenset({"Готово.", "Сделано.", "Выполнено.", "Сделала.", "Ок.", "Хорошо."})

# her body for a hidden moment: the avatar's own reactions (ui/avatar.py react), nothing new is drawn
BODY = {"uzi": "roll", "n": "bounce", "v": "smirk", "j": "tie", "cyn": "stare"}

# ------------------------------------------------------------------ what was said

_LEAD = r"(?:(?:а|ну|слушай|скажи|скажите|кстати)\s+)*"
NAMES: tuple[tuple[str, str], ...] = (
    ("uzi", r"узи|uzi"), ("n", r"n|эн|энн"), ("v", r"v|ви"), ("j", r"j|джей|жей"), ("cyn", r"cyn|цин|син"),
    ("solver", r"(?:абсолютн\w* )?(?:солвер\w*|solver|решател\w*)|absolute solver"), ("tessa", r"тесс\w*|tessa"),
    ("nori", r"нори|nori"), ("khan", r"хан\w*|khan"), ("lizzy", r"лизз?и|lizzy"), ("thad", r"т[еэ]д\w*|thad"),
)
_NAME_ALTS = "|".join(f"(?P<{who}>{alts})" for who, alts in NAMES)
ABOUT = re.compile(
    rf"{_LEAD}(?:что (?:ты |вы )?(?:думаешь|думаете|скажешь|скажете|знаешь|знаете|можешь сказать|расскажешь)|"
    rf"расскажи(?:те)?(?: мне)?|ты (?:знаешь|помнишь)|вы (?:знаете|помните)|как (?:ты |вы )?относишь\w*|"
    rf"как (?:тебе|вам)|кто (?:такая|такой|такие|это|была|был))(?: (?:о|об|обо|про|к|ко|насчет))? (?:{_NAME_ALTS})")
SOLVER_ALONE = re.compile(rf"{_LEAD}(?:абсолютный )?солвер|absolute solver")

WORLD: tuple[tuple[str, str], ...] = (
    ("humans", r"(?:где|куда (?:делись|пропали)) (?:все )?люди|что (?:случилось|стало) (?:с )?(?:людьми|человечеством|землей)|"
               r"(?:люди|человечество) (?:еще )?(?:есть|существуют|остались|живы)|(?:были|остались|есть) ли люди|"
               r"где земля|что с землей"),
    ("copper9", r"(?:что (?:такое|за)|расскажи (?:о|об|про)) (?:планет\w* )?(?:копп?ер\w*|copper)(?: ?9| девять)?|"
                r"где мы (?:находимся|живем)|что (?:это )?за планета"),
    ("colony", r"(?:что (?:такое|за)|расскажи (?:о|об|про)) (?:колони\w*|бункер\w*|три двери)|зачем (?:нужны )?(?:эти )?двери"),
    ("company", r"(?:что (?:такое|за)|кто такие|расскажи (?:о|об|про)) (?:jcjenson|джей ?си ?дженсон\w*)|"
                r"на кого (?:ты |вы )?работаешь|на кого вы работаете|кто (?:твой|ваш) (?:начальник|босс|работодатель)"),
    ("drones", r"(?:что (?:такое|за)|кто такие) (?:дрон\w* убийц\w*|рабоч\w* дрон\w*|дрон\w* разборщик\w*)|ты дрон убийца"),
)
TOPICS: tuple[tuple[str, str], ...] = (
    ("dogs", r"(?:ты )?(?:любишь|нравятся) (?:собак\w*|собачек|щенков)|собак\w*|собачк\w*|(?:золотист\w* )?ретривер\w*|"
             r"хочу собаку|расскажи (?:о|про) собак\w*"),
    ("pen", r"(?:хочешь |дать тебе |держи |дарю |подарить тебе )?(?:фирменн\w* )?ручк\w*(?: jcjenson)?"),
    ("glasses", r"(?:где |зачем тебе |почему )?(?:твои )?очки|ты носишь очки"),
    ("basement", r"(?:что (?:в|там в) )?подвал\w*|(?:расскажи (?:о|про) )подвал\w*"),
    ("railgun", r"(?:расскажи (?:о|про) )?(?:твой |свой )?(?:рельсотрон\w*|рейлган\w*|railgun)"),
    ("handshake", r"(?:секретн\w* )?рукопожати\w*|дай пять"),
    ("sun", r"(?:ты )?(?:любишь|боишься) (?:солнц\w*|свет\w*)|солнце|выйди на солнце"),
    ("oil", r"(?:хочешь |будешь )?масл\w*|ты пьешь масло|(?:хочешь )?(?:выпить|пить)"),
    ("manga", r"(?:ты (?:рисуешь|любишь) )?манг\w*"),
    ("prom", r"(?:расскажи (?:о|про) )?выпускн\w*(?: бал)?|ты (?:была|был) на выпускном"),
    ("gala", r"(?:расскажи (?:о|про) )?(?:гал[аеу]|бал в поместье|поместье)"),
    ("plan", r"(?:какой|какие) (?:у тебя |у вас )?план\w*|(?:у тебя |у вас )?есть план|что (?:ты )?замышляешь"),
)
UNUSUAL: tuple[tuple[str, str], ...] = (
    ("fly", r"(?:ты |вы )?(?:умеешь|можешь|умеете|можете) летать|полетели|полетаем|давай полетаем|у тебя есть крылья"),
    ("food", r"(?:сделай|свари|приготовь|принеси|налей|испеки)(?:те)? (?:мне )?(?:кофе|чай|чаю|бутерброд\w*|поесть|еды|еду|"
             r"пиццу|обед|ужин|завтрак|торт)"),
    ("selfdestruct", r"самоуничтож\w*|взорвись|сломайся|удали себя"),
    ("meaning", r"(?:в )?(?:чем|какой) (?:смысл жизни|в жизни смысл|смысл всего)"),
)
EXPLAIN: tuple[tuple[str, str, str], ...] = (  # (what, phrase, the plain fact: «ты» form; «вы» form below)
    ("timer", r"что такое таймер|как работает таймер|зачем (?:нужен )?таймер",
     "Таймер — это обратный отсчёт: скажи «таймер на 5 минут», и я скажу, когда время выйдет."),
    ("reminder", r"что такое напоминани\w*|как работают напоминани\w*|зачем (?:нужны )?напоминани\w*",
     "Напоминание — это дело на время: скажи «напомни завтра в 9 позвонить», и я напомню в этот момент."),
)
_FORMAL = {"скажи «": "скажите «"}
CHAINS = {  # her own chain and the phrase that starts it
    "uzi": ("railgun", r"расскажи (?:мне )?(?:о|про) (?:свой |твой )?(?:рельсотрон\w*|рейлган\w*)|как ты (?:сделала|собрала) рельсотрон"),
    "n": ("dogs", r"ты любишь собак\w*|(?:у тебя )?(?:какая )?(?:твоя )?любимая порода(?: собак)?|расскажи (?:мне )?(?:о|про) собак\w*"),
    "v": ("secret", r"что ты скрываешь|почему ты (?:такая )?злая|ты (?:правда|на самом деле) злая|какая ты на самом деле"),
    "j": ("quarter", r"(?:отчет|доклад) за квартал|как (?:прошел|идет) квартал|какие (?:у тебя |у вас )?(?:kpi|показатели)|"
                     r"расскажи(?:те)? (?:о|про) (?:свою |вашу )?команд\w*"),
    "cyn": ("dollhouse", r"(?:давай|давайте) поиграем|поиграй(?:те)? со мной|во что (?:ты |вы )?(?:любишь |любите )?играть|"
                         r"(?:хочешь|хотите) поиграть"),
}
STATS_Q = re.compile(rf"{_LEAD}(?:что|какое приложение|какие программы) (?:я )?(?:чаще всего|больше всего) открываю|"
                     rf"моя статистика|статистика (?:использования|приложений)")

_YES = re.compile(r"^(?:да|ага|угу|конечно|давай|давайте|хочу|расскажи|расскажите|ну давай|можно|валяй|ок|окей|yes)\b")
_NO = re.compile(r"^(?:нет|не надо|не нужно|не хочу|неа|не|потом|хватит|стоп)\b")


# ------------------------------------------------------------------ the same phrases in English (ui.language = "en")
# The phrase arrives normalised by commands/english.normalize_en: lower case, contractions spelled out, numbers as digits.

_LEAD_EN = r"(?:(?:so|hey|and|ok|okay|well|by the way|tell me|listen)\s+)*"
NAMES_EN = (
    ("uzi", r"uzi|oozie|uzi doorman"), ("n", r"n|en"), ("v", r"v|vee"), ("j", r"j|jay"), ("cyn", r"cyn|cin|sin"),
    ("solver", r"(?:the )?(?:absolute )?solver"), ("tessa", r"tessa"), ("nori", r"nori|nori doorman"),
    ("khan", r"khan|khan doorman"), ("lizzy", r"lizzy|lizzie"), ("thad", r"thad|tad"),
)
_NAME_ALTS_EN = "|".join(f"(?P<{who}>{alts})" for who, alts in NAMES_EN)
ABOUT_EN = re.compile(
    rf"{_LEAD_EN}(?:what do you think (?:of|about)|what (?:do you|can you) say about|what do you (?:know|remember) about|"
    rf"what can you tell me about|what about|tell me about|talk about|"
    rf"do you know|do you remember|how do you feel about|what is your opinion (?:of|on)|who is|who was|who are|"
    rf"what is|what was|how is|do you like) (?:{_NAME_ALTS_EN})")
SOLVER_ALONE_EN = re.compile(rf"{_LEAD_EN}(?:the )?(?:absolute )?solver")
WORLD_EN: tuple[tuple[str, str], ...] = (
    ("humans", r"where (?:are|did) (?:all )?the (?:humans|people)(?: go)?|what happened to (?:the )?(?:humans|humanity|people|earth)|"
               r"are there (?:any )?(?:humans|people)(?: left)?|are (?:the )?humans (?:still )?alive|where is earth"),
    ("copper9", r"(?:what is|tell me about) (?:the planet )?copper ?9|where are we|where do we live|what planet is this"),
    ("colony", r"(?:what is|tell me about) the (?:colony|bunker|three doors)|why (?:the|all the|are there so many) doors"),
    ("company", r"(?:what is|who is|who are|tell me about) (?:jcjenson|jc jenson)|who do you work for|who is your (?:boss|employer)"),
    ("drones", r"what (?:is|are) (?:a )?(?:murder|disassembly|worker) drones?|are you a murder drone"),
)
TOPICS_EN: tuple[tuple[str, str], ...] = (
    ("dogs", r"do you like dogs|dogs|a dog|puppies|golden retrievers?|i want a dog|tell me about dogs"),
    ("pen", r"(?:do you want |here is |have |i have )?a (?:branded |company |jcjenson )?pen|(?:the |a )?(?:branded |jcjenson )?pen"),
    ("glasses", r"(?:where are |why do you wear )?(?:your )?glasses|do you wear glasses"),
    ("basement", r"(?:what is in |tell me about )?the basement|basement"),
    ("railgun", r"(?:tell me about )?(?:your |the )?railgun"),
    ("handshake", r"(?:the |a |your )?secret handshake|high five|give me five"),
    ("sun", r"do you (?:like|hate|fear) the sun|are you afraid of the sun|the sun|sunlight|go out in the sun"),
    ("oil", r"(?:do you want |would you like |want )?(?:some )?oil|do you drink oil|(?:do you )?want a drink"),
    ("manga", r"(?:do you (?:draw|like|read) )?manga"),
    ("prom", r"(?:tell me about )?(?:the )?prom|were you at (?:the )?prom"),
    ("gala", r"(?:tell me about )?(?:the )?gala|the ball at the manor|the manor"),
    ("plan", r"what is your plan|what are your plans|do you have a plan|what are you plotting|what are you up to"),
)
UNUSUAL_EN: tuple[tuple[str, str], ...] = (
    ("fly", r"(?:can you |do you )?fly|let us fly|fly with me|do you have wings|have you got wings"),
    ("food", r"(?:make|cook|bring|brew|get|pour) me (?:a |some )?(?:coffee|tea|sandwich|food|pizza|lunch|dinner|breakfast|cake)"),
    ("selfdestruct", r"self ?destruct|explode|blow (?:yourself )?up|delete yourself|break yourself"),
    ("meaning", r"what is the meaning of life|what is the point of (?:it all|life)|the meaning of life"),
)
EXPLAIN_EN: tuple[tuple[str, str, str], ...] = (
    ("timer", r"what is a timer|how (?:does|do) (?:a |the )?timers? work|why (?:do i need |use )?a timer",
     "A timer is a countdown: say “set a timer for 5 minutes” and I'll tell you when the time is up."),
    ("reminder", r"what is a reminder|how (?:does|do) (?:a |the )?reminders? work|why (?:do i need |use )?(?:a )?reminders?",
     "A reminder is something to do at a set time: say “remind me tomorrow at 9 am to call” and I'll remind you then."),
)
CHAINS_EN = {
    "uzi": ("railgun", r"tell me about your railgun|how did you (?:make|build) (?:the |your )?railgun"),
    "n": ("dogs", r"do you like dogs|what is your favou?rite (?:dog )?breed|tell me about dogs"),
    "v": ("secret", r"what are you hiding|why are you so mean|are you really (?:evil|mean)|what are you really like"),
    "j": ("quarter", r"(?:the )?quarterly report|how is the quarter going|how was the quarter|what are your kpis|"
                     r"tell me about your team"),
    "cyn": ("dollhouse", r"let us play|play with me|what do you like to play|do you want to play|wanna play"),
}
STATS_Q_EN = re.compile(rf"{_LEAD_EN}(?:what (?:do i|app do i|programs do i) open (?:the )?most|my (?:usage )?stats|"
                        rf"my statistics|usage statistics)")
_YES_EN = re.compile(r"^(?:yes|yeah|yep|yup|sure|of course|ok|okay|go on|go ahead|tell me|please|show me|open it|i do|"
                     r"i want to|why not|absolutely|definitely)\b")
_NO_EN = re.compile(r"^(?:no|nope|nah|not now|not really|never mind|nevermind|maybe later|later|stop|enough)\b")


def _tables() -> dict:
    """The phrase tables of the current language."""
    from . import i18n

    if i18n.en():
        return {"lead": _LEAD_EN, "names": NAMES_EN, "about": ABOUT_EN, "solver": SOLVER_ALONE_EN, "world": WORLD_EN,
                "topics": TOPICS_EN, "unusual": UNUSUAL_EN, "explain": EXPLAIN_EN, "chains": CHAINS_EN, "stats": STATS_Q_EN,
                "yes": _YES_EN, "no": _NO_EN}
    return {"lead": _LEAD, "names": NAMES, "about": ABOUT, "solver": SOLVER_ALONE, "world": WORLD, "topics": TOPICS,
            "unusual": UNUSUAL, "explain": EXPLAIN, "chains": CHAINS, "stats": STATS_Q, "yes": _YES, "no": _NO}


def _norm_for(norm: str) -> str:
    """The phrase as the tables of the current language read it."""
    from . import i18n

    if i18n.en():
        from .commands.english import normalize_en

        return normalize_en(norm)
    return norm


def _full(pattern: str, text: str, lead: str = _LEAD) -> bool:
    return re.fullmatch(rf"{lead}(?:{pattern})", text) is not None


# ------------------------------------------------------------------ what it produces

@dataclass
class Beat:
    """One hidden moment: her words, and what her body does with them."""

    text: str
    react: str = ""  # an avatar reaction ("roll", "glitch"...), "" = none
    eyes: str = ""  # an eye set for a few seconds (angry | sad | wide), "" = her mood decides
    question: bool = False  # a chain step: she waits (briefly) for "да" or "нет"
    voice: bool = True  # said aloud; False: the bubble only (an unsolicited line without `ui.idle_voice`)


@dataclass
class _Chain:
    name: str
    step: int
    until: float
    character_id: str


class Usage:
    """The opt-in count of what SHE opened, by name, kept in a small JSON file. Nothing else, nothing from other programs."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.counts: dict[str, int] = {}
        self.since = 0.0
        self.told = 0.0
        if path is not None and path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                self.counts = {str(k): int(v) for k, v in dict(data.get("counts", {})).items()}
                self.since, self.told = float(data.get("since", 0)), float(data.get("told", 0))
            except (ValueError, OSError, TypeError, AttributeError):
                log.warning("usage file unreadable: starting a new count")

    def record(self, label: str, now: float) -> None:
        if not label:
            return
        self.since = self.since or now
        self.counts[label] = self.counts.get(label, 0) + 1
        self._save()

    def top(self) -> tuple[str, int] | None:
        if not self.counts:
            return None
        label = max(self.counts, key=lambda k: (self.counts[k], k))
        return label, self.counts[label]

    def total(self) -> int:
        return sum(self.counts.values())

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"counts": self.counts, "since": self.since, "told": self.told}, ensure_ascii=False),
                           encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            log.warning("usage file could not be saved")

    def mark_told(self, now: float) -> None:
        self.told = now
        self._save()


class Hidden:
    def __init__(self, settings, reactions, clock: Callable[[], float],
                 local_now: Callable[[], dt.datetime] | None = None, rng: random.Random | None = None,
                 usage: Usage | None = None) -> None:
        self.settings = settings
        self.reactions = reactions
        self.clock = clock
        self.local_now = local_now or (lambda: system_now())  # looked up at each call: the tests pin the hour
        self.rng = rng or random.Random()
        self.usage = usage
        self.chain: _Chain | None = None
        self._fired: dict[str, float] = {}
        self._said: dict[str, list[str]] = {}  # about a song, so that the same words do not come twice in a row
        self._once: set[str] = set()  # "once per session" / "once per day" keys
        self._switches: deque[float] = deque(maxlen=16)
        self._left: dict[str, float] = {}  # drone id -> when she was last left for another
        self._calls: deque[tuple[str, float]] = deque(maxlen=32)  # (tool + params, when)
        self._opened: dict[str, int] = {}  # label -> times opened this session
        self._streak: list[float] = []
        self._called: deque[float] = deque(maxlen=CALLED_OFTEN[0])
        self._pending_tail = ""  # a remark waiting for the next answer (her name called often)
        self._last_seen = clock()
        self._gap = 0.0  # how long it was quiet before the phrase being handled
        self._seen_any = False
        self._last_command = -1e9
        self.session = {"commands": 0, "failed": 0}

    # -------------------------------------------------------------- switches

    @property
    def ui(self):
        return self.settings.ui

    def enabled(self) -> bool:
        return bool(getattr(self.ui, "easter_eggs", True))

    def unsolicited(self) -> bool:
        """May she say something nobody asked for? Not with the eggs off, not in the minimal mode."""
        return self.enabled() and getattr(self.ui, "egg_mode", "full") != "minimal"

    def night(self, hour: int | None = None) -> bool:
        if not getattr(self.ui, "night_quiet", True):
            return False
        hour = self.local_now().hour if hour is None else hour
        return hour >= NIGHT[0] or hour < NIGHT[1]

    def _voice(self) -> bool:
        return bool(getattr(self.ui, "idle_voice", False)) and not self.night()

    def _ready(self, key: str, cooldown: float | None = None) -> bool:
        wait = COOLDOWN_S.get(key.split(":", 1)[0], 0.0) if cooldown is None else cooldown
        return self.clock() - self._fired.get(key, -1e12) >= wait

    def _fire(self, key: str) -> None:
        self._fired[key] = self.clock()

    @property
    def _id(self) -> str:
        return self.reactions.character_id

    def _has(self, category: str) -> bool:
        return bool(self.reactions.lines.get(category))

    def _pick(self, category: str) -> str:
        return self.reactions.pick(category) if self._has(category) else ""

    def _formal(self, text: str) -> str:
        profile = self.reactions.profile
        if profile is not None and profile.formal:
            for informal, formal in _FORMAL.items():
                text = text.replace(informal, formal)
        return text

    # -------------------------------------------------------------- direct phrases

    def answer(self, norm: str) -> Beat | None:
        """Her answer to a phrase the command engine knows nothing of, or None (then the small talk and the model as
        before). Deterministic in WHETHER she answers; only her line is picked."""
        norm = _norm_for(norm)
        if not norm or len(norm.split()) > MAX_WORDS or self.reactions.profile is None:
            return None
        t = _tables()
        lead = t["lead"]
        for _what, pattern, fact in t["explain"]:  # a plain explanation is help, not an egg: it stays with the eggs off
            if _full(pattern, norm, lead):
                return Beat(self.reactions.lead("explain", self._formal(fact)) if self._has("explain") else self._formal(fact))
        if t["stats"].fullmatch(norm):
            return Beat(self._stats_answer())
        if not self.enabled():
            return None
        me = self._id
        chain = t["chains"].get(me)
        if chain and _full(chain[1], norm, lead) and self._ready(f"chain:{chain[0]}") and self._has(f"chain@{chain[0]}.1"):
            self._fire(f"chain:{chain[0]}")
            self.chain = _Chain(chain[0], 1, self.clock() + CHAIN_TTL_S, me)
            return Beat(self._pick(f"chain@{chain[0]}.1"), react=BODY.get(me, ""), question=True)
        m = t["about"].fullmatch(norm) or t["solver"].fullmatch(norm)
        if m:
            who = next((name for name, _ in t["names"] if m.groupdict().get(name)), "solver")
            if who == me:
                return Beat(self.reactions.social("who") or self._pick("about_unknown"))
            line = self._pick(f"about@{who}") or self._pick("about_unknown")
            if who == "solver":  # the Solver's name makes the picture jerk and her eyes go wide, whoever she is
                return Beat(line, react="glitch", eyes="wide")
            return Beat(line, react=BODY.get(me, "") if self._has(f"about@{who}") else "")
        for group, table in (("world", t["world"]), ("topic", t["topics"]), ("unusual", t["unusual"])):
            for key, pattern in table:
                if _full(pattern, norm, lead) and self._has(f"{group}@{key}"):
                    return Beat(self._pick(f"{group}@{key}"), react=BODY.get(me, "") if group != "unusual" else "")
        return None

    def chain_reply(self, norm: str) -> Beat | None:
        """The answer to her chain question: the next step, her "no" line, or None (the chain is over and the phrase is
        handled as any other). A command never comes here: the assistant ends the chain when one is matched."""
        chain, self.chain = self.chain, None
        if chain is None or self.clock() > chain.until or chain.character_id != self._id:
            return None
        t, norm = _tables(), _norm_for(norm)
        if t["no"].match(norm):
            return Beat(self._pick(f"chain@{chain.name}.no"))
        if not t["yes"].match(norm) or len(norm.split()) > 4:
            return None  # something else: no forced continuation
        step = chain.step + 1
        line = self._pick(f"chain@{chain.name}.{step}")
        if not line:
            return None
        more = self._has(f"chain@{chain.name}.{step + 1}")
        if more:
            self.chain = _Chain(chain.name, step, self.clock() + CHAIN_TTL_S, chain.character_id)
        return Beat(line, react=BODY.get(self._id, "") if not more else "", question=more)

    def end_chain(self) -> None:
        self.chain = None

    def _stats_answer(self) -> str:
        from . import i18n

        if i18n.en():
            if not getattr(self.ui, "usage_stats", False) or self.usage is None:
                return "I'm not counting anything: the count is off. You can turn it on in the settings, \u201cCount what I open\u201d."
            top = self.usage.top()
            if top is None:
                return "Nothing has been opened through me yet."
            return (f"The most opened through me is {top[0]}: {_times_en(top[1])}. "
                    f"Opened in total: {_times_en(self.usage.total())}.")
        formal = self.reactions.profile is not None and self.reactions.profile.formal
        if not getattr(self.ui, "usage_stats", False) or self.usage is None:
            return ("Я ничего не считаю: подсчёт выключен. Его можно включить в настройках, пункт «Считать, что я открываю»."
                    if not formal else
                    "Подсчёт выключен, я ничего не считаю. Его можно включить в настройках, пункт «Считать, что я открываю».")
        top = self.usage.top()
        if top is None:
            return "Пока ничего не открывали через меня."
        return f"Чаще всего через меня открывают {top[0]}: {_times(top[1])}. Всего открыто: {_times(self.usage.total())}."

    # -------------------------------------------------------------- activity

    def note_phrase(self) -> None:
        """A phrase was handed to her (spoken or typed): how long it was quiet before it."""
        now = self.clock()
        self._gap = now - self._last_seen if self._seen_any else 0.0
        self._last_seen, self._seen_any = now, True

    def note_called(self) -> None:
        """Her name was heard. Called often in a short while: a remark waits for her next answer."""
        now = self.clock()
        self._called.append(now)
        if (len(self._called) == CALLED_OFTEN[0] and now - self._called[0] <= CALLED_OFTEN[1] and self.unsolicited()
                and self._ready("called_often") and self._has("called_often")):
            self._fire("called_often")
            self._pending_tail = self._pick("called_often")
            self._called.clear()

    def note_switch(self, previous_id: str, new_id: str) -> None:
        now = self.clock()
        self._switches.append(now)
        if previous_id:
            self._left[previous_id] = now
        self.end_chain()

    # -------------------------------------------------------------- switching

    def switch_line(self) -> Beat:
        """Her first words as the newly chosen drone: about the many switches, about coming back, about the work she
        steps into, about the drone she took over from, or her plain arrival line."""
        r, now, me = self.reactions, self.clock(), self._id
        body = BODY.get(me, "")
        if not self.enabled():
            return Beat(r.switch_line())
        recent = [t for t in self._switches if now - t <= SWITCH_SPAM[1]]
        if len(recent) >= SWITCH_SPAM[0] and self._ready("switch_spam") and self._has("switch_spam"):
            self._fire("switch_spam")
            return Beat(self._pick("switch_spam"), react="annoyed" if me in ("uzi", "v", "j") else body)
        left = self._left.get(me)
        if (left is not None and now - left <= SWITCH_BACK_S and self._ready(f"switch_back:{me}", COOLDOWN_S["switch_back"])
                and self._has("switch_back")):
            self._fire(f"switch_back:{me}")
            return Beat(self._pick("switch_back"), react=body)
        if now - self._last_command <= MIDWORK_S and self._ready("switch_midwork") and self._has("switch_midwork"):
            self._fire("switch_midwork")
            return Beat(self._pick("switch_midwork"), react=body)
        about = f"avatar_switch@{r.previous_id}" if r.previous_id else ""
        if about and self._has(about) and self.rng.random() < SWITCH_ABOUT_CHANCE:
            return Beat(r.pick(about), react=body)
        return Beat(r.pick("avatar_switch"), react=body)

    def glance(self, kind: str) -> str:
        """Her line when a game or a video has just come to the front ("game" / "video"), or when the user is still at the
        computer at 3 a.m. ("late"); "" when the gate says no. The late one is the night's own line: once a night, shared
        with the night remark after a command, and allowed through the night quiet; the others never at night."""
        if not self.unsolicited():
            return ""
        if kind == "late":
            local = self.local_now()
            key = f"night:{local.date().isoformat()}"
            if not LATE[0] <= local.hour < LATE[1] or key in self._once or not self._has("night_first"):
                return ""
            self._once.add(key)
            return self._pick("night_first")
        category = f"glance@{kind}"
        if self.night() or not self._ready("glance") or not self._ready(f"glance:{kind}", GLANCE_SAME_S) or not self._has(category):
            return ""
        self._fire("glance")
        self._fire(f"glance:{kind}")
        return self._pick(category)

    def switch_talk(self, previous_id: str, recorded: Callable[[str, str], bool]) -> tuple[str, str]:
        """Drones talk to each other (docs/IDEAS_PLAN.md item 9), rarely: the drone leaving says one of her goodbyes, then
        the new one says her line about exactly that drone. Both lines are their own, written for them from the
        documents; the goodbye must be one she has recorded (`recorded(drone_id, line)`), so it is her voice, never a
        stranger's reading. ("", "") when it does not happen: gate, night, a cooldown, the dice, or no such lines."""
        if not previous_id or not self.unsolicited() or self.night() or not self._ready("switch_talk"):
            return "", ""
        from .voicelines import lines_for

        reply_key = f"avatar_switch@{previous_id}"
        if not self._has(reply_key) or self.rng.random() >= SWITCH_TALK_CHANCE:
            return "", ""
        from . import i18n

        goodbyes = [line for line in lines_for(previous_id, "en" if i18n.en() else "ru").get("farewell", ())
                    if recorded(previous_id, line)]
        if not goodbyes:
            return "", ""
        self._fire("switch_talk")
        return self.rng.choice(goodbyes), self.reactions.pick(reply_key)

    # -------------------------------------------------------------- results

    def after(self, tool: str, params: dict, ok: bool, raw: str, framed: str) -> str:
        """The answer to a command, with at most one remark the session earned. `raw` is the tool's own sentence, `framed`
        what her manner already made of it (reactions.present). The fact is never dropped."""
        now = self.clock()
        self._last_command = now
        self.session["commands"] += 1
        self.session["failed"] += not ok
        key = f"{tool}|{sorted((params or {}).items())!r}"
        self._calls.append((key, now))
        label = str((params or {}).get("label", "")) if ok and tool in ("apps.open", "web.open", "apps.open_uri") else ""
        if label:
            self._opened[label] = self._opened.get(label, 0) + 1
            if getattr(self.ui, "usage_stats", False) and self.usage is not None:
                self.usage.record(label, now)
        if ok:
            self._streak = [t for t in self._streak if now - t <= STREAK[1]] + [now]
        else:
            self._streak = []
        gap, self._gap = self._gap, 0.0
        if tool == "briefing.evening" and ok:
            return self._report(framed)
        if not raw:
            return framed
        night = self.night()
        if not self.unsolicited():
            # the eggs are off or minimal: nothing is added; at night her remark after the fact is dropped as well
            return raw if night and framed.startswith(raw) else framed
        # her manner may already have added a remark after the fact: one only, the more particular one wins
        base = raw if framed != raw and framed.startswith(raw) else framed
        tail = self._pending_tail
        self._pending_tail = ""
        if not tail and night:
            today = self.local_now().date().isoformat()
            if 1 <= self.local_now().hour < NIGHT[1] and f"night:{today}" not in self._once and self._has("night_first"):
                self._once.add(f"night:{today}")
                return f"{base} {self._pick('night_first')}".strip()
            return raw if framed.startswith(raw) else framed  # at night: the fact, without her remark
        if not tail and ok and raw in GENERIC_SUCCESS and self.rng.random() < RARE_CHANCE and self._ready("rare") and self._has("rare"):
            self._fire("rare")
            return self._pick("rare")
        if not tail and gap >= WELCOME_BACK_S and self._ready("welcome_back") and self._has("welcome_back"):
            self._fire("welcome_back")
            tail = self._pick("welcome_back")
        if not tail and ok and sum(1 for k, t in self._calls if k == key and now - t <= REPEAT_MANY[1]) == REPEAT_MANY[0] \
                and self._ready("repeat_many") and self._has("repeat_many"):
            self._fire("repeat_many")
            tail = self._pick("repeat_many")
        if not tail and label and self._opened.get(label) == APP_AGAIN and f"app:{label}" not in self._once and self._has("app_again"):
            self._once.add(f"app:{label}")
            tail = self._pick("app_again")
        if not tail and ok and len(self._streak) >= STREAK[0] and self._ready("streak") and self._has("streak"):
            self._fire("streak")
            self._streak = []
            tail = self._pick("streak")
        if not tail and ok and tool == "system.time" and framed == raw:
            tail = self._pick(f"time@{_part_of_day(self.local_now().hour)}")
        return f"{base} {tail}".strip() if tail else framed

    def _report(self, framed: str) -> str:
        """The day's summary, then what this session did (counted here, in memory), then her closing words."""
        done = self.session["commands"] - 1  # not counting the summary itself
        from . import i18n

        if i18n.en():
            fact = f"Commands this session: {done}, of them failed: {self.session['failed']}." if done > 0 else ""
        else:
            fact = f"За эту сессию команд: {done}, из них не получилось: {self.session['failed']}." if done > 0 else ""
        close = self._pick("report_end") if self.enabled() else ""
        return " ".join(part for part in (framed, fact, close) if part)

    # -------------------------------------------------------------- startup and the quiet times

    def startup(self) -> str:
        """Her first words when the application starts, if the time of day or chance has one ("" = her usual)."""
        if not self.enabled():
            return ""
        if self.unsolicited() and self.rng.random() < STARTUP_RARE_CHANCE and self._has("startup_rare"):
            return self._pick("startup_rare")
        hour = self.local_now().hour
        if self.night(hour) and self._has("startup_night"):
            return self._pick("startup_night")
        if MORNING[0] <= hour < MORNING[1] and self._has("startup_morning") and self.rng.random() < 0.5:
            return self._pick("startup_morning")
        return ""

    def ambient(self, idle_s: float, locked: bool) -> Beat | None:
        """Once a minute, while she is idle: J's working day, the weekly count. Only for someone who is there."""
        if not self.unsolicited() or locked or idle_s > 15 * 60 or self.night():
            return None
        now = self.local_now()
        today = now.date().isoformat()
        if self._id == "j" and now.weekday() < 5:
            for key, hour in (("shift_start", SHIFT[0]), ("shift_end", SHIFT[1])):
                if hour <= now.hour < hour + 1 and f"{key}:{today}" not in self._once and self._has(key):
                    self._once.add(f"{key}:{today}")
                    return Beat(self._pick(key), react="tie", voice=self._voice())
        if getattr(self.ui, "usage_stats", False) and self.usage is not None and self.usage.total() >= 5:
            stamp = self.clock()
            if stamp - max(self.usage.told, self.usage.since) >= COOLDOWN_S["usage_week"] + 86400:
                top = self.usage.top()
                self.usage.mark_told(stamp)
                if top is not None:
                    from . import i18n

                    fact = (f"The most opened through me is {top[0]}: {_times_en(top[1])}." if i18n.en() else
                            f"Чаще всего через меня открывают {top[0]}: {_times(top[1])}.")
                    return Beat(self.reactions.lead("usage_week", fact), voice=self._voice())
        return None

    def song(self, title: str) -> Beat | None:
        """A song of the soundtrack began: her words about it, now and then, when it is about her at all."""
        from . import i18n
        from .voicelines import songs

        if not self.enabled() or not getattr(getattr(self.settings, "media", None), "song_remarks", True):
            return None
        move, lines = songs.said_about(self._id, title, "en" if i18n.en() else "ru")
        key = f"song:{self._id}:{songs.plain(title)}"
        if not lines or not self._ready("song", SONG_GAP_S) or not self._ready(key, SAME_SONG_S):
            return None
        told = self._said.setdefault(key, [])
        fresh = [line for line in lines if line not in told] or list(lines)
        line = self.rng.choice(fresh)
        self._said[key] = [line] if len(fresh) == 1 else [*told, line]
        self._fire("song")
        self._fire(key)
        return Beat(line, react=move, voice=False)

    def quiet_now(self) -> bool:
        """Should the remarks nobody asked for (the idle ones, the glitch, "missed you") stay away right now?"""
        return not self.unsolicited() or self.night()


def _part_of_day(hour: int) -> str:
    if hour >= NIGHT[0] or hour < NIGHT[1]:
        return "night"
    if hour < MORNING[1]:
        return "morning"
    return "day" if hour < 17 else "evening"


def _times_en(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def _times(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} раз"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} раза"
    return f"{n} раз"
