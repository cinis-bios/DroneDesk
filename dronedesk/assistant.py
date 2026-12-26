"""The assistant: one state machine from heard text to spoken result.

    Спит ──(горячая клавиша / клик)──► Слушаю ◄──(имя «Нори»)── Жду обращения
                                          │
                     команда ─► Выполняю ─┤─► Говорю ─► Слушаю (короткое окно) ─► Жду обращения
                     не команда ─► Думаю ─┘

Qt-free on purpose: the UI subscribes through the Ui protocol, speech and
recognition are injected, so every transition is testable with fakes.
Heavy work (tools, the LLM) runs on one worker thread; the microphone
thread only ever enqueues.
"""

from __future__ import annotations

import difflib
import logging
import queue
import random
import re
import threading
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Protocol

from .ai import LocalAI, Proposal
from .calibration import MAX_LEARNED, NameCalibration
from . import i18n, io_mode
from .i18n import T
from .commands import english
from .commands.engine import Ask, Call, Compound, Engine, NoMatch, Plan, Reply
from .commands.repair import repair
from .commands.normalize import normalize
from .config import Settings
from .idle import presence as _presence
from .agent import catalog as agent_catalog
from .agent.activity import ActivityLog
from .agent.loop import AgentRun, Limits, Turn
from .productivity.permissions import Permissions
from .productivity.plan import Executor, PlanError
from .productivity.plan import check as check_plan
from .hidden import Beat, Hidden, Usage
from .reactions import Reactions, classify
from .tools.base import Access, Registry, Result, Risk

MORNING_FROM_H, MORNING_UNTIL_H = 5, 12  # the automatic morning brief: from her first call after 5 a.m. until noon
IGNORED_AFTER_S = 120.0  # an idle remark of hers with no phrase from the user within this long was ignored
WARM_AGAIN_S = 5.0  # her name in every partial of one phrase warms the models once, not twenty times
IDLE_EVERY_S = (15 * 60.0, 30 * 60.0)  # an idle remark at most this often (random within), and only in a quiet stretch

log = logging.getLogger("dronedesk.assistant")


class State(Enum):
    OFF = "Отключён"
    SLEEPING = "Сплю"
    WAITING = "Жду обращения"
    LISTENING = "Слушаю..."
    THINKING = "Думаю..."
    EXECUTING = "Выполняю команду..."
    SPEAKING = "Говорю"
    ERROR = "Ошибка"


class Ui(Protocol):
    def state_changed(self, state: State) -> None: ...

    def bubble(self, text: str, kind: str) -> None: ...  # kind: heard|partial|reply|status|error|success
    # Optional (docs/V3_PLAN.md Part B): def chat(self, event: dict) -> None, the chat's messages: {"type": "me" | "me_fix" |
    # "her" | "stream", ...}. A Ui without it simply has no chat.


class SpeakerLike(Protocol):
    speaking: bool
    current_text: str

    def say(self, text: str, append: bool = False) -> None: ...

    def stop(self) -> None: ...


class ListenerLike(Protocol):
    def open_mic(self) -> None: ...

    def close_mic(self) -> None: ...

    def reset(self) -> None: ...


_YES = re.compile(r"^(да|ага|угу|конечно|давай|отправляй|отправь|подтверждаю|верно|точно|yes)\b")
_NO = re.compile(r"^(нет|не надо|не нужно|отмена|отмени|не отправляй|стоп|не)\b")
_NEGATION = re.compile(r"\b(?:нет|не|ни|отмена|отмени|стоп|потом|позже|подожди)\b")


_READ_IN_FULL = frozenset({"docs.summarize", "web.summarize", "gmail.summarize", "clipboard.summarize", "clipboard.translate"})  # their detail is the summary itself


def _takes_pieces(ai) -> bool:
    """Whether this model's `ask` can stream pieces to the chat (a stand-in of the tests may not)."""
    import inspect

    try:
        return "on_piece" in inspect.signature(ai.ask).parameters
    except (TypeError, ValueError):
        return False


def is_yes(norm: str) -> bool:
    """A clear yes. "да нет", "ага, не надо", "давай потом" start like one and are not; nor is a long sentence that happens to.
    In English: "yes", "sure", "go ahead"; "yes, no", "sure, not now" are not."""
    if i18n.en():
        t = english.normalize_en(norm)
        return bool(english.YES.match(t)) and not _NEGATION_EN.search(t) and len(t.split()) <= 4
    return bool(_YES.match(norm)) and not _NEGATION.search(norm) and len(norm.split()) <= 3


_NEGATION_EN = re.compile(r"\b(?:no|not|dont|do not|cancel|stop|later|wait|never)\b")
_ALWAYS = re.compile(r"^(?:да\s+)?(?:всегда(?:\s+(?:разрешаю|разрешай|можно|делай))?|разрешаю\s+всегда|разрешай\s+всегда|"
                     r"(?:больше\s+)?не\s+спрашивай(?:\s+(?:больше|меня|об\s+этом|про\s+это))*|"
                     r"(?:перестань|хватит)\s+спрашивать(?:\s+(?:об\s+этом|про\s+это))?)$")
_ALWAYS_EN = re.compile(r"^(?:yes\s+)?(?:always(?:\s+(?:allow(?:\s+it)?|do\s+it|yes))?|allow\s+(?:it\s+)?always|"
                        r"(?:do\s+not|never)\s+ask\s+(?:me\s+)?(?:again|anymore|any\s+more|about\s+(?:it|this|that)(?:\s+again)?)|"
                        r"stop\s+asking(?:\s+(?:me|about\s+(?:it|this|that)))?)$")


def is_always(norm: str) -> bool:
    """"Всегда" / "always" (and "больше не спрашивай" / "don't ask again") to her permission question: yes, and from now
    on without asking (docs/V3_PLAN.md F2). Checked before is_yes: "да, всегда" starts like a plain yes."""
    if i18n.en():
        return bool(_ALWAYS_EN.match(english.normalize_en(norm).strip()))
    return bool(_ALWAYS.match(" ".join(norm.split())))


def is_no(norm: str) -> bool:
    """A no to her question or confirmation ("нет", "не надо"; "no", "cancel", "not now")."""
    if i18n.en():
        t = english.normalize_en(norm)
        return bool(english.NO.match(t))
    return bool(_NO.match(norm))


def is_stop(norm: str) -> bool:
    """"стоп", "хватит"; "stop", "enough", "be quiet": she stops talking at once."""
    if i18n.en():
        return bool(_STOP_WORDS_EN.match(english.normalize_en(norm)))
    return bool(_STOP_WORDS.match(norm))


class AgentAsk(Ask):
    """An agent task waits for the user: a yes/no before an action ("confirm"), or the answer to its question ("ask")."""

    def __init__(self, question: str, run: AgentRun, kind: str) -> None:
        super().__init__(question, None)
        self.run = run
        self.kind = kind


# No keyword hands a request to the agent. The commands go first; the agent takes what they didn't understand, and a
# request of several actions that they read as one ("найди отчёт и открой его" became a file search for "и открой его").
_JOIN = re.compile(r"(?:,\s*|\s+)(?:и потом|и затем|и|а потом|потом|затем|после этого|and then|and|then)\s+|[,;]\s+(?=\S)", re.IGNORECASE)
_DO = re.compile(
    r"^(?:найди|поищи|открой|запусти|покажи|закрой|выключи|включи|поставь|установи|сделай|убавь|прибавь|запиши|добавь|создай|"
    r"напомни|напиши|отправь|перешли|прочитай|прочти|перескажи|перемести|перенеси|переименуй|скопируй|удали|сотри|"
    r"find|search|look|open|launch|start|show|close|quit|turn|set|make|mute|play|pause|note|add|create|write|remind|send|text|"
    r"message|read|summari[sz]e|move|rename|copy|delete|remove)\b", re.IGNORECASE)


def several_actions(text: str) -> bool:
    """True when the words ask for two actions or more: "сделай тише и напомни через час …", "find X, then open it"."""
    parts = [p.strip(" ,.!?").lower() for p in _JOIN.split(text or "")]
    return sum(1 for p in parts if _DO.match(p)) >= 2


# The model may open the browser only when the user said so. Anything else it makes of a phrase (the room, a video that is
# playing, a half-heard sentence) used to become a Google tab each, and a video's own speech then caused the next one.
_WEB_TOOLS = frozenset({"web.search", "web.youtube", "web.open"})
_ASKED_FOR_THE_WEB = re.compile(r"\b(?:найди|найти|поищи|ищи|погугли|загугли|(?:по|за)?гугл\w*|открой|откройте|запусти|включи|поставь|покажи|"
                                r"ютуб\w*|youtube|в интернете|в сети|в браузере|"
                                r"find|search|look (?:it |this |that )?up|google|open|play|show|start|put on)\b")
# The same for notes and tasks: "что думаешь о музыке" used to end up in the notes.
_WRITING_TOOLS = frozenset({"notes.add", "tasks.add"})
_ASKED_TO_WRITE = re.compile(r"\b(?:запи[шс]\w*|запомни\w*|заметк\w*|помет\w*|отмет\w*|добав\w*|сохрани\w*|задач\w*|список|списк\w*|"
                             r"не забыть|не забудь|надо|нужно|note\w*|write|jot|save|remember|record|add|task\w*|list|to do|todo|need to|have to)\b")


_STOP_WORDS = re.compile(r"^(стоп|хватит|замолчи|молчи|помолчи|тихо|достаточно)$")
_GO_ON = re.compile(r"^(?:продолжай|продолжи|продолжаем|дальше|давай дальше|можно|давай|go on|continue|keep going|go ahead|carry on)$")
_STOP_WORDS_EN = re.compile(r"^(stop|enough|shut up|be quiet|quiet|hush|stop talking|that is enough)$")
_CALL_PREFIX = {"ru": ("эй", "привет", "слушай"), "en": ("hey", "hi", "hello", "ok", "okay", "yo")}
# Conjunctions, particles and pronouns that stand in front of a verb in ordinary speech ("и открой", "а включи"): a
# recogniser may well write a name as one of them, but as a way to call her they would wake her in a conversation.
# Prepositions ("для") are not here: nothing in ordinary speech puts one straight in front of a command.
_FUNCTION_WORDS = frozenset("и а но да не ну вот так же бы ли или что как это то мне нам вам его ее их там тут все уже еще "
                            "я ты он она оно мы они".split())
# Words that are not commands alone but start one ("открой" + "ютуб"): a name must not be one of them.
_COMMAND_PROBES = ("ютуб", "телеграм", "музыку", "паузу", "громче", "тише", "скриншот")
_COMMAND_PROBES_EN = ("youtube", "telegram", "the music", "a screenshot", "louder")
_FUNCTION_WORDS_EN = frozenset("the a an and but so or if it is to of in on at for me my you your we he she they this that "
                               "what how why who no yes not do does okay ok well um uh".split())

# Ordinary words both recognisers write for "нори" (measured). They count as her name only in front of a
# phrase that is a real command, so everyday speech with these words never wakes her (settings files
# saved earlier keep their own lists, so these are added in code).
_MISHEARD_NAME = frozenset({"ноль", "норы", "моря", "нури", "норю", "норри", "нарой", "мари", "нари", "нэри", "мори", "норе"})

# A short word that begins like her name ("нои", "нови", "нуре", "ноли"): the recognisers' typical
# misreadings. Counted only in front of a real command (the weak path), never on its own.
_NAME_SHAPED = re.compile(r"н[оуи][а-яё]{0,4}")

VOICE_WAIT_S = 90  # a timer that is due waits this long after the start for the voice to load

HELP_TEXT_EN = (
    "I can open programs, websites and folders, control music and video, the volume and windows, "
    "press keys, take screenshots and remember your own names for things. "
    "I also set timers, reminders and alarms, do sums, tell you the battery level, repeat what I said "
    "and shut down the computer if you confirm. "
    "Try, for example: Uzi, open YouTube."
)
HELP_TEXT = (
    "Я умею открывать программы, сайты и папки, управлять музыкой и видео, громкостью и окнами, "
    "нажимать клавиши, делать скриншоты и запоминать твои названия. "
    "Ещё ставлю таймеры, напоминания и будильник, считаю, говорю заряд батареи, повторяю сказанное "
    "и выключаю компьютер, если подтвердишь. "
    "Скажи, например: Нори, открой ютуб."
)


_ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "two": 1, "three": 2, "four": 3, "первый": 0, "первую": 0, "первое": 0, "первая": 0, "один": 0, "второй": 1, "вторую": 1, "второе": 1, "вторая": 1,
             "два": 1, "третий": 2, "третью": 2, "третье": 2, "третья": 2, "три": 2, "четвертый": 3, "четвертую": 3,
             "четвертое": 3, "четыре": 3}


def pick_option(answer: str, options: list[str]) -> int | None:
    """"второй", "2", "отчёт за май": which of the offered options was meant (None: not clear)."""
    said = normalize(answer)
    digits = re.findall(r"\d+", said)
    if digits and 1 <= int(digits[0]) <= len(options):
        return int(digits[0]) - 1
    for word in said.split():
        if word in _ORDINALS and _ORDINALS[word] < len(options):
            return _ORDINALS[word]
        if word in ("последний", "последнюю", "последнее", "последняя", "last"):
            return len(options) - 1
    hits = [i for i, option in enumerate(options) if said and (said in normalize(option) or normalize(option) in said)]
    return hits[0] if len(hits) == 1 else None


@dataclass(frozen=True)
class _Confirmed:
    """A command the user said "да" to elsewhere (on the phone): run with no question of its own."""

    call: Call


class Assistant:
    countdown_s = 3  # C5: seconds counted down before a risky action runs (tests: 0)
    def __init__(self, settings: Settings, engine: Engine, registry: Registry, speaker: SpeakerLike,
                 listener: ListenerLike | None, ui: Ui, ai: LocalAI | None = None,
                 clock: Callable[[], float] = time.time, threaded: bool = True, latinizer=None, entities=None, presence=None,
                 timers=None, schedule=None, reminders=None) -> None:
        self.settings = settings
        self.engine = engine
        self.registry = registry
        self.speaker = speaker
        self.listener = listener
        self.ui = ui
        self.ai = ai
        from .characters import current  # the chosen drone's words around commands (never the commands themselves)
        self.character = current(settings.ui.character, settings.ui.avatar)
        self._presence = presence or (_presence if threaded else (lambda: (0.0, False)))  # () -> (seconds idle, session locked); a fake in tests
        self._presence_checked = 0.0
        self._held: tuple[str, float, dict] | None = None  # a command that may not be over: (text so far, until, doubtful)
        self._last_submit: tuple[str, float] = ("", -1e9)  # the same command twice in a row is one command
        self._auto_slept = False  # asleep because nobody was there: wakes by itself when the user is back
        self._manual_sleep = False  # asleep because the user said so: the charger being plugged in does not wake her
        self.power_saver = False  # low battery: no listening for the name, only after a click or the hotkey
        self.calibration: NameCalibration | None = None  # the name calibration in progress: it takes every phrase
        self.timers = timers  # timers.TimerBook: what falls due is announced from tick()
        self.schedule = schedule  # schedule.Schedule: meetings and repeating reminders, announced the same way
        services = getattr(registry, "services", None)
        # productivity/reminders.ReminderBook: every "напомни …", said from tick() and shown on the reminder card
        self.reminders = reminders if reminders is not None else (services.reminders if services is not None else None)
        # Who may run what without asking (productivity/permissions.py): deterministic, the model has no say in it
        productivity = getattr(settings, "productivity", None)
        self.permissions = Permissions(getattr(productivity, "grants", ()) or (), getattr(productivity, "rules", None) or {},
                                       on_change=self._rules_changed)
        agent_settings = getattr(settings, "agent", None)
        # Every action, who asked and what came of it (agent/activity.py); the application gives it the database.
        self.activity = ActivityLog(enabled=getattr(agent_settings, "activity_log", True), clock=clock)
        self.brain = None  # the agent's model (agent/brain.py), set by the application; a fake in tests
        self._agent: AgentRun | None = None  # the agent task in hand, if any
        self.step_text = ""  # what she is doing now, for the status line under her (docs/V3_PLAN.md C1)
        self._via = "voice"  # how the request in hand came: "voice" or "text" (typed, a chip) - night text answers in kind
        self._plan_cancel = threading.Event()
        self._deferred: list = []  # reminders that fell due while the user was talking to her: said once that is over
        self._deferred_since = 0.0
        self.on_reminder = None  # set by the application: (reminders.Due) -> show the reminder card
        self._born = clock()
        self._resume: State | None = None  # an announcement from sleep: the state to go back to when it is said
        self._last_spoken = ""  # for "повтори"
        self._say_first = ""  # what the earlier parts of a compound command answered
        # Every command belongs to the thread that handles it: one that was cancelled may still be finishing on its old
        # thread while the next one already runs on a new one (_free_worker).
        self._mine = threading.local()
        self._job_epoch = 0  # bumped by sleep() and by a click on a busy drone: a command begun under an older one is cancelled
        self._handled = 0  # counts the commands handled: the watchdog names the one it gave up on by this number
        self._abandoned: set[int] = set()  # the commands the watchdog gave up on: whatever they still return is never said
        self._running = False  # the worker has a command in hand
        self._talker: object | None = None  # the request the local model is answering: only its own end ends `_generating`
        self.entities = entities  # known names and their spellings (entities.py): stage 4 of the pipeline
        self.on_character = None  # set by the application: (character id) -> load her avatar and persona
        self.on_event = None  # set by the application: (kind) -> the character reacts (timer | alarm | charge)
        self.on_settings = None  # set by the application: a setting changed by voice, save it
        self.watches = None  # watches.Watches, set by the application: folder watches and repeats (docs/V3_PLAN.md F4)
        self.phone = None  # phone.Phone, set by the application: questions answered on the phone (docs/V3_PLAN.md F7)
        self._phone_calls: dict[str, Call] = {}  # question id -> the command waiting for the phone's answer
        self._phone_ready: list[Call] = []  # said "yes" on the phone: run at her next free moment
        self._asked = ""  # the last permission question as asked, without her lead-in: what the phone shows
        self.on_quiet = None  # set by the application: (on) -> save the setting, tick the menu
        self.latinizer = latinizer  # puts English words heard in Russian letters back into Latin (latinize.py)
        self.clock = clock
        self.state = State.SLEEPING
        self.awake_until = 0.0
        self._pending_confirm: Call | None = None
        self._pending_ask: Ask | None = None
        self._cancel_ai = threading.Event()
        self._jobs: queue.Queue[tuple[str, dict] | None] = queue.Queue(maxsize=4)
        self._threaded = threaded
        self.last_result: Result | None = None
        self._lock = threading.RLock()
        self._entered = clock()  # when the current state began: the watchdog measures from here
        self._generating = False  # the local model is still producing sentences
        self._last_busy = -1e9  # last moment anything was being said (for the deaf tail)
        self._listening_shown = False  # "Слушаю..." already shown for this listening spell
        self._heard: tuple[str, dict] = ("", {})  # the last command as heard, with its word readings: for a retry
        self._readings = ("", "")  # the last phrase as the live and the second recogniser read it (hearing check)
        self._recent_said: list[tuple[float, str]] = []  # (when, text) of her own recent speech
        # Her personality at work (reactions.py): her lines, her mood, her pace. Words only, never which command runs.
        self.reactions = Reactions(clock)
        self.reactions.text_only = lambda: not self._voiced()  # read, not heard: a line that is only a sound is left out
        self.reactions.set_character(self.character)
        self.reactions.intensity = self._personality()
        # The hidden events (hidden.py): the drones' world, the dialogue chains, the moments the session creates; the one
        # gate for everything she says unasked. The opt-in count of what she opens is kept only by the real application.
        from .config import data_dir

        self.hidden = Hidden(settings, self.reactions, clock, usage=Usage(data_dir() / "usage.json" if threaded else None))
        self._last_fact: Result | None = None  # the last command's result as the tool wrote it
        self.wall: Callable[[], float] = time.time  # the time of day (the clock above may be a monotonic one)
        self.brief_path = None  # a file keeping the day of the last morning brief (set by the application)
        self._briefed = ""  # that day, "YYYY-MM-DD"
        self._remark_at: float | None = None  # when her last idle remark was shown ("ignored" if nobody answers)
        self._warmed_at = -1e9  # the last time her name sent the resting models back to memory (_warm_models)
        self._last_activity = clock()  # the last phrase heard or answer given: an idle remark waits for a quiet stretch
        self._next_idle = clock() + random.uniform(*IDLE_EVERY_S)
        self._worker: threading.Thread | None = None
        if threaded:
            self._start_worker()

    # ================================================================ state

    def _set(self, state: State) -> None:
        with self._lock:
            if state is self.state:
                return
            self._listening_shown = False
            if state is not State.SPEAKING:
                self._resume = None  # whatever happens next, the announcement's way back no longer applies
            if state in (State.WAITING, State.SLEEPING):
                # Back to rest: a question left open must not stay armed ("да" after she wakes is not an answer to it).
                self._drop_agent_question()
                self._pending_confirm = self._pending_ask = None
            log.info("state %s -> %s", self.state.name, state.name)
            self.state = state
            self._entered = self.clock()
        self.ui.state_changed(state)

    def _speech_busy(self) -> bool:
        """Is anything still being said or waiting to be said?"""
        return bool(getattr(self.speaker, "busy", self.speaker.speaking))

    def is_deaf(self) -> bool:
        """Should the microphone hear nothing right now? True while DroneDesk talks (or is about to,
        or is still composing an answer) and for `echo_guard_s` afterwards. Called from the
        recogniser thread, so it only reads."""
        now = self.clock()
        if self._speech_busy() or self._generating:
            self._last_busy = now
            return True
        return now < self._last_busy + self.settings.wake.echo_guard_s

    def _speak(self, text: str, append: bool = False, force: bool = False) -> None:
        """Every word DroneDesk says goes through here, so what she said can be recognised if it comes back. In quiet mode
        nothing is said (the bubble has it), unless `force`: a timer or an alarm."""
        text = i18n.localize(text)  # in English nothing Russian is ever said (i18n.py)
        self._last_spoken = f"{self._last_spoken} {text}".strip() if append else text  # "повтори" repeats it, aloud or not
        if not io_mode.voice_wanted(self.settings):
            return  # answers are text only: no voice is loaded, the bubble (and the chat) has every word, timers too
        if (self.settings.voice.quiet or not self._speaks_now()) and not force:
            return  # quiet mode, or night text (io.night_text) for a typed request: shown, not said
        now = self.clock()
        self._recent_said = [(t, s) for t, s in self._recent_said if now - t < 15][-6:] + [(now, text)]
        self._last_busy = now
        deliver = getattr(self.speaker, "set_delivery", None)
        if deliver is not None and not append:
            deliver(*self.reactions.delivery())  # her pace and pauses, with her mood in them (same voice model)
            if hasattr(self.speaker, "emotion"):
                self.speaker.emotion = self.reactions.emotion()  # EXPERIMENT: the live Chatterbox voice picks its tone by it
        say = getattr(self.speaker, "say_late", self.speaker.say) if force else self.speaker.say
        say(text, append=append)

    def _morning_due(self) -> bool:
        """The automatic morning brief (calendar.morning_brief): her name alone, the first time today, between 5 a.m. and
        noon, with nothing else going on. Said once a day; asking for it ("доброе утро") counts as that day's."""
        if not getattr(self.settings.calendar, "morning_brief", False) or self.registry.get("briefing.morning") is None:
            return False
        if self._pending_confirm or self._pending_ask or self.state is not State.WAITING:
            return False
        local = time.localtime(self.wall())
        if not MORNING_FROM_H <= local.tm_hour < MORNING_UNTIL_H:
            return False
        return self._brief_day() != time.strftime("%Y-%m-%d", local)

    def _brief_day(self) -> str:
        if not self._briefed and self.brief_path is not None:
            try:
                self._briefed = self.brief_path.read_text(encoding="utf-8").strip()
            except OSError:
                pass
        return self._briefed

    def _mark_briefed(self) -> None:
        self._briefed = time.strftime("%Y-%m-%d", time.localtime(self.wall()))
        if self.brief_path is not None:
            try:
                self.brief_path.write_text(self._briefed, encoding="utf-8")
            except OSError:
                log.info("the morning brief's date could not be kept")

    def _warm_models(self) -> None:
        """She was called: what rests in between (the language model, the voice model) comes back to memory meanwhile.
        Both start at once, each on its own thread (and the voice worker below normal priority, so hearing keeps up);
        neither waits for the other. Her voice comes back even with the language model off: commands are said in it too.
        Her name arrives with every partial of the phrase, so this runs at most once every few seconds."""
        now = self.clock()
        if now - self._warmed_at < WARM_AGAIN_S:
            return
        self._warmed_at = now
        mark = getattr(self.speaker, "note_wake", None)
        if mark is not None:
            mark()  # the log then says how long it was from her name to her first sound
        if self.ai is not None and self.settings.ai.enabled:
            self.ai.warm_up()
        self._warm_voice()

    def _warm_voice(self) -> None:
        warm = getattr(self.speaker, "warm_up", None)
        if warm is not None and self._voiced():
            warm()

    def _personality(self) -> float:
        """0..1 from ui.personality (0..100): how much of her character shows around the facts."""
        try:
            return max(0.0, min(1.0, float(getattr(self.settings.ui, "personality", 100)) / 100.0))
        except (TypeError, ValueError):
            return 1.0

    def set_personality(self, percent: int) -> None:
        """The user changed how much of her character shows (menu: Вид -> Характер)."""
        self.settings.ui.personality = max(0, min(100, int(percent)))
        self.reactions.intensity = self._personality()

    def _show_mood(self) -> None:
        """Her eyes follow her mood for a few seconds (the avatar's own eye sets; none = her usual eyes)."""
        eyes = self.reactions.eyes()
        if eyes and self.on_event is not None:
            self.on_event(f"eyes:{eyes}")

    @property
    def last_said(self) -> str:
        return self._last_spoken

    def _voiced(self, announcing: bool = False) -> bool:
        """Will a reply actually be heard? False while the voice is loading or missing, and in quiet mode (a timer's
        announcement, `announcing`, is said aloud anyway)."""
        if not io_mode.voice_wanted(self.settings):
            return False
        if (self.settings.voice.quiet or not self._speaks_now()) and not announcing:
            return False
        return bool(getattr(self.speaker, "ready", True))

    def _speaks_now(self) -> bool:
        """Is an answer said aloud right now? Night text (io.night_text) makes answers text at night, except the answer
        to a request that was spoken (docs/V3_PLAN.md Part D: "unless you ask by voice")."""
        if io_mode.speaks(self.settings, self.wall):
            return True
        return io_mode.voice_wanted(self.settings) and self._via == "voice" and self._running_job_is_live()

    def _running_job_is_live(self) -> bool:
        """The spoken request is still the one being answered (a timer or an idle remark later is not)."""
        return self._working() or self.state in (State.SPEAKING, State.THINKING, State.EXECUTING) or self._generating

    def _by_name(self) -> bool:
        """Is she listening for her name (the microphone open all the time)? Not when voice wake is off, and not on a
        low battery: then only a click or the hotkey opens the microphone, for `click_window_s`."""
        return self.settings.wake.enabled and not self.power_saver

    def _settle(self) -> None:
        """Work and speech are over: back to waiting, with the short follow-up window still open."""
        if self._resume is not None:  # she only said a timer's words from sleep: back to sleep, the microphone stays shut
            target, self._resume = self._resume, None
            self.awake_until = 0.0
            self._set(target)
            return
        self.awake_until = self.clock() + self.settings.wake.listen_window_s
        if self.listener is not None and getattr(self.listener, "mic_open", True) is False:
            self.listener.open_mic()  # a typed command while she slept: "waiting" with a shut microphone would be a lie
        self._set(State.WAITING if self._by_name() else State.LISTENING)

    @property
    def awake(self) -> bool:
        return self.state in (State.LISTENING, State.THINKING, State.EXECUTING, State.SPEAKING) or (
            self.clock() < self.awake_until
        )

    def start(self) -> None:
        """Begin waiting for the wake word (or, with voice wake off, sleep until the hotkey)."""
        self._manual_sleep = False
        if self.listener is None and not io_mode.hears(self.settings):
            self._set(State.WAITING)  # typing only: no microphone, she simply waits for the next typed line
            return
        if self._by_name() and self.listener is not None:
            self.listener.open_mic()
            self._set(State.WAITING)
        else:
            if self.listener is not None:
                self.listener.close_mic()  # she is told to sleep until a click: the microphone goes with it
            self._set(State.SLEEPING)

    def activate(self) -> None:
        """Click on the avatar or the hotkey: a switch between two modes.

        Waiting for the name -> listening for a command (no name needed, `click_window_s` long).
        Listening for a command -> back to waiting for the name.
        Busy with a command -> that command is cancelled, and she listens for the right one."""
        cancelled = self._working()
        if cancelled:
            log.info("cancelled by a click (%s)", self.state.name)
            self._cancel_work()
        elif self.state is State.LISTENING and not self._pending_confirm and not self._pending_ask:
            self.awake_until = 0.0
            self._listening_shown = False
            self._held = None
            self._set(State.WAITING if self._by_name() else State.SLEEPING)
            if not self._by_name() and self.listener is not None:
                self.listener.close_mic()
            self.ui.bubble(f"Жду «{self.character.call_name}»." if self._by_name() else "Слушаю только по клику.", "status")
            return
        self._manual_sleep = False
        was_talking = self.speaker.speaking or self._speech_busy() or self.state in (State.SPEAKING, State.ERROR)
        self._held = None
        if self.listener is not None:
            self.listener.open_mic()
            discard = getattr(self.listener, "discard_heard", None)
            if discard is not None:
                discard()  # what was said before the click is not what the click is for
            if was_talking:
                self.listener.reset()  # what the microphone caught of her own voice, never what the user is saying
        self.speaker.stop()
        self._last_busy = -1e9  # she was just cut off: nothing of hers is left to echo, listen at once
        self.awake_until = self.clock() + self.settings.wake.click_window_s
        self._set(State.LISTENING)
        self._listening_shown = True
        if cancelled:
            self.ui.bubble(self.reactions.own_grammar("Отменила. Слушаю..."), "status")
        else:
            self.ui.bubble(self.reactions.pick("listening") or self.character.line("listening", "Слушаю..."), "status")
        self._warm_models()

    def sleep(self, automatic: bool = False) -> None:
        self._auto_slept = automatic
        self._manual_sleep = not automatic
        self._cancel_work()
        self.speaker.stop()
        self.awake_until = 0.0
        if self.listener is not None:
            discard = getattr(self.listener, "discard_heard", None)
            if discard is not None:
                discard()  # a task being dictated, or waiting to be read, is cancelled too
            self.listener.close_mic()
        self._set(State.SLEEPING)

    def _working(self) -> bool:
        """Is there a command to cancel: one that runs, one that waits, an answer being composed?"""
        return (self.state in (State.THINKING, State.EXECUTING) or self._generating or self._running or not self._jobs.empty())

    def _cancel_work(self) -> None:
        """Sleep means stop, and so does a click on a busy drone: the commands waiting, the one running and what she was about to ask all end. A tool already
        started cannot be taken back (a window already closed stays closed), but nothing after it runs and she says nothing."""
        self._job_epoch += 1
        self._cancel_ai.set()
        self._plan_cancel.set()
        self._held = None
        self._drop_agent_question()
        if self._agent is not None:
            self._agent.stop()  # running on the worker: it sees the cancel at its next step and ends there
            self._agent = None
        self._pending_confirm = self._pending_ask = None
        self._say_first = ""
        self._last_submit = ("", self._last_submit[1])  # the same words said again are meant this time
        try:
            while True:
                self._jobs.get_nowait()
        except queue.Empty:
            pass
        self._free_worker()

    def _free_worker(self) -> None:
        """The command in hand is over for the user, but its tool or the model may need seconds more to notice. The next
        command does not wait for that: it gets a thread of its own, and the old one ends with what it is doing."""
        self._talker, self._generating = None, False  # she is not composing anything any more: the microphone hears again
        if self._threaded and self._running and threading.current_thread() is not self._worker:
            self._running = False
            self._start_worker()

    def _start_worker(self) -> None:
        self._worker = threading.Thread(target=self._work, name="dronedesk-worker", daemon=True)
        self._worker.start()

    @property
    def _running_epoch(self) -> int:
        """The epoch of the command this thread handles."""
        return getattr(self._mine, "epoch", self._job_epoch)

    @_running_epoch.setter
    def _running_epoch(self, value: int) -> None:
        self._mine.epoch = value

    @property
    def _handle_serial(self) -> int:
        """The number of the command this thread handles (on any other thread: of the last one)."""
        return getattr(self._mine, "serial", self._handled)

    @_handle_serial.setter
    def _handle_serial(self, value: int) -> None:
        self._mine.serial = self._handled = value

    def _cancelled(self) -> bool:
        """Was the command this thread handles cancelled (sleep, a click), or did the watchdog give up on it?"""
        return self._running_epoch != self._job_epoch or self._handle_serial in self._abandoned

    def wake_up(self) -> None:
        """Leave sleep without starting to listen for a command (tray: «Проснуться»)."""
        self.start()

    def set_power_saver(self, on: bool, reason: str = "") -> None:
        """The battery is low (or Windows asks for saving): stop transcribing everything the room says. She listens only
        after a click or the hotkey, the way she does with voice wake switched off; when the cause is gone she goes back
        to waiting for her name, unless the user had put her to sleep or been away."""
        if on == self.power_saver:
            return
        self.power_saver = on
        log.info("power saver %s (%s)", "on" if on else "off", reason)
        if not self.settings.wake.enabled or self.calibration is not None:
            return  # click-only already, or the calibration has the microphone
        hotkey = self.settings.wake.hotkey.upper()
        if on:
            if self.state is State.WAITING:
                if self.listener is not None:
                    self.listener.close_mic()
                self._set(State.SLEEPING)
            self.ui.bubble(f"{self.character.line('battery_low')} Мало заряда ({reason}): слушаю только по клику или {hotkey}. "
                           "Подключишь зарядку, и я снова буду слушать по имени.", "status")
        else:
            if self.state is State.SLEEPING and not self._manual_sleep and not self._auto_slept:
                self.start()
            self._event("charge")
            self.ui.bubble(f"{self.character.line('battery_ok')} Зарядка есть: снова слушаю по имени «{self.character.call_name}».", "status")

    # ------------------------------------------------------- name calibration

    def annoyed(self) -> None:
        """Ten clicks in a row on the character (the avatar counts them): she answers in her own words."""
        from .eggs import egg_line

        line = egg_line(self.character.id, "annoyed") if self.settings.ui.easter_eggs else ""
        if line and self.state not in (State.THINKING, State.EXECUTING) and self.calibration is None:
            self.ui.bubble(line, "status")
            if self._voiced():
                self._speak(line)

    def _event(self, kind: str) -> None:
        """Something the character should react to with her body (the application plays it): timer, alarm, charge."""
        if self.on_event is not None:
            self.on_event(kind)

    def start_name_calibration(self, rounds: int = 3) -> NameCalibration:
        """The user says the name a few times and the spellings the recogniser gave are learned (calibration.py).
        Until `end_name_calibration` every phrase goes to the calibration: nothing is run, nothing is answered."""
        c = self.character
        self.speaker.stop()
        self._held = None
        self._cancel_ai.set()
        calibration = NameCalibration(c.display_name, c.call_name, judge=lambda name: self._strip_wake(name)[0],
                                      would_wake=self._would_wake,
                                      would_wake_with=lambda forms, text: self._would_wake(text, tuple(forms)),
                                      rejects=self._unfit_as_name, rounds=rounds)
        self.calibration = calibration
        if self.listener is not None:
            self.listener.open_mic()
            self.listener.reset()  # a phrase from before the window opened is not an attempt
        self.awake_until = self.clock() + 5
        self._set(State.LISTENING)
        return calibration

    def end_name_calibration(self) -> None:
        if self.calibration is None:
            return
        self.calibration = None
        if self.listener is not None:
            self.listener.reset()  # an attempt still being read (seconds on a processor) must not come back as a command
        self.awake_until = 0.0
        self._set(State.WAITING if self._by_name() else State.SLEEPING)
        if not self._by_name() and self.listener is not None:
            self.listener.close_mic()

    def apply_name_calibration(self, calibration: NameCalibration) -> list[str]:
        """Keep what the calibration learned (as weak spellings of the ACTIVE drone). Returns what was added."""
        store = self.settings.wake.learned
        if not isinstance(store, dict):
            store = self.settings.wake.learned = {}
        known = store.setdefault(self.character.id, [])
        added = [form for form in calibration.learnable() if form not in known]
        known.extend(added)
        del known[:-MAX_LEARNED]
        return added

    def forget_name_calibration(self) -> None:
        if isinstance(self.settings.wake.learned, dict):
            self.settings.wake.learned.pop(self.character.id, None)

    def _would_wake(self, text: str, extra_weak: tuple[str, ...] = ()) -> bool:
        """Would this phrase, said while she waits, have woken her (the rule on_final applies)?"""
        strength, rest = self._strip_wake(text, extra_weak)
        return strength == "strong" or (strength == "weak" and bool(rest) and self._matches(rest))

    def _unfit_as_name(self, form: str) -> str:
        """Why this spelling may not be learned as a way to call her ("" = it may)."""
        from .characters import ROSTER

        form = normalize(form)
        if not form or len(form.split()) > 2:
            return i18n.T("слишком длинное для имени", "too long for a name")
        if len(form.replace(" ", "")) < 2:
            return i18n.T("одна буква: слишком легко услышать где угодно", "one letter: too easy to hear anywhere")
        if form in _FUNCTION_WORDS or (i18n.en() and form in _FUNCTION_WORDS_EN):
            return i18n.T("слишком обычное слово", "too common a word")
        for other in ROSTER:
            if other.id != self.character.id and form in {normalize(w) for w in (other.name, other.id, *other.wake_words,
                                                                                  *other.aliases, *other.weak_aliases,
                                                                                  *other.en_wake_words, *other.en_aliases)}:
                return i18n.T(f"это имя другого дрона ({other.name})", f"that's another drone's name ({other.display_name})")
        if is_stop(form) or self._matches(form):
            return i18n.T("это обычная команда", "that's an ordinary command")
        probes = _COMMAND_PROBES_EN if i18n.en() else _COMMAND_PROBES
        if any(self._runnable(f"{form} {probe}") for probe in probes if not self._runnable(probe)):
            return i18n.T("это слово начинает команды («открой», «включи»…)", "that word starts commands (“open”, “play”…)")
        return ""

    def tick(self) -> None:
        """Called a few times a second by the UI timer. The one place that guarantees DroneDesk
        always comes back to waiting, whatever events were lost or arrived out of order."""
        now = self.clock()
        state = self.state
        if self.calibration is not None:
            self.awake_until = now + 5  # the calibration owns the microphone until the dialog ends it
        self._watch_presence(now)
        self._check_timers()
        self._check_watches()
        self._check_phone()
        self._focus_tick(now)
        self._glance_tick(now)
        self._maybe_idle_remark(now)
        if self._held is not None and now > self._held[1]:
            held_text, _until, held_doubtful = self._held
            self._held = None
            self.submit(held_text, held_doubtful)  # nothing came after it: it was the whole command
        if state is State.LISTENING and now >= self.awake_until:
            phoned = ""
            if self._pending_confirm is not None:
                # A question that nobody answered must not stay armed: "да" said an hour later is not an answer to it.
                # With the phone on (docs/V3_PLAN.md F7) it goes there instead, where it can still be answered.
                call, self._pending_confirm = self._pending_confirm, None
                phoned = self._to_phone(call)
                if not phoned:
                    gone = self.reactions.own_grammar("Не услышала подтверждения, отменила.")
                    self.ui.bubble(gone, "status")
                    self._chat({"type": "her", "text": gone, "kind": "status"})
            self._pending_ask = None
            self._set(State.WAITING if self._by_name() else State.SLEEPING)
            if not self._by_name() and self.listener is not None:
                self.listener.close_mic()
            if phoned:
                self._announce(phoned, kind="status", force=False)
        elif state in (State.SPEAKING, State.ERROR):
            idle = not self._speech_busy() and not self._generating
            dwell = 2.0 if state is State.ERROR else 0.8  # an error stays readable even when silent
            # The hard limit only catches a lost end-of-speech event. It used to be 30 s, which cut
            # long answers off mid-sentence; while anything is still being said or composed it waits.
            if (idle and now - self._entered >= dwell) or (idle and now - self._entered > 30) or now - self._entered > 300:
                self._settle()
        elif state in (State.THINKING, State.EXECUTING) and now - self._entered > self._stuck_after():
            log.warning("%s for over %d s; giving up", state.name, self._stuck_after())
            self._cancel_ai.set()
            self._plan_cancel.set()
            self._finish(Result.fail("Команда выполняется слишком долго, остановила."))
            # The tool may still come back (some are allowed up to 180 s): she has already said it was stopped, so its
            # late result must not be said as well. Only this command: the ones waiting behind it still run.
            self._abandoned.add(self._handled)
            self._free_worker()

    def _check_timers(self) -> None:
        """A timer, reminder or alarm fell due: say so. Not while the name calibration has the microphone."""
        if (self.timers is None and self.schedule is None and self.reminders is None) or self.calibration is not None:
            return
        if not self._voiced(announcing=True) and self.clock() - self._born < VOICE_WAIT_S:
            return  # just started: a missed reminder is better said aloud once the voice is loaded than lost under the greeting
        for timer, late in (self.timers.pop_due() if self.timers is not None else ()):
            lead = self.character.line("timer" if timer.kind == "timer" else timer.kind)  # her own words in front of the fact
            self._event("alarm" if timer.kind == "alarm" else "timer")
            self._announce(f"{lead} {timer.announcement(late)}".strip())
        if self.schedule is not None:
            for words, late in self.schedule.pop_due():
                self._event("timer")
                prefix = "Пока меня не было. " if late > 90 else ""
                self._announce(f"{self.character.line('reminder')} {prefix}{words}".strip())
        if self.reminders is not None:
            fresh = self.reminders.pop_due()
            if fresh and not self._deferred:
                self._deferred_since = self.clock()
            self._deferred += fresh
            if self._deferred and self._may_interrupt():
                due, self._deferred = self._deferred, []
                for item in due:
                    self._remind(item)

    REMINDER_PATIENCE_S = 120  # a reminder waits at most this long for a conversation to end

    def _may_interrupt(self) -> bool:
        """A reminder does not cut into a conversation: not while she listens for an answer, thinks or works, unless it has
        waited too long already."""
        busy = (self.state in (State.LISTENING, State.THINKING, State.EXECUTING) or self._pending_ask is not None
                or self._pending_confirm is not None or self._generating)
        return not busy or self.clock() - self._deferred_since > self.REMINDER_PATIENCE_S

    def _remind(self, due) -> None:
        """One reminder: her own lead-in, the fact verbatim, the card. Quiet reminders: card and bubble, no voice."""
        lead = (self.reactions.pick("reminder") if self.reactions.profile is not None else "") or self.character.line("reminder")
        text = f"{lead} {due.words}".strip()
        self._event("timer")
        if self.on_reminder is not None:
            try:
                self.on_reminder(due)
            except Exception:  # noqa: BLE001 - the card failing must not lose the spoken reminder
                log.exception("reminder card failed")
        about = getattr(getattr(due, "reminder", None), "text", "") or ""
        chips = [{"label": T("Отложить на 10 мин", "Snooze 10 min"),
                  "call": {"tool": "reminder.snooze", "params": {"minutes": 10, **({"about": about[:200]} if about else {})}}},
                 {"label": T("Готово", "Done"),
                  "call": {"tool": "reminder.complete", "params": {"about": about[:200]} if about else {}}}] \
            if self.registry.get("reminder.snooze") is not None else []
        quiet = getattr(getattr(self.settings, "productivity", None), "quiet_reminders", False)
        if quiet:
            self.ui.bubble(text, "success")
            self._chat({"type": "her", "text": text, "kind": "success", "chips": chips})
            return
        self._announce(text, chips)

    def at_rest(self) -> bool:
        """Nothing is being said, heard or done, and she was not sent to sleep: a moment for a remark of her own."""
        return (self.state in (State.WAITING, State.SLEEPING) and not self._manual_sleep and not self._speech_busy()
                and not self._generating and self._pending_ask is None and self._pending_confirm is None)

    def greet(self, text: str) -> bool:
        """Her greeting when she steps out of the intro (ui/intro.py): said in her voice, unless quiet mode is on or she
        is in the middle of something. Not a command; the bubble is the application's. True: it is being said."""
        if (not text or self.settings.voice.quiet or not io_mode.speaks(self.settings, self.wall) or self._speech_busy()
                or self._generating):
            return False
        if self.state not in (State.SLEEPING, State.WAITING, State.OFF):
            return False
        self._speak(text)
        return True

    def _announce(self, text: str, chips: list | None = None, *, kind: str = "success", force: bool = True) -> None:
        """Words she was asked to say at a set time. Not a command: it opens no microphone and changes nothing she waits
        for. From sleep she says it and goes back to sleep; while she is busy it is queued behind what she is saying.
        `force` False: quiet mode keeps it to the bubble (a note of hers, not something the user set a time for)."""
        log.info("a timer fell due" if force else "a note of hers")
        self.ui.bubble(text, kind)
        self._chat({"type": "her", "text": text, "kind": kind, "chips": chips or []})
        busy = self.state not in (State.SLEEPING, State.WAITING, State.LISTENING) or self._speech_busy() or self._generating
        self._speak(text, append=busy, force=force)  # a timer is said aloud even in quiet mode
        if not busy and self._voiced(announcing=True) and self.state in (State.SLEEPING, State.WAITING):
            asleep = self.state is State.SLEEPING
            self._set(State.SPEAKING)
            if asleep:
                self._resume = State.SLEEPING

    def say_again(self, text: str) -> bool:
        """The chat's "say it again" (docs/V3_PLAN.md Part B): her words aloud once more. Only when a voice is there
        (answers not text only); asked for in so many words, so quiet mode does not hold it back. False: not said."""
        if not text.strip() or not io_mode.voice_wanted(self.settings) or getattr(self.speaker, "off", False):
            return False
        busy = self.state not in (State.SLEEPING, State.WAITING, State.LISTENING) or self._speech_busy() or self._generating
        self._speak(text, append=busy, force=True)
        if not busy and self.state in (State.SLEEPING, State.WAITING) and self._voiced(announcing=True):
            asleep = self.state is State.SLEEPING
            self._set(State.SPEAKING)
            if asleep:
                self._resume = State.SLEEPING
        return True

    def _maybe_idle_remark(self, now: float) -> None:
        """Now and then, in a long quiet stretch, one line of her own. Never while anything is said, composed, asked or
        running; never right after the user spoke; not when nobody is there or the screen is locked; never the same line
        twice in a row. Shown in the bubble; said aloud only with `ui.idle_voice` (off by default). `ui.idle_remarks`
        switches it off altogether."""
        if self._remark_at is not None and now - self._remark_at > IGNORED_AFTER_S:
            if self._last_activity < self._remark_at:
                self.reactions.treat("ignored")  # she said something and nobody answered
            self._remark_at = None
        if not self.settings.ui.idle_remarks or now < self._next_idle or self._personality() <= 0.0:
            return
        if self._focused():
            return  # focus mode: she keeps her remarks to herself (dronedesk/focus.py)
        if (self.state is not State.WAITING or self._speech_busy() or self._generating or self.calibration is not None
                or self._pending_ask is not None or self._pending_confirm is not None or self.power_saver
                or self.hidden.quiet_now()
                or now - self._last_activity < IDLE_EVERY_S[0] / 3):
            return
        self._next_idle = now + random.uniform(*IDLE_EVERY_S) / max(0.3, self._personality())  # a calmer her speaks up less often
        idle, locked = self._presence()
        if locked or idle > 10 * 60:
            return  # nobody to say it to
        line = self._day_remark(now)
        if line:
            self._last_spoken = line  # the model then knows what the user answers to ("сдал на пять")
        else:
            line = self.reactions.pick("idle") if self.reactions.profile is not None else ""
        if not line:
            return
        self.ui.bubble(line, "reply")
        self._remark_at = now
        if self.settings.ui.idle_voice and not self.settings.voice.quiet:
            self._speak(line)

    def _watch_presence(self, now: float) -> None:
        """Automatic sleep: nobody at the keyboard (or the screen is locked) -> close the microphone; back -> wake."""
        minutes = self.settings.wake.auto_sleep_minutes
        if minutes <= 0 or now - self._presence_checked < 5:
            return
        self._presence_checked = now
        idle, locked = self._presence()
        if self.state is State.WAITING and not self._speech_busy() and not self._generating and (locked or idle >= minutes * 60):
            self.ui.bubble("Сплю: тебя нет за компьютером. Вернёшься, и я проснусь.", "status")
            self.sleep(automatic=True)
        elif self.state is State.SLEEPING and self._auto_slept and not locked and idle < 3:
            log.info("the user is back: waking up")
            self.start()

    # ============================================================ speech in

    def set_character(self, character) -> None:
        """Another drone is active: her name (and only hers) wakes the assistant from now on, and her personality speaks.
        Nothing of the previous drone's mood or recent lines carries over (reactions.Reactions.set_character)."""
        previous = self.character.id
        self.character = character
        self.reactions.set_character(character)
        if previous != character.id:
            self.hidden.note_switch(previous, character.id)
        self._held = None

    def _wake_forms(self, extra_weak: tuple[str, ...] = ()) -> tuple[set[str], set[str]]:
        """(strong, weak) ways to call the ACTIVE character. Another drone's name is not in either: it does not wake
        her and never switches her silently (switching is a command: "переключись на Ви")."""
        c = self.character
        extra = self.settings.wake.extra.get(c.id, []) if isinstance(self.settings.wake.extra, dict) else []
        if i18n.en():  # the recogniser writes English: "Uzi", "N", "Vee", "Jay"
            english_forms = (*getattr(c, "en_wake_words", ()), *getattr(c, "en_aliases", ()))
            strong = {normalize(w) for w in (*english_forms, *c.wake_words, *extra) if normalize(w)}
            weak = {normalize(w) for w in getattr(c, "en_weak_aliases", ())}
        else:
            strong = {normalize(w) for w in (*c.wake_words, *c.aliases, *extra) if normalize(w)}
            weak = {normalize(w) for w in c.weak_aliases}
        learned = self.settings.wake.learned.get(c.id, []) if isinstance(self.settings.wake.learned, dict) else []
        weak |= {normalize(w) for w in (*learned, *extra_weak) if normalize(w)}  # what the calibration heard on the user's voice
        if c.id == "nori":  # the forms measured for "Нори" over the months, and the ones the user typed in settings
            strong |= {normalize(w) for w in self.settings.wake.strong}
            weak |= {normalize(w) for w in self.settings.wake.weak} | _MISHEARD_NAME
        return strong, weak

    def _strip_wake(self, text: str, extra_weak: tuple[str, ...] = ()) -> tuple[str, str]:
        """Returns (strength, remainder): strength is "strong", "weak" or "". `extra_weak`: spellings to take as known
        as well (the calibration asks "and if she knew these?")."""
        words = normalize(text).split()
        if not words:
            return "", ""
        if words[0] in _CALL_PREFIX["en" if i18n.en() else "ru"] and len(words) > 1:
            words = words[1:]
        strong, weak = self._wake_forms(extra_weak)
        if len(words) > 1 and " ".join(words[:2]) in strong:  # "узи дурман, открой ютуб"
            return "strong", " ".join(words[2:])
        first, rest = words[0], " ".join(words[1:])
        nori = self.character.id == "nori"
        if first in strong or (nori and self._sounds_like_the_name(first)):
            return "strong", rest
        for form in strong:  # the name run together with the next word: "норинайди на ютубе", "джейоткрой"
            if len(form) >= 4 and first.startswith(form) and len(first) > len(form) + 1:
                return "strong", " ".join([first[len(form):], *words[1:]])
        if len(words) > 1 and " ".join(words[:2]) in weak:  # "от кого открой ютуб": a name the recogniser made of two words
            return "weak", " ".join(words[2:])
        if first in weak or (nori and _NAME_SHAPED.fullmatch(first)):
            return "weak", rest
        return "", normalize(text)

    def wants_whole_phrase(self, head: str) -> bool:
        """Would a phrase that starts with these words matter to her (speech/stt.py reads room sound only this far
        first)? Yes inside any window she opened; otherwise only if it starts with her name, strong or weak, the
        same first-word rule as on_final. Called from the recogniser's thread: it only reads state."""
        if self.state is not State.WAITING or self.awake or self.calibration is not None or self.settings.stt.diagnostic:
            return True
        if self._pending_ask or self._pending_confirm or self._held is not None:
            return True
        return self.called_by_name(head)

    def called_by_name(self, head: str) -> bool:
        """Do these words start with her name (strong or weak, after a call prefix)? The recogniser asks before it
        drops a phrase that fell behind a newer one: such a phrase is kept. Called from its thread: only reads."""
        return bool(self._strip_wake(head)[0])

    def _sounds_like_the_name(self, word: str) -> bool:
        """"нор", "норы", "нури": the recognisers write her name a dozen ways. A word this close to
        "нори" that is not an ordinary word ("нора", "норма", "ноль" are not close enough) counts."""
        if len(word) < 3 or len(word) > 5 or word in ("нора", "ноль", "норма", "норка", "норд"):
            return False
        return difflib.SequenceMatcher(None, word, "нори").ratio() >= 0.8

    def _is_echo(self, text: str) -> bool:
        """Is this DroneDesk hearing her own voice through the speakers?

        The microphone is deaf while she talks, so this is the second line of defence for what
        slips through anyway: a phrase that is made only of words she has just said. It does not
        apply while she is waiting for an answer to her own question, because the answer
        ("минуты") may legitimately repeat a word of the question."""
        heard = normalize(text)
        words = heard.split()
        if not words:
            return False
        now = self.clock()
        sources = [self.speaker.current_text] if self.speaker.speaking else []
        if self._pending_ask is None and self._pending_confirm is None:
            sources += [s for t, s in self._recent_said if now - t < 10]
        for source in sources:
            said = normalize(source)
            if not said:
                continue
            if f" {heard} " in f" {said} ":
                return True
            known = set(said.split())
            overlap = sum(1 for w in words if w in known)
            if len(words) >= 2 and overlap / len(words) >= 0.75:
                return True
        return False

    def on_partial(self, text: str) -> None:
        if self.calibration is not None:
            self.calibration.partial(text)
            return
        if self.state is State.WAITING:
            strength, _rest = self._strip_wake(text)
            # Only her name turns listening on. Speech without the name in the short window after a
            # reply is judged when it is complete (on_final): a video or a person in the room talking
            # must not light up "Слушаю" and stream its words into the bubble.
            if strength == "strong":
                # React the instant the name starts, before the phrase ends.
                self.awake_until = self.clock() + self.settings.wake.listen_window_s
                self._set(State.LISTENING)
                self._warm_models()
        # Live text only while she is actually taking a command down (or in the hearing check);
        # a late partial must never repaint "Слушаю" over a command that is already running.
        if self.settings.stt.diagnostic and self.state is State.WAITING:
            self.ui.bubble(text, "partial")
        elif self.state is State.LISTENING:
            # The name that woke her is not part of the request: show "Слушаю..." until the
            # request itself starts, then only the request ("открой ютуб", not "эй нори открой ютуб").
            strength, rest = self._strip_wake(text)
            shown = rest if strength else normalize(text)
            if shown:
                self.ui.bubble(shown, "partial")
            elif not self._listening_shown:
                self._listening_shown = True
                self.ui.bubble("Слушаю...", "status")

    def _matches(self, text: str) -> bool:
        return bool(text) and not isinstance(self.engine.match(text), NoMatch)

    def _runnable(self, text: str) -> bool:
        """Would this text actually run something (not a not-found reply, not a plain question)?"""
        return bool(text) and isinstance(self.engine.match(text), (Call, Ask))

    def _refine(self, command: str, accurate: str, named: bool) -> str:
        """The command text to use, given the live recogniser's and the second one's reading.

        The second is far better at words (and at English names), the live one is the one that
        heard her name. So: the name is judged on the live text; the command is taken from the
        accurate text, minus the garbled name at its start (the second reading of "нори открой
        телеграм" is "ноль открой телеграм"). A reading that runs something beats one that does not;
        when only the live one runs something, the live one is kept."""
        acc = normalize(accurate)
        if not acc:
            return command
        words = acc.split()
        if named and len(words) > 1 and not self._runnable(acc):
            tail = " ".join(words[1:])
            if self._runnable(tail) or not self._runnable(command):
                acc = tail  # drop the word where the name was
        if self._runnable(acc) or not self._runnable(command):
            return acc
        return command

    def on_final(self, text: str, accurate: str = "", doubtful: dict | None = None) -> None:
        if self.state in (State.SLEEPING, State.OFF):
            return
        if self._is_echo(text) or (accurate and self._is_echo(accurate)):
            log.debug("ignored own voice: %r", text)
            return
        if self.calibration is not None:
            self.calibration.hear(text, accurate)  # only the name part of it is ever kept: nothing runs, nothing is said
            self.awake_until = self.clock() + 5
            return
        if self.settings.stt.diagnostic:
            # Hearing check: whatever was said, show BOTH readings of it, addressed to her or not.
            log.info("diagnostic: live=%r accurate=%r", text, accurate)
            self._readings = (text, accurate)
            if self.state is State.WAITING:
                self.ui.bubble(f"Услышала: «{text}»", "diag")
        strength, rest = self._strip_wake(text)
        norm = normalize(text)
        # The name is judged on both readings: the second recogniser often hears it when the live
        # one wrote "ноль" or "но рыба". When it is the one that heard the name, the command comes
        # from its text with the name already taken off.
        if strength != "strong" and accurate:
            acc_strength, acc_rest = self._strip_wake(accurate)
            if acc_strength == "strong":
                strength, rest, norm, text, accurate = "strong", acc_rest, normalize(acc_rest), acc_rest, ""
        if self._held is not None and self.clock() <= self._held[1]:
            # The user paused in the middle of a command ("поставь музыку ... Astra"): this is the rest of it.
            held_text, _until, held_doubtful = self._held
            self._held = None
            piece = rest if strength else norm
            if piece:
                self.awake_until = self.clock() + self.settings.wake.listen_window_s
                self.submit(f"{held_text} {piece}", {**held_doubtful, **(doubtful or {})})
                return
        busy = self.state in (State.THINKING, State.EXECUTING)
        if self.speaker.speaking or busy or self.state in (State.SPEAKING, State.ERROR):
            # Barge-in, and the same while a command runs or its result is being told: only the name or an explicit
            # stop word counts. Anything else is the room, or the user talking over "я не нашла": it used to be
            # queued and processed after the result, as a second command nobody had given. The one exception is a
            # real command inside a listening window the user opened (a click), spoken while the last one still
            # runs: it is queued and runs after it, in order.
            if self._go_on(norm) or (strength == "strong" and self._go_on(rest or "")):
                return
            if is_stop(norm) or (strength == "strong" and is_stop(rest or "")):
                if self.speaker.speaking:
                    self.reactions.treat("hushed")  # cut off mid-sentence: a little cooler for a while
                self.speaker.stop()
                self._cancel_work()
                self.awake_until = self.clock() + self.settings.wake.listen_window_s
                self._set(State.LISTENING)
                return
            if strength != "strong":
                follow_up = busy and not self.speaker.speaking and self.clock() < self.awake_until and self._runnable(norm)
                if not follow_up:
                    return
            else:
                self.speaker.stop()
                self._cancel_ai.set()

        if strength == "strong":
            self.hidden.note_called()
        if self._pending_confirm or self._pending_ask or self.state is not State.WAITING:
            # She asked a question, or she is explicitly listening (name, hotkey, click).
            command = rest if strength else norm
        elif strength == "strong":
            command = rest
        elif not strength and self.clock() < self.awake_until and (
                self._matches(norm) or self._matches(normalize(accurate))):
            # The follow-up window after a reply accepts a recognisable command without the name
            # ("открой ютуб" ... "сделай погромче") - but not just any speech: a video or the TV
            # talking in the background is neither a command nor addressed to her.
            command = norm
        elif strength == "weak" and rest and (self._matches(rest) or self._matches(" ".join(normalize(accurate).split()[1:]))):
            # "но открой телеграм": a weak name only counts in front of a real command.
            command = rest
        else:
            return  # not addressed to DroneDesk: discarded, never stored

        self.awake_until = self.clock() + self.settings.wake.listen_window_s
        if not command:
            if self.state in (State.THINKING, State.EXECUTING):
                return  # a bare "нори" while working changes nothing
            if self._morning_due():
                self._warm_models()
                self.submit(T("утренняя сводка", "morning brief"))
                return
            self._set(State.LISTENING)
            if not self._listening_shown:
                self._listening_shown = True
                self.ui.bubble("Слушаю...", "status")
            self._warm_models()
            return
        command = self._refine(command, accurate, bool(strength))
        if self._should_hold(command):
            # "поставь музыку" with nothing after it may be a whole command or the first half of one: wait a moment
            # for the rest instead of running the half (the bug: the half ran and the rest was thrown away)
            self._held = (command, self.clock() + self.settings.wake.continue_window_s, dict(doubtful or {}))
            self._set(State.LISTENING)
            self.ui.bubble(f"{command} …", "heard")
            self._chat({"type": "me", "text": f"{command} …", "via": "voice"})
            return
        self.submit(command, doubtful)

    _DANGLING = frozenset({"на", "в", "и", "про", "с", "со", "по", "для", "о", "об", "к", "за", "из", "от", "у", "а"})
    _BARE_VERB = re.compile(r"(?:поставь|включи|запусти|играй|сыграй|давай|найди|поищи|открой|покажи|загугли|воспроизведи)"
                            r"(?:\s+(?:мне|музык[уаи]|песн[юяи]|трек|видео|на ютубе|в ютубе|в гугле|в интернете|информацию))*")

    def _should_hold(self, command: str) -> bool:
        """A command that takes an argument and has none yet (or stops on a word like "на")."""
        if self.settings.wake.continue_window_s <= 0 or self._pending_ask or self._pending_confirm:
            return False
        norm = normalize(command)
        words = norm.split()
        return bool(words) and (bool(self._BARE_VERB.fullmatch(norm)) or words[-1] in self._DANGLING)

    def submit(self, text: str, doubtful: dict | None = None, via: str = "voice") -> None:
        """Hand a command to the worker (also used for typed input). `doubtful` = {word: gap} of the
        words that sounded English-ish (speech/doubt.py), for the respelling of search queries. `via`: "voice" (heard) or
        "text" (typed in the chat, a chip, a button): at night with night text on, only a spoken request is answered aloud
        (docs/V3_PLAN.md Part D)."""
        now = self.clock()
        if normalize(text) == self._last_submit[0] and now - self._last_submit[1] < 2.0:
            log.info("the same command twice in a row: once")
            return
        self._last_submit = (normalize(text), now)
        self._last_activity = now
        if self._go_on(normalize(text)):
            self._chat({"type": "me", "text": text})
            return
        self.hidden.note_phrase()
        self._warm_voice()
        self.ui.bubble(text, "heard")
        self._chat({"type": "me", "text": text})
        self._cancel_ai.set()
        self._queue(text, doubtful or {}, via)

    def run_call(self, call: Call, shown: str = "") -> None:
        """A reply chip of the chat (docs/V3_PLAN.md Part B): an action that already exists, by the same path as a command
        (permissions, confirmation, her manner). `shown`: the chip's words, shown as the user's message."""
        self._last_activity = self.clock()
        if shown:
            self.ui.bubble(shown, "heard")
            self._chat({"type": "me", "text": shown, "via": "chip"})
        self._cancel_ai.set()
        self._queue(call, {}, "text")

    def _queue(self, job, doubtful: dict, via: str = "voice") -> None:
        if self._threaded:
            try:
                self._jobs.put_nowait((job, doubtful, self._job_epoch, via))
            except queue.Full:
                self.ui.bubble("Подожди, я ещё занята прошлой командой.", "status")
                self._chat({"type": "her", "text": "Подожди, я ещё занята прошлой командой.", "kind": "status"})
        else:
            self._via = via
            self._handle(job, doubtful)

    def _chat(self, event: dict) -> None:
        """A message for the chat panel, if the interface has one. Never in the way of the work."""
        send = getattr(self.ui, "chat", None)
        if send is None:
            return
        try:
            send(event)
        except Exception:  # noqa: BLE001 - the chat failing must not stop a command
            log.exception("chat event failed")

    def _show_heard(self, text: str) -> None:
        """A corrected reading of what was said: the bubble shows it, and the chat puts it in place of the first one."""
        self.ui.bubble(text, "heard")
        self._chat({"type": "me_fix", "text": text})

    def _yes_no(self, always: bool = False) -> list[dict]:
        chips = [{"label": T("Да", "Yes"), "say": T("да", "yes")}, {"label": T("Нет", "No"), "say": T("нет", "no")}]
        if always:  # docs/V3_PLAN.md F2: yes, and from now on without asking
            chips.insert(1, {"label": T("Всегда", "Always"), "say": T("всегда", "always")})
        return chips

    def _can_always(self, tool, call: Call) -> bool:
        """An "always" can be remembered for this action: one the user may set to Allow (never send / delete / share) and
        asked for by the user, not proposed by the model (the model's proposals always ask, whatever the rule)."""
        from .productivity.permissions import Rule, choices

        return tool is not None and Rule.ALLOW in choices(tool) and call.intent != "ai"

    def _always(self, call: Call) -> None:
        """"Всегда" / "always" to her question (docs/V3_PLAN.md F2): it runs, and the rule of that action becomes Allow, as
        if chosen on the Permissions page (remembered as an "always" answer there, with Forget). A HIGH action is never
        remembered: it runs this once and she says she will ask again."""
        from .productivity.permissions import Rule

        tool = self.registry.get(call.tool)
        if self._can_always(tool, call):
            held = self.permissions.set_rule(tool, Rule.ALLOW)
            remembered = held is Rule.ALLOW
        else:
            remembered = False
        if remembered:
            self._note_always(call.tool, True)
            self._record(self._source(call), call.tool, "confirmed", True, T("ответ «всегда»: теперь без вопроса",
                                                                              "answered “always”: no question from now on"))
            line = self.reactions.pick("always_on") if self.reactions.profile is not None else ""
            undo = T("Вернуть вопрос можно в разделе «Разрешения».", "You can bring the question back on the Permissions page.")
            self._after_note = f"{line} {undo}" if line else T("Больше не спрашиваю об этом.", "I won't ask about that again.") \
                + " " + undo
        else:
            self._record(self._source(call), call.tool, "confirmed", True)
            self._after_note = T("Такое я спрашиваю каждый раз, так что сделала только сейчас.",
                                 "That kind I ask about every time, so this was just this once.")
        self._run(call, confirmed=True)

    def _note_always(self, tool_id: str, on: bool) -> None:
        """The Permissions page marks rules that came from an "always" answer (productivity.always) and can forget them."""
        productivity = getattr(self.settings, "productivity", None)
        if productivity is None:
            return
        kept = [t for t in (getattr(productivity, "always", None) or []) if t != tool_id]
        productivity.always = kept + ([tool_id] if on else [])
        if self.on_settings is not None:
            self.on_settings()

    def _chips_for(self, result: Result, tool: str | None) -> list[dict]:
        """The obvious next step of a result, as chat buttons: only actions that already exist (the permissions decide)."""
        data = result.data if isinstance(result.data, dict) else {}
        path = data.get("path")
        if (result.ok and isinstance(path, str) and path and tool and not tool.startswith("files.open")
                and tool not in ("files.delete", "files.move") and self.registry.get("files.open") is not None):
            chips = [{"label": T("Открыть", "Open it"), "call": {"tool": "files.open", "params": {"path": path}}}]
            if tool == "files.find" and self.registry.get("files.reveal") is not None:
                chips.append({"label": T("Показать в папке", "Show in folder"),
                              "call": {"tool": "files.reveal", "params": {"path": path}}})
            return chips
        text = data.get("text")
        if result.ok and tool == "clipboard.translate" and isinstance(text, str) and text \
                and self.registry.get("clipboard.write") is not None:
            return [{"label": T("Скопировать перевод", "Copy the translation"),
                     "call": {"tool": "clipboard.write", "params": {"text": text[:5000]}}}]
        return []

    # ================================================================ work

    def _work(self) -> None:
        me = threading.current_thread()
        while me is self._worker:  # another one took over: this one was left with a cancelled command
            job = self._jobs.get()
            if job is None:
                return
            if job[2] != self._job_epoch:
                continue  # put to sleep after it was said: cancelled
            self._running = True
            self._via = job[3] if len(job) > 3 else "voice"
            try:
                self._handle(job[0], job[1], job[2])
            except Exception:  # noqa: BLE001 - one bad command must not stop the worker
                log.exception("command failed")
                self._finish(Result.fail("Что-то пошло не так."))  # her own remark follows it (_finish)
            finally:
                if me is self._worker:
                    self._running = False

    def _handle(self, text: str, doubtful: dict | None = None, epoch: int | None = None) -> None:
        self._cancel_ai, self._plan_cancel = threading.Event(), threading.Event()
        self._running_epoch = self._job_epoch if epoch is None else epoch
        self._handle_serial = self._handled + 1
        self._mine.began_asleep = self.state is State.SLEEPING  # a typed command while she slept: it is answered aloud
        if self._cancelled():
            return
        if isinstance(text, _Confirmed):  # "да" came from the phone (docs/V3_PLAN.md F7): the command as if confirmed here
            self._run(text.call, confirmed=True)
            return
        if isinstance(text, Call):  # a chat chip: a new request, so whatever she asked before is dropped
            if isinstance(self._pending_ask, AgentAsk):
                self._drop_agent_question()
            self._pending_confirm = self._pending_ask = None
            self._run(text)
            return
        norm = normalize(text)

        if self.settings.stt.diagnostic and self._pending_confirm is None and self._pending_ask is None:
            self._diagnose(text, doubtful or {})
            return

        if self._pending_confirm is not None:
            call, self._pending_confirm = self._pending_confirm, None
            if is_always(norm):
                self._always(call)
                return
            if is_yes(norm):
                self._record(self._source(call), call.tool, "confirmed")
                self._run(call, confirmed=True)
                return
            if is_no(norm) or (not i18n.en() and _NEGATION.search(norm)):
                self._record(self._source(call), call.tool, "declined")
                self._finish(Result.done("Хорошо, не делаю."))
                return
            # Anything else is a new request; the old one is dropped, not executed.

        if isinstance(self._pending_ask, AgentAsk):
            ask, self._pending_ask = self._pending_ask, None
            if self._agent_reply(ask, text, norm):
                return
            # Not an answer to her: the task is over, and this is a new request.

        if self._pending_ask is not None and self._pending_ask.resume is not None:
            ask, self._pending_ask = self._pending_ask, None
            if is_no(norm):
                self._finish(Result.done("Хорошо, не делаю."))
                return
            outcome = ask.resume(text)
        else:
            self._pending_ask = None
            started = time.perf_counter()
            outcome = self.engine.match(text)
            # What was said stays out of the default log (privacy); only the routing and timing.
            log.debug("matched %r -> %s", text, outcome)
            log.info("matched -> %s in %.1f ms", type(outcome).__name__, (time.perf_counter() - started) * 1000)
            if isinstance(outcome, NoMatch):
                # Garbled by a letter or two? A repaired reading counts only if it is a command (commands/repair.py).
                fixed = None if i18n.en() else repair(text)
                again = self.engine.match(fixed) if fixed else None
                if again is not None and isinstance(again, (Call, Ask, Compound)):
                    log.info("a repaired reading matched")
                    self._show_heard(fixed)
                    text, outcome = fixed, again
            if isinstance(outcome, (Call, Ask)) and several_actions(text) and self._agent_ready():
                # Several actions that the commands read as one (or asked about as one): the agent does them in order.
                log.info("several actions in one request: the agent takes it")
                if self.hidden.chain is not None:
                    self.hidden.end_chain()
                self._run_agent(text)
                return
            self._heard = (text, doubtful or {})
            if isinstance(outcome, Call) and outcome.params.get("query"):
                text, outcome = self._entities_then_respell(text, outcome, doubtful or {})
            if self.hidden.chain is not None:
                # Her chain question is open: a command wins and ends it; anything else may be the answer to it.
                if isinstance(outcome, NoMatch):
                    beat = self.hidden.chain_reply(norm)
                    if beat is not None and beat.text:
                        self._beat(beat)
                        return
                else:
                    self.hidden.end_chain()

        if self._cancelled():
            return
        if isinstance(outcome, Plan):
            self._run_plan(outcome)
        elif isinstance(outcome, Compound):
            self._run_compound(outcome)
        elif isinstance(outcome, Call):
            self._run(outcome)
        elif isinstance(outcome, Ask):
            self._pending_ask = outcome
            self.reactions.feel("unknown")
            self._event("confused")  # she has to ask: a lean to one side (ui/animation.py)
            question = self.reactions.lead("confusion", outcome.question) if self.reactions.profile else outcome.question
            self._say(question, "status")
            self._set(State.LISTENING)
        elif isinstance(outcome, Reply):
            self._finish(Result(outcome.ok, outcome.text))
        elif not self._hidden_answer(text) and not self._social(text):
            if self._agent_takes(text):
                self._run_agent(text)
            else:
                self._converse(text)

    def _hidden_answer(self, text: str) -> bool:
        """A phrase of her world ("что ты думаешь о V?", "ты любишь собак?", "что такое таймер?"): her own line at once,
        without the language model (hidden.py). False: not one of those."""
        beat = self.hidden.answer(normalize(text))
        if beat is None or not beat.text:
            return False
        self._beat(beat)
        return True

    def _beat(self, beat: Beat) -> None:
        """Say a hidden moment and let her body show it. A chain step asks: she keeps listening for a short while, and
        nothing waits for the answer (the listening window ends as for any question)."""
        if beat.question:
            self._say(beat.text, "reply", own=True)
            self.awake_until = self.clock() + self.settings.wake.listen_window_s
            self._set(State.LISTENING)
        else:
            self._finish(Result.done(beat.text), tool=None)
        self._body(beat)

    def _body(self, beat: Beat) -> None:
        if beat.react:
            self._event(beat.react)
        if beat.eyes:
            self._event(f"eyes:{beat.eyes}")

    def _social(self, text: str) -> bool:
        """A short social phrase that is no command ("спасибо", "ты кто?", "мне скучно", "почему не работает?"): her own
        line, at once, without the language model. "Расскажи что-нибудь интересное" is answered from her library too:
        measured 2026-11-06, granite4.1:3b and qwen3:1.7b both made up "facts" for it (solid water on Jupiter, a selenium
        element "bred in 1957"), while her library holds checked ones in her own manner. Every other question the
        engine does not know still goes to the model. False: not hers to answer."""
        kind = classify(normalize(text))
        if kind is None:
            return False
        mood = self.reactions.treat(kind)  # praise warms her, rudeness cools her: it lasts minutes, then fades
        log.info("social %s: her mood is %s", kind, mood)
        if self.reactions.profile is None:
            return False
        if kind == "frustration":
            self._finish(Result.done(self.reactions.explain_failure(self._last_fact)), tool=None)
            return True
        line = self.reactions.social(kind)
        if not line:
            return False
        self._finish(Result.done(line), tool=None)
        if kind in ("thanks", "compliment"):
            self._event("happy")  # after the nod of the answer: two small hops
        return True

    @staticmethod
    def _keep_capitals(call: Call, phrase: str) -> None:
        """The engine lowercases; the query should keep the capitals the model wrote ("Imagine Dragons")."""
        spelled = re.search(re.escape(str(call.params.get("query", ""))), phrase, re.IGNORECASE)
        if spelled and spelled.group(0):
            call.params["query"] = spelled.group(0)

    def _entities_then_respell(self, text: str, outcome: Call, doubtful: dict) -> tuple[str, Call | Ask]:
        """Stage 4, entity resolution: a query naming something DroneDesk knows gets its canonical spelling ("эйстра" ->
        "Astra"); two plausible names make her ask. Only when nothing is known does the language model get a try."""
        if self.entities is not None:
            query = str(outcome.params["query"])
            found = self.entities.resolve(query, outcome.tool)
            log.info("entity: %s", found.status)
            if found.status in ("exact", "sound") and found.query != query:
                again = Call(outcome.tool, {**outcome.params, "query": found.query}, outcome.intent)
                shown = re.sub(re.escape(query), found.query, text, count=1, flags=re.IGNORECASE)
                self._show_heard(shown)
                return shown, again
            if found.status == "ambiguous":
                names = [e.name for e in found.candidates]

                def choose(reply: str, call=outcome, options=found.candidates):
                    said = normalize(reply)
                    picked = [e for e in options if e.name.lower() in said or any(normalize(a) in said for a in e.aliases)]
                    if len(picked) == 1:
                        return Call(call.tool, {**call.params, "query": picked[0].name}, call.intent)
                    return Reply("Не поняла, какой именно. Отменяю.", ok=False)

                return text, Ask(f"Ты про {' или '.join(names)}?", resume=choose)
        return self._respell(text, outcome, doubtful) if doubtful else (text, outcome)

    def _respell(self, text: str, outcome: Call, doubtful: dict) -> tuple[str, Call]:
        """A search query that has English words in it: spell them in Latin, show that, and search for that.
        Anything that goes wrong (no model, no change, another command) leaves the phrase as it was heard."""
        if self.latinizer is None or i18n.en():  # English is written in Latin letters already
            return text, outcome
        self._set(State.THINKING)
        fixed = self.latinizer.fix(text, doubtful)
        if fixed == text:
            return text, outcome
        again = self.engine.match(fixed)
        if not (isinstance(again, Call) and again.tool == outcome.tool):
            return text, outcome
        self._keep_capitals(again, fixed)
        self._show_heard(fixed)
        return fixed, again

    def _diagnose(self, text: str, doubtful: dict | None = None) -> None:
        """Hearing check: show what was heard and how it was understood, run nothing."""
        shown = text
        if self.latinizer is not None and doubtful:
            shown = self.latinizer.fix(text, doubtful)  # here for every phrase: the check shows what a query would become
        outcome = self.engine.match(shown)
        if isinstance(outcome, Call):
            verdict = f"{outcome.tool} {outcome.params}" if outcome.params else outcome.tool
        elif isinstance(outcome, Ask):
            verdict = f"уточнила бы: {outcome.question}"
        elif isinstance(outcome, Reply):
            verdict = f"ответила бы: {outcome.text}"
        else:
            verdict = "не команда, ушло бы в локальную модель"
        # The one place the words themselves are logged: the user switched the hearing check on.
        log.info("diagnostic: heard=%r understood=%r -> %s", text, self.engine.understand(shown), type(outcome).__name__)
        live, accurate = self._readings
        readings = f"Первое чтение: «{live}»\nВторое чтение: «{accurate}»\n" if accurate else f"Услышала: «{text}»\n"
        if shown != text:
            readings += f"Латиницей: «{shown}»\n"
        self.ui.bubble(f"{readings}Поняла: «{self.engine.understand(shown)}»\n→ {verdict}", "diag")
        self._settle()

    def _run_compound(self, compound: Compound) -> None:
        """Several commands in one phrase, in the order said. All are checked first; none runs if one cannot."""
        for call in compound.calls:
            if call.tool.startswith("assistant."):
                continue
            tool = self.registry.get(call.tool)
            refused = self.permissions.blocked(tool) if tool is not None else ""
            if refused:
                self._record(self._source(call), call.tool, "blocked", False, refused)
                self._finish(Result.fail(refused))
                return
            if tool is None or self.permissions.needs_confirmation(tool):
                self._finish(Result.fail("Одну из этих команд я пока не могу выполнить, поэтому не делаю ни одной."))
                return
        self._set(State.EXECUTING)
        said: list[str] = []
        for call in compound.calls[:-1]:
            if self._cancelled():
                return  # put to sleep between the parts: the rest does not run
            if call.tool == "assistant.quiet":  # a routine's "тихий режим": done here, said with the rest
                said.append(self._set_quiet(bool(call.params.get("on"))))
                continue
            if self.entities is not None and call.params.get("query"):
                found = self.entities.resolve(str(call.params["query"]), call.tool)
                if found.status in ("exact", "sound"):
                    call.params["query"] = found.query
            result = self.registry.execute(call.tool, call.params, self._plan_cancel)
            self._note(call, result)
            self._record(self._source(call), call.tool, "ran" if result.ok else "failed", result.ok, result.say)
            if self._cancelled():
                return
            if not result.ok:
                self._finish(result)  # stop at the first that fails and say so
                return
            said.append(result.say)
        self._say_first = " ".join(said)  # "который час и какая дата": both answers, not only the last
        self._run(compound.calls[-1])

    def _run_plan(self, plan: Plan) -> None:
        """Steps that pass results along (productivity/plan.py). Checked as a whole first: a step that needs to be
        confirmed, does not exist or cannot run now means none of them runs."""
        try:
            check_plan(plan.steps)
        except PlanError as error:
            self._finish(Result.fail("Слишком сложная просьба: разбейте её на части.", str(error)))
            return
        for step in plan.steps:
            tool = self.registry.get(step.tool)
            if tool is None:
                self._finish(Result.fail("Одну из этих команд я пока не умею, поэтому не делаю ни одной."))
                return
            refused = self.permissions.blocked(tool)
            if refused:
                self._record("plan", step.tool, "blocked", False, refused)
                self._finish(Result.fail(refused))
                return
            if self.permissions.needs_confirmation(tool):
                self._finish(Result.fail("Одну из этих команд нужно подтверждать отдельно, поэтому не делаю ни одной."))
                return
            reason = self.registry.unavailable(tool)
            if reason and not step.optional:
                self._finish(Result.fail(reason))
                return
        self._set(State.EXECUTING)
        result = Executor(self.registry).run(plan.steps, self._plan_cancel)
        for step, done in zip(plan.steps, result.results):
            self._record("plan", step.tool, "ran" if done.ok else "failed", done.ok, done.say)
        self._plan_finished(result, plan)

    def _plan_finished(self, result, plan: Plan) -> None:
        if self._cancelled():
            return
        outcome = self._plan_outcome(result)
        if isinstance(outcome, Ask):
            self._pending_ask = outcome
            self._say(outcome.question, "status")
            self.awake_until = self.clock() + 20
            self._set(State.LISTENING)
            return
        last = plan.steps[min(len(result.results), len(plan.steps)) - 1].tool if result.results else ""
        self._finish(Result(outcome.ok, outcome.text), last)

    def _plan_outcome(self, result):
        """A finished plan as a Reply, or, paused at a choice, an Ask whose answer resumes it."""
        if result.choice is None:
            return Reply(result.say or ("Готово." if result.ok else "Не получилось."), ok=result.ok)
        choice = result.choice

        def resume(answer: str):
            index = pick_option(answer, choice.options)
            if index is None:
                return Reply("Не поняла, какой именно. Отменяю.", ok=False)
            return self._plan_outcome(choice.resume(index))

        return Ask(choice.question, resume)

    def _run(self, call: Call, confirmed: bool = False) -> None:
        after, self._after_note = self._after_note, ""  # what she adds to the result ("always": no more questions)
        if self._cancelled():
            return
        if call.tool.startswith("assistant."):
            self._assistant_tool(call.tool, call.params)
            return
        tool = self.registry.get(call.tool)
        if tool is None:
            self._finish(Result.fail("Эта команда пока не поддерживается."))
            return
        if call.tool == "briefing.morning":
            self._mark_briefed()  # asked for or given at her first call: once a day either way
        refused = self.permissions.blocked(tool)
        if refused:
            self._record(self._source(call), call.tool, "blocked", False, refused)
            self._finish(Result.fail(refused))
            return
        if not confirmed and self.permissions.needs_confirmation(tool, from_model=call.intent == "ai"):
            try:
                params = self.registry.validate(call.tool, call.params)
            except Exception as error:  # noqa: BLE001
                self._finish(Result.fail("Не поняла параметры команды.", str(error)))
                return
            self._pending_confirm = Call(call.tool, params, call.intent)
            question = self.permissions.question(tool, params) if tool.confirm_text or tool.access.value != "high" \
                else "Подтверди: выполнить?"
            self._asked = question
            self._record(self._source(call), call.tool, "asked", True, question)
            if self.reactions.profile is not None and self.reactions.lines.get("confirm"):
                question = self.reactions.lead("confirm", question)  # her lead-in; the question itself is the permission's
            always = self._can_always(tool, call)  # docs/V3_PLAN.md F2: "always" is one of the answers where it can be kept
            hint = T("Скажи «да», «нет» или «всегда».", "Say “yes”, “no” or “always”.") if always else "Скажи «да» или «нет»."
            self._say(f"{question} {hint}", "status", chips=self._yes_no(always))
            self.awake_until = self.clock() + self._question_wait(tool)
            self._set(State.LISTENING)
            return
        if confirmed and not self._count_down(tool):
            self._finish(Result.done(T("Отменила.", "Cancelled.")))
            return
        self.step_text = self._doing(tool)
        self._set(State.EXECUTING)
        result = self.registry.execute(call.tool, call.params, self._plan_cancel)
        if self._cancelled():
            return  # it may have been done, but nobody waits for it any more
        if after and result.ok:
            result = Result(result.ok, f"{result.say} {after}".strip(), result.detail, result.data)
        opens = result.data.get("open") if result.ok and isinstance(result.data, dict) else None
        if isinstance(opens, str):
            self._open(opens)  # docs/V3_PLAN.md F5: "what do you remember" opens the Memory window
        if not result.ok and call.tool == "music.play" and self.latinizer is not None:
            # nothing found: the Russian spelling of an English name is the likely culprit, so respell every word once
            text, doubtful = self._heard
            fixed = self.latinizer.fix(text, doubtful, everything=True) if doubtful else text
            again = self.engine.match(fixed) if fixed != text else None
            if isinstance(again, Call) and again.tool == call.tool and again.params.get("query") != call.params.get("query"):
                self._keep_capitals(again, fixed)
                self._show_heard(fixed)
                result = self.registry.execute(again.tool, again.params, self._plan_cancel)
                call = again
        self._note(call, result)
        self._record(self._source(call), call.tool, "ran" if result.ok else "failed", result.ok, result.say)
        if call.intent == "ai" and result.ok and hasattr(self.ai, "acted"):
            self.ai.acted()  # it really happened: only now does it become part of the conversation
        self._finish(result, call.tool, call.params)

    # ================================================================ rules, activity, agent

    _after_note = ""  # a sentence of hers said after the next result (an "always" answer)
    PART_F_TOOLS = frozenset({"assistant.journal", "assistant.rules_locked", "assistant.rules_tighten",
                              "assistant.watch", "assistant.watches", "assistant.unwatch"})

    def _part_f_tool(self, tool: str, params: dict) -> None:
        if tool == "assistant.journal":
            self._journal()
        elif tool == "assistant.rules_locked":
            self._rules_locked(str(params.get("page", "permissions")))
        elif tool == "assistant.rules_tighten":
            self._rules_tighten(str(params.get("action", "")), str(params.get("rule", "never")))
        else:
            self._watch_tool(tool, params)

    def _watch_tool(self, tool: str, params: dict) -> None:
        """F4: watches and repeats (dronedesk/watches.py); the application gives her its Watches as `self.watches`."""
        book = getattr(self, "watches", None)
        if book is None:
            self._finish(Result.fail(T("Слежка сейчас недоступна.", "Watching isn't available right now.")))
            return
        if tool == "assistant.watches":
            self._finish(Result.done(book.describe()))
            return
        if tool == "assistant.unwatch":
            ok, words = book.stop(str(params.get("about", "")))
            if ok:
                tail = self.reactions.pick("watch_stopped") if self.reactions.profile is not None else ""
                words = f"{words} {tail}".strip()
            self._finish(Result.done(words) if ok else Result.fail(words))
            return
        if params.get("kind") == "repeat":
            refused = self._unrepeatable(str(params.get("tool", "")), params.get("params") or {})
            if refused:
                self._finish(Result.fail(refused))
                return
        ok, words = book.add(params)
        if ok:
            tail = self.reactions.pick("watch_set") if self.reactions.profile is not None else ""
            words = f"{words} {tail}".strip()
        self._finish(Result.done(words) if ok else Result.fail(words))

    def _unrepeatable(self, tool_id: str, params: dict) -> str:
        """Why this action can't be repeated ("" = it can): only an action that runs without a "yes" (F4)."""
        tool = self.registry.get(tool_id)
        if tool is None or tool_id.startswith("assistant."):
            return T("Такое действие я повторять не умею.", "I can't repeat that kind of action.")
        if self.permissions.blocked(tool):
            return T("Это действие стоит на «Никогда», его я не повторяю.", "That action is set to Never, so I won't repeat it.")
        if self.permissions.needs_confirmation(tool):
            return T("Это действие просит «да», а такое повторять нельзя.", "That action needs your “yes”, so I can't repeat it.")
        try:
            self.registry.validate(tool_id, params)
        except Exception:  # noqa: BLE001
            return T("Не поняла параметры команды.", "I didn't understand the command's details.")
        return ""

    def _check_watches(self) -> None:
        """Folder watches that saw something, and repeats whose time came (docs/V3_PLAN.md F4). A watch is said like a
        timer; a repeated command waits until she is at rest, and stops for good once it would need a "yes"."""
        book = self.watches
        if book is None or self.calibration is not None:
            return
        for words in book.pop_seen():
            lead = self.reactions.pick("watch_fired") if self.reactions.profile is not None else ""
            self._announce(f"{lead} {words}".strip())
        for watch in book.due(self.clock()):
            if watch.kind == "remind":
                lead = (self.reactions.pick("reminder") if self.reactions.profile is not None else "") or self.character.line("reminder")
                self._announce(f"{lead} " + T(f"Напоминаю: {watch.what}.", f"Reminder: {watch.what}."))
                continue
            refused = self._unrepeatable(watch.tool, watch.params)
            if refused:
                book.remove(watch.id)
                stopped = T("Повтор остановлен.", "I've stopped repeating it.")
                self._announce(f"{refused} {stopped}")
                continue
            if not self.at_rest():
                book.later(watch, 30)  # not in the middle of a conversation: a little later
                continue
            self.run_call(Call(watch.tool, dict(watch.params), intent="repeat"))


    # ------------------------------------------------------------ F7: the phone

    def _question_wait(self, tool) -> float:
        """How long a question waits for "да" at the computer: 20 s; with the phone on and a question the phone may
        answer, the phone's wait (30 s) before it goes there."""
        phone = self.phone
        if phone is not None and self._phone_may_answer(tool) and phone.ready():
            return float(max(20, int(getattr(self.settings.phone, "wait_s", 30))))
        return 20.0

    @staticmethod
    def _phone_may_answer(tool) -> bool:
        """Below HIGH only: what is sent, deleted or shared is answered at the computer, never with a tap."""
        return tool.access is not Access.HIGH and tool.risk is not Risk.HIGH

    def _to_phone(self, call: Call) -> str:
        """A question nobody answered at the computer goes to the phone. Returns what she says about it ("": it did not
        go, the question is cancelled as before)."""
        phone, tool = self.phone, self.registry.get(call.tool)
        if phone is None or tool is None or not phone.ready():
            return ""
        asked = i18n.localize(self.reactions.own_grammar(self._asked or self.permissions.question(tool, call.params)))
        if not self._phone_may_answer(tool):
            phone.tell(f"{asked}\n" + self.reactions.own_grammar(T(
                "На такое отвечают только за компьютером, так что я отменила.",
                "That kind is answered only at the computer, so I cancelled it.")))
            return ""
        qid = phone.ask(asked)
        if not qid:
            return ""
        self._phone_calls[qid] = call
        self._record(self._source(call), call.tool, "asked", True, T("вопрос ушёл на телефон", "the question went to the phone"))
        said = self.reactions.own_grammar(T("Спросила на телефоне.", "I've asked on your phone."))
        tail = self.reactions.pick("phone_sent") if self.reactions.profile is not None else ""
        return f"{said} {tail}".strip()

    def _check_phone(self) -> None:
        """The phone's answers (called from tick). "Да" runs the command at her next free moment, as if said here."""
        phone = self.phone
        if phone is None:
            return
        for qid, verdict in phone.pop_answers():
            call = self._phone_calls.pop(qid, None)
            if call is None:
                continue
            if verdict == "yes":
                self._record(self._source(call), call.tool, "confirmed", True, T("ответ «да» с телефона", "“yes” on the phone"))
                self._phone_ready.append(call)
                continue
            note = {"no": ("declined", T("С телефона ответили «нет», не делаю.", "The phone said “no”, so I'm not doing it.")),
                    "expired": ("declined", self.reactions.own_grammar(T(
                        "На телефоне не ответили, вопрос сняла.", "Nobody answered on the phone, so I withdrew the question."))),
                    }.get(verdict, ("declined", T("Вопрос на телефон не дошёл: ничего не делаю.",
                                                  "The question didn't reach the phone, so I'm not doing anything.")))
            self._record(self._source(call), call.tool, note[0], True, note[1])
            self.ui.bubble(note[1], "status")
            self._chat({"type": "her", "text": note[1], "kind": "status"})
        if self._phone_ready and self.at_rest():
            self._queue(_Confirmed(self._phone_ready.pop(0)), {}, "phone")

    def _open(self, where: str) -> None:
        """Opens a window of the application: "memory", "permissions", "activity", "agent" (tests' interfaces have none)."""
        opener = getattr(self.ui, "open", None)
        if opener is not None:
            try:
                opener(where)
            except Exception:  # noqa: BLE001 - a window that did not open never breaks the answer
                log.exception("could not open %s", where)

    def _journal(self) -> None:
        """"Что ты сегодня сделала" / "what did you do today" (docs/V3_PLAN.md F6): one sentence from the Activity log, and
        the Activity page opens with the details."""
        from .journal import day_summary

        if self.activity is None or not getattr(self.activity, "enabled", True):
            self._finish(Result.done(T("Журнал действий выключен: включить его можно в разделе «Разрешения» → «Журнал».",
                                       "The activity log is off: you can turn it on under Permissions → Activity.")))
            return

        def describe(tool_id: str) -> str:
            tool = self.registry.get(tool_id)
            return self._what(tool) if tool is not None else ""

        words = day_summary(self.activity.recent(500), describe, self.clock())
        lead = self.reactions.pick("journal") if self.reactions.profile is not None else ""
        self._finish(Result.done(f"{lead} {words}".strip()))
        self._open("activity")

    def _rules_locked(self, page: str) -> None:
        """A spoken or typed command tried to loosen a rule (docs/V3_PLAN.md F3): refused in one sentence, and the page
        that can do it opens. Only the Settings window (or her own question, answered at this computer) loosens rules."""
        if page == "agent":
            fact = T("Облачный режим включается только в окне настроек, в разделе «Разрешения». Открыла его.",
                     "Cloud mode is turned on only in the Settings window, on the Permissions page. I've opened it.")
        else:
            fact = T("Правила становятся мягче только в окне настроек, в разделе «Разрешения». Открыла его.",
                     "Rules only get looser in the Settings window, on the Permissions page. I've opened it.")
        lead = self.reactions.pick("rules_locked") if self.reactions.profile is not None else ""
        self._record("command", "assistant.rules", "blocked", False, fact)
        self._finish(Result.done(f"{lead} {fact}".strip()))
        self._open("permissions")

    def _rules_tighten(self, key: str, rule_name: str) -> None:
        """"Никогда не удаляй файлы" / "ask before moving files" (docs/V3_PLAN.md F3): tightening by voice works."""
        from . import rules_voice
        from .productivity.permissions import Rule

        action = rules_voice.BY_KEY.get(key)
        tools = [t for t in (self.registry.get(i) for i in (action.tools if action else ())) if t is not None]
        if action is None or not tools:
            self._finish(Result.fail(T("Такого действия у меня сейчас нет.", "I don't have that action right now.")))
            return
        rule = Rule.NEVER if rule_name == "never" else Rule.ASK
        changed = []
        for tool in tools:
            if self.permissions.rule(tool) is not rule:
                self.permissions.set_rule(tool, rule)
                self._note_always(tool.id, False)
                changed.append(tool.id)
        name = T(action.name_ru, action.name_en)
        if not changed:
            fact = T(f"Я и так спрашиваю, прежде чем {name}.", f"I already ask before I {name}.") if rule is Rule.ASK \
                else T(f"Мне и так нельзя {name}.", f"I'm already set to never {name}.")
        elif rule is Rule.NEVER:
            fact = T(f"Хорошо: {name} я больше не буду. Вернуть можно в разделе «Разрешения».",
                     f"Okay: I won't {name} any more. You can change that on the Permissions page.")
        else:
            fact = T(f"Хорошо: прежде чем {name}, буду спрашивать.", f"Okay: I'll ask before I {name}.")
        self._record("command", tools[0].id, "ran", True, fact)
        self._finish(Result.done(fact))

    def _rules_changed(self, rules: dict) -> None:
        """A rule changed on the Permissions page: into the settings, and saved."""
        productivity = getattr(self.settings, "productivity", None)
        if productivity is None:
            return
        productivity.rules = dict(rules)
        if self.on_settings is not None:
            self.on_settings()

    def _record(self, source: str, tool: str, decision: str, ok: bool = True, note: str = "") -> None:
        if self.activity is not None:
            shown = i18n.localize(note) if note else ""
            if shown == "I can't say that in English yet.":
                shown = note  # a log keeps what was said: the words as they were beat a line that says nothing
            self.activity.add(source, tool, decision, ok, shown)

    @staticmethod
    def _source(call: Call) -> str:
        return "model" if call.intent == "ai" else "command"

    def _stuck_after(self) -> float:
        """How long a command may think or act before the watchdog gives up on it. An agent task reports every step
        (that resets the clock), so its limit is one step's: the model's longest answer and the slowest tool."""
        if self._agent is not None and not self._agent.finished:
            return max(60.0, float(getattr(getattr(self.settings, "ai", None), "timeout_s", 90.0)) + 30.0)
        return 60.0

    GLANCE_EVERY_S = 8.0

    def _glance_tick(self, now: float) -> None:
        """Reacts to what's on screen (docs/IDEAS_PLAN.md item 10): every few seconds the title of the window in front, if
        it changed, is sorted into game / video (glance.py) and forgotten; the hidden-events gate decides whether she says
        anything. Off with her own remarks (ui.idle_remarks), in quiet mode and in focus mode; never while busy."""
        if now < getattr(self, "_next_glance", 0.0):
            return
        self._next_glance = now + self.GLANCE_EVERY_S
        if not self.settings.ui.idle_remarks or self.settings.voice.quiet or self._focused():
            return
        if (self.state is not State.WAITING or self._speech_busy() or self._generating or self._pending_ask is not None
                or self._pending_confirm is not None or self.power_saver):
            return
        try:
            from .tools import winapi

            title = winapi.title(winapi.front_window())
        except Exception:  # noqa: BLE001 - no window, nothing to say
            return
        from . import glance

        kind = glance.kind_of(title)
        changed = kind != getattr(self, "_glance_kind", "")
        self._glance_kind = kind  # the kind only: the title itself is not kept
        line = self.hidden.glance(kind) if kind and changed else ""
        if not line:
            idle, locked = self._presence()
            if not locked and idle < 60:
                line = self.hidden.glance("late")
        if not line:
            return
        self.ui.bubble(line, "reply")
        self._remark_at = now
        if self.settings.ui.idle_voice and not self.hidden.night():
            self._speak(line)

    def _switch_talk(self, previous: str) -> bool:
        """Drones talk to each other (docs/IDEAS_PLAN.md item 9): now and then the drone leaving says one of her recorded
        goodbyes, in her own voice, and the new drone answers with her line about exactly her. Only when it will be heard
        (voice on, not quiet, not text-only), through the hidden-events gate (easter eggs on, not minimal, not at night,
        once in 30 minutes at most, one switch in four). False: the plain switch."""
        play = getattr(self.speaker, "say_recorded", None)
        has = getattr(self.speaker, "has_recorded", None)
        if play is None or has is None or not self._voiced():
            return False
        goodbye, reply = self.hidden.switch_talk(previous, has)
        if not goodbye or not reply or not play(previous, goodbye):
            return False
        from .characters import BY_ID

        old = BY_ID.get(previous)
        name = old.name if old is not None else previous
        self._chat({"type": "her", "kind": "reply", "text": f"{name}: {goodbye}"})
        log.info("switch talk: %s said goodbye, %s answers", previous, self.character.id)
        self._finish(Result.done(reply), tool=None, append=True)
        return True

    def _days_store(self):
        """The knowledge store, while memory is on; None otherwise (nothing is noted, kept or said)."""
        if not getattr(self.settings, "memory_enabled", True):
            return None
        return getattr(self.registry, "knowledge", None)

    def _note_day(self, text: str) -> str:
        """"У меня в пятницу экзамен": kept as a dated note (dronedesk/days.py). The words for the chat, or ""."""
        store = self._days_store()
        if store is None:
            return ""
        import datetime as dt

        from . import days

        now = self.clock()
        note = days.note_from(text, dt.date.fromtimestamp(now), now)
        if note is None or not store.add_day(note):
            return ""
        log.info("a day noted: %s on %s", note.what, note.date)
        ru, en = days.saved_line(note, dt.date.fromtimestamp(now))
        return T(ru, en)

    def _day_remark(self, now: float) -> str:
        """At most one dated note a day brought up, in place of an idle line (docs/IDEAS_PLAN.md item 8)."""
        store = self._days_store()
        if store is None:
            return ""
        import datetime as dt

        from . import days

        moment = dt.datetime.fromtimestamp(now)
        if getattr(self, "_day_remark_on", None) == moment.date():
            return ""
        picked = days.remark(store.day_notes(moment.date()), moment)
        if picked is None:
            return ""
        note, flag, ru, en = picked
        store.mark_day(note, flag)
        self._day_remark_on = moment.date()
        return T(ru, en)

    def _focused(self) -> bool:
        focus = getattr(self.registry, "focus", None)
        return focus is not None and focus.active()

    def _focus_tick(self, now: float) -> None:
        """Focus mode's break and end, said like a timer (aloud even in quiet mode), and a distraction in front, once per
        session (docs/IDEAS_PLAN.md item 5)."""
        focus = getattr(self.registry, "focus", None)
        if focus is None or focus.session is None:
            return
        event = focus.due()
        if event == "break":
            self._announce(T("Половина фокуса позади. Встань, разомнись пять минут, потом продолжим.",
                             "Half of the focus session is done. Stand up and stretch for five minutes, then we go on."))
            return
        if event == "end":
            self._announce(T("Фокус закончен. Хорошо поработали, теперь отдохни.",
                             "The focus session is over. Good work, now take a rest."))
            return
        if now < getattr(self, "_next_distraction_check", 0.0):
            return
        self._next_distraction_check = now + 20.0
        names = list(getattr(getattr(self.settings, "focus", None), "distractions", []) or [])
        if not names:
            return
        try:
            from .tools import winapi

            title = winapi.title(winapi.front_window())
        except Exception:  # noqa: BLE001 - no window, no remark
            return
        found = focus.distraction(title, names)
        if found:
            left = focus.left_min()
            self.ui.bubble(T(f"Это {found}. До конца фокуса {left} мин — может, потом?",
                             f"That's {found}. {left} min of focus left — maybe later?"), "status")
            self._chat({"type": "her", "kind": "status",
                        "text": T(f"Это {found}. До конца фокуса {left} мин — может, потом?",
                                  f"That's {found}. {left} min of focus left — maybe later?")})

    @staticmethod
    def _what(tool) -> str:
        """A tool's description in her language for the status line; in English only one the catalog knows (a Russian one
        is never shown, and the lookup must not count as a sentence she failed to say)."""
        text = tool.description or tool.id
        if i18n.en():
            from .i18n_en import translate_sentence

            text = translate_sentence(text) or ""
        return text[:1].lower() + text[1:] if text else ""

    def _doing(self, tool) -> str:
        """The status line's words for a tool about to run (docs/V3_PLAN.md C1)."""
        what = self._what(tool)
        return T(f"Делаю: {what}…", f"Working: {what}…") if what else T("Делаю…", "Working…")

    def _hands(self):
        return getattr(self.registry, "hands", None)

    def _go_on(self, norm: str) -> bool:
        """"Продолжай" while her hands wait after the window changed (docs/V3_PLAN.md C4)."""
        hands = self._hands()
        if hands is None or not getattr(hands, "waiting_continue", False) or not _GO_ON.match(norm or ""):
            return False
        hands.go_on()
        self.ui.bubble(T("Продолжаю.", "Going on."), "status")
        self._chat({"type": "her", "text": T("Продолжаю.", "Going on."), "kind": "status"})
        return True

    def _count_down(self, tool, params: dict | None = None, cancel: threading.Event | None = None) -> bool:
        """C5: before anything the permissions mark as risky (it was just confirmed), "Выполню через 3… (Esc — отмена)" in
        the status line and the chat. False: cancelled (Esc, "стоп", the hotkey)."""
        seconds = int(self.countdown_s)
        if seconds <= 0 or getattr(tool, "access", None) is None or tool.access.value != "high":
            return True
        hands = self._hands()
        what = self._what(tool)
        note = T(f"Через {seconds} с: {what}. Esc — отмена.", f"In {seconds} s: {what}. Esc to cancel.") if what \
            else T(f"Выполню через {seconds} с. Esc — отмена.", f"Running it in {seconds} s. Esc to cancel.")
        self.ui.bubble(note, "status")
        self._chat({"type": "her", "text": note, "kind": "status"})
        cancel = cancel or self._plan_cancel
        if hands is None:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                if cancel.is_set():
                    return False
                time.sleep(0.05)
            return not cancel.is_set()
        return hands.count_down(T("Выполню", "Running it"), seconds, cancel)

    def halt(self) -> bool:
        """Esc twice (docs/V3_PLAN.md C4): whatever she is doing stops, in any app. False: she was doing nothing."""
        busy = self._working() or self.agent_running or self._pending_confirm is not None \
            or isinstance(self._pending_ask, AgentAsk) or self.speaker.speaking
        if not busy:
            return False
        log.info("stopped by Esc twice (%s)", self.state.name)
        self.speaker.stop()
        self._cancel_work()
        self.step_text = ""
        self._set(State.WAITING if self._by_name() else State.SLEEPING)
        self.ui.bubble(T("Остановила.", "Stopped."), "status")
        self._chat({"type": "her", "text": T("Остановила.", "Stopped."), "kind": "status"})
        return True

    @property
    def agent_running(self) -> bool:
        return self._agent is not None and not self._agent.finished

    def stop_agent(self) -> bool:
        """Stop the agent task (the Activity page's button). False: there was none."""
        if not self.agent_running and not isinstance(self._pending_ask, AgentAsk):
            return False
        self._cancel_work()
        self._set(State.WAITING if self._by_name() else State.SLEEPING)
        self.ui.bubble(T("Остановила задачу.", "I stopped the task."), "status")
        self._chat({"type": "her", "text": T("Остановила задачу.", "I stopped the task."), "kind": "status"})
        return True

    def _drop_agent_question(self) -> None:
        """Her question in the middle of a task is no longer open (sleep, a click, the listening time ran out): the task ends."""
        ask = self._pending_ask
        if isinstance(ask, AgentAsk):
            ask.run.stop()
            if self._agent is ask.run:
                self._agent = None

    def _agent_ready(self) -> bool:
        agent = getattr(self.settings, "agent", None)
        if agent is None or not agent.enabled or self.brain is None:
            return False
        if getattr(agent, "backend", "local") == "cloud":
            return True  # the cloud needs no local model; a missing key is said when a task starts (_run_agent)
        # Without the local model the commands keep everything, as before the agent existed.
        return self.ai is not None and self.settings.ai.enabled

    def _local_missing(self) -> bool:
        """Local mode without a working model: says so and returns True."""
        if self.brain is None or self.ai is None or not self.settings.ai.enabled:
            reason = T("Для задач нужна локальная модель: включите её в разделе «Разговор (ИИ)».",
                       "Tasks need the local model: switch it on under Local conversation.")
        else:
            if self.ai.status != "ready":
                self.ai.check()
            if self.ai.status == "not_installed":
                reason = T("Для задач нужна локальная модель, а она не установлена.",
                           "Tasks need the local model, and it isn't installed.")
            elif self.ai.status == "unavailable":
                reason = T("Локальная модель сейчас недоступна: проверьте, что Ollama запущена.",
                           "The local model isn't available: check that Ollama is running.")
            else:
                return False
        self._finish(Result.fail(reason))
        return True

    def cloud_key(self) -> str:
        """The cloud key from Windows Credential Manager ("" without one). Tests replace it."""
        from .agent.cloud import load_key

        return load_key()

    def _cloud_missing(self) -> bool:
        """Cloud mode without what it needs: says so and returns True."""
        from .agent import cloud

        if self.brain is None:
            reason = T("Агент сейчас недоступен.", "The agent isn't available now.")
        elif not cloud.available():
            reason = T("Для облачной модели не установлен пакет anthropic.", "The cloud model needs the anthropic package.")
        elif not self.cloud_key():
            reason = T("Для облачной модели нужен ключ: добавьте его в настройках, раздел «Агент».",
                       "The cloud model needs a key: add it in Settings, under Agent.")
        else:
            return False
        self._finish(Result.fail(reason))
        return True

    def _agent_takes(self, text: str) -> bool:
        """A request to do something that no command understood goes to the agent, not the one-step answer. Small talk
        and questions stay with the conversation."""
        if not self._agent_ready():
            return False
        from .ai import _ASKED_TO_ACT, is_small_talk

        lowered = text.lower().replace("ё", "е")
        asked = bool(_ASKED_TO_ACT.search(lowered)) or any(_DO.match(p.strip(" ,.!?")) for p in _JOIN.split(lowered))
        return asked and not is_small_talk(text)

    def _run_agent(self, task: str) -> None:
        if getattr(self.settings.agent, "backend", "local") == "cloud":
            if self._cloud_missing():
                return
        elif self._local_missing():
            return
        agent = self.settings.agent
        tools = agent_catalog.choose(task, self.registry, allowed=lambda tool: not self.permissions.blocked(tool))
        log.info("agent task: %d tools shown", len(tools))  # what was asked stays out of the log, as for every command
        run = AgentRun(task, self.brain, self.registry, self.permissions, tools,
                       limits=Limits(max_steps=max(1, min(12, int(agent.max_steps))),
                                     max_seconds=max(20.0, min(900.0, float(agent.max_seconds)))),
                       clock=self.clock, context=self.ai.context() if callable(getattr(self.ai, "context", None)) else "",
                       progress=self._agent_progress, before_risky=self._count_down,
                       record=lambda tool, decision, ok, note: self._record("agent", tool, decision, ok, note))
        self._agent = run
        self._set(State.THINKING)
        self.ui.bubble(T("Берусь за задачу…", "On it…"), "status")
        self._chat({"type": "her", "text": T("Берусь за задачу…", "On it…"), "kind": "status"})
        self._agent_turn(run, run.start(self._plan_cancel))

    def _agent_progress(self, kind: str, tool_id: str) -> None:
        """A step begins: the watchdog's clock starts again, and the bubble says what she is doing."""
        if self._cancelled():
            return
        self._entered = self.clock()
        if kind == "acting":
            self._set(State.EXECUTING)
            tool = self.registry.get(tool_id)
            what = i18n.localize(tool.description) if tool is not None and not i18n.en() else tool_id
            self.step_text = self._doing(tool) if tool is not None else T("Делаю…", "Working…")
            self.ui.bubble(T(f"Делаю: {what}", f"Working: {what}"), "status")
        else:
            self._set(State.THINKING)

    def _agent_turn(self, run: AgentRun, turn: Turn) -> None:
        """Where the task stands after a stretch of steps: finished, or waiting for the user."""
        if self._cancelled():
            run.stop()
            return
        if turn.kind == "done":
            if self._agent is run:
                self._agent = None
            text = turn.text or (T("Готово.", "Done.") if turn.ok else T("Не получилось.", "That didn't work."))
            self._finish(Result(turn.ok, text), tool=None)
            return
        question = turn.text
        if turn.kind == "confirm":
            question = f"{question} " + T("Скажи «да» или «нет».", "Say yes or no.")
        self._pending_ask = AgentAsk(question, run, turn.kind)
        self._say(question, "status", chips=self._yes_no() if turn.kind == "confirm" else None)
        self.awake_until = self.clock() + max(20.0, float(self.settings.wake.listen_window_s))
        self._set(State.LISTENING)

    def _agent_reply(self, ask: AgentAsk, text: str, norm: str) -> bool:
        """The user's words while a task waits for them. False: they are not an answer, so a new request (the task ends)."""
        run = ask.run
        if run.finished:
            return False
        if ask.kind == "confirm":
            if is_yes(norm):
                self._set(State.EXECUTING)
                turn = run.confirm(True, self._plan_cancel)
            elif is_no(norm) or (not i18n.en() and _NEGATION.search(norm)):
                turn = run.confirm(False, self._plan_cancel)
            else:
                run.stop()
                if self._agent is run:
                    self._agent = None
                return False
        else:
            if is_no(norm) or is_stop(norm):
                run.stop()
                if self._agent is run:
                    self._agent = None
                self._finish(Result.done(T("Хорошо, остановила задачу.", "Okay, I stopped the task.")), tool=None)
                return True
            self._set(State.THINKING)
            turn = run.answer(text, self._plan_cancel)
        self._agent = run
        self._agent_turn(run, turn)
        return True

    def _note(self, call: Call, result: Result) -> None:
        """What she just did, for the next phrase ("теперь найди…", "включи первый"): commands/context.py."""
        context = getattr(self.engine, "context", None)
        if context is not None:
            context.note(call.tool, call.params, result.ok)

    def _assistant_tool(self, tool: str, params: dict | None = None) -> None:
        if tool == "assistant.character":
            from .characters import BY_ID

            character = BY_ID.get(str((params or {}).get("id", "")))
            if character is None:
                self._finish(Result.fail("Не знаю такого дрона."))
            elif not character.selectable:
                self._finish(Result.fail(f"Аватар {character.name} ещё не готов, её пока нельзя выбрать."))
            elif character.id == self.character.id:
                self._finish(Result.done(f"Я и так {character.name}."))
            else:
                previous = self.character.id
                self.set_character(character)
                if self.on_character is not None:
                    self.on_character(character.id)  # the application changes the avatar, the persona, the settings
                self.reactions.feel("switch")
                if self._switch_talk(previous):  # the drone leaving said goodbye in her own voice; the new one answers her
                    return
                beat = self.hidden.switch_line()  # her first words: about the drone she replaced, the many switches, coming back
                first = beat.text
                if not first:
                    from .eggs import egg_line

                    arrive = egg_line(character.id, "arrive") if self.settings.ui.easter_eggs else ""
                    first = f"{character.line('greeting', f'Теперь я {character.name}.')} {arrive}".strip()
                self._finish(Result.done(first), tool=None)
                self._body(beat)
            return
        if tool in self.PART_F_TOOLS:  # docs/V3_PLAN.md Part F
            self._part_f_tool(tool, params or {})
            return
        if tool == "assistant.stop":
            self.speaker.stop()
            self._set(State.LISTENING)
        elif tool == "assistant.sleep":
            goodbye = re.search(r"\bпока\b", normalize(self._heard[0]))  # "пока" is a goodbye, not just "спи"
            line = self.reactions.pick("farewell" if goodbye else "sleep") or self.character.line("sleep", "Хорошо, отдыхаю.")
            self._speak(line)
            self.ui.bubble("Сплю. Нажми горячую клавишу или кликни, чтобы разбудить.", "status")
            self.sleep()
        elif tool == "assistant.help":
            self._finish(Result.done(HELP_TEXT_EN if i18n.en() else HELP_TEXT))
        elif tool == "assistant.repeat":
            self._finish(Result.done(self._last_spoken) if self._last_spoken else Result.fail("Мне пока нечего повторить."))
        elif tool == "assistant.easter":
            from .eggs import egg_line

            line = egg_line(self.character.id, str((params or {}).get("key", ""))) if self.settings.ui.easter_eggs else ""
            self._finish(Result.done(line) if line else Result.fail("Не поняла команду."))
        elif tool == "assistant.forget_chat":
            if self.ai is not None and hasattr(self.ai, "forget_chat"):
                self.ai.forget_chat()
            if getattr(self.engine, "context", None) is not None:
                self.engine.context.clear()  # and what she did a moment ago
            self._chat({"type": "forget"})  # the chat's history goes too
            self._finish(Result.done("Забыла наш разговор. Начнём сначала."))
        elif tool == "assistant.voice_volume":
            voice = self.settings.voice
            before = voice.volume
            voice.volume = round(max(0.1, min(1.0, voice.volume + float((params or {}).get("delta", 0)))), 2)
            if self.on_settings is not None:
                self.on_settings()
            if voice.volume == before:
                self._finish(Result.done("Громче уже некуда." if before >= 1.0 else "Тише уже некуда."))
            else:
                self._finish(Result.done(f"Хорошо, {'громче' if voice.volume > before else 'тише'}."))
        elif tool == "assistant.quiet":
            on = bool((params or {}).get("on"))
            if on == self.settings.voice.quiet:
                self._finish(Result.done("Я и так отвечаю только текстом." if on else "Я и так говорю вслух."))
                return
            self._set_quiet(on)
            lead = self.character.line("quiet_on" if on else "quiet_off")
            self._finish(Result.done(f"{lead} Отвечаю только текстом. Таймеры и будильник всё равно скажу вслух.".strip() if on
                                     else (lead or "Снова говорю вслух.")))

    def _set_quiet(self, on: bool) -> str:
        """Quiet mode on or off (by voice, or as a step of a routine); the words for it."""
        if on != self.settings.voice.quiet:
            self.settings.voice.quiet = on
            if on:
                self.speaker.stop()
            if self.on_quiet is not None:
                self.on_quiet(on)  # the application saves the setting and ticks the menu
        return "Тихий режим включён." if on else "Снова говорю вслух."

    def _converse(self, text: str) -> None:
        if self.ai is None or not self.settings.ai.enabled:
            self._finish(Result.fail("Не поняла команду."))
            return
        if self.ai.status not in ("ready",):
            self.ai.check()
        if self.ai.status == "not_installed":
            self._finish(Result.fail("Не поняла команду. Для разговоров нужна локальная модель — она не установлена."))
            return
        if self.ai.status == "unavailable":
            self._finish(Result.fail("Не поняла команду. Локальная модель сейчас недоступна."))
            return
        if self._cancelled():
            return
        self._set(State.THINKING)
        noted = self._note_day(text)
        spoken: list[str] = []

        def on_sentence(sentence: str) -> None:
            if self._cancelled():
                return
            sentence = sentence[:1].upper() + sentence[1:]  # a small model often starts in lower case
            spoken.append(sentence)
            if self.state is not State.SPEAKING and self._voiced():
                self._set(State.SPEAKING)
            self._speak(sentence, append=len(spoken) > 1)
            self.ui.bubble(" ".join(spoken), "reply")

        # Who answers and in what mood: the active drone's history only (no stale personality from the previous drone),
        # and one line about how she feels right now.
        self.ai.character_id = self.character.id
        self.ai.mood_note = self.reactions.mood_note()
        # Two-stage routing: the category of the request picks the few extra tools the model sees (never high-risk ones),
        # and only the saved memories that share words with the request go into the prompt.
        from .productivity import routing

        self.ai.extra_tools = routing.tools_for(text, self.registry)
        services = getattr(self.registry, "services", None)
        relevant = services.memory.relevant(text) if services is not None else []
        saved = "Saved by the user: " if i18n.en() else "Сохранено пользователем: "
        self.ai.memory_note = (saved + "; ".join(relevant) + ".") if relevant else ""
        cancel = self._cancel_ai
        talker = self._talker = object()
        self._generating = True
        streamed: list[str] = []

        def on_piece(piece: str) -> None:
            """The chat shows the answer as the model writes it (docs/V3_PLAN.md Part B: no fake waiting)."""
            if cancel.is_set() or self._cancelled():
                return
            if not streamed:
                self._chat({"type": "stream", "phase": "start"})
            streamed.append(piece)
            self._chat({"type": "stream", "phase": "piece", "text": piece})

        try:
            if _takes_pieces(self.ai):
                answer = self.ai.ask(text, on_sentence, cancel, on_piece=on_piece)
            else:
                answer = self.ai.ask(text, on_sentence, cancel)
        finally:
            if self._talker is talker:  # a cancelled answer that ends late must not end the next one
                self._talker, self._generating = None, False
        if streamed:  # what was written stays only as what she really said; an action or a slip goes away
            if isinstance(answer, str) and spoken and not self._cancelled():
                self._chat({"type": "stream", "phase": "end", "text": " ".join(spoken)})
            else:
                self._chat({"type": "stream", "phase": "abort"})
        elif isinstance(answer, str) and spoken and not self._cancelled():
            self._chat({"type": "her", "text": " ".join(spoken), "kind": "reply"})  # a model that cannot stream: all at once
        if noted:  # said plainly, so that the user knows what she keeps and how to wipe it
            self._chat({"type": "her", "kind": "status", "text": self.reactions.own_grammar(noted)})
        if self._cancelled():
            return  # cancelled while the model was answering: neither what it says nor what it proposes
        if isinstance(answer, str) and not spoken:
            self._finish(Result.fail(answer))  # a clarification or refusal that was never spoken
            return
        if isinstance(answer, Proposal):
            log.info("model proposed %s %s", answer.tool, sorted(answer.params))  # the names only: the values are what was said
            if answer.tool in _WEB_TOOLS and not _ASKED_FOR_THE_WEB.search(normalize(text)):
                log.info("the model proposed %s without being asked to: not opened", answer.tool)
                self._finish(Result.done("Не поняла, что нужно. Если надо найти, скажи: «найди …»."))
                return
            if answer.tool in _WRITING_TOOLS and not _ASKED_TO_WRITE.search(normalize(text)):
                log.info("the model proposed %s without being asked to: not written", answer.tool)
                self._finish(Result.done("Не поняла, что нужно. Если надо записать, скажи: «запиши …»."))
                return
            tool = self.registry.get(answer.tool)
            known = {k: v for k, v in answer.params.items() if tool is None or k in tool.params}  # an invented extra is dropped
            if tool is not None:
                from .productivity.routing import repair as repair_params

                known = repair_params(tool, known, self.clock())  # one pass over the usual slips; the registry still decides
            self._run(Call(answer.tool, known, "ai"))
            return
        if answer is None:
            if not cancel.is_set():
                self._finish(Result.fail("Локальная модель не ответила."))
            return
        self._after_reply(ok=True, spoke=bool(spoken))

    # ============================================================ speech out

    def _say(self, text: str, kind: str, own: bool = False, chips: list | None = None) -> None:
        """`own`: the text is her own line (her library), already in her grammar; otherwise it is the tools' or the
        engine's wording, which speaks of the assistant as a she, and N turns it into a he. `chips`: the chat's buttons."""
        if self._cancelled():
            return
        if not own:
            text = self.reactions.own_grammar(text)
        self.ui.bubble(text, kind)
        self._chat({"type": "her", "text": text, "kind": "question" if chips else kind, "chips": chips or []})
        self._speak(text)
        self._show_mood()

    def _finish(self, result: Result, tool: str | None = "", params: dict | None = None, append: bool = False) -> None:
        """Say how it went. `tool`: the command that produced the result, so her manner can frame it (reactions.present;
        "" = no command, e.g. the engine's own reply); None = the text already is her own words, said as it is.
        `append`: said after what is being said now instead of over it (the new drone answering the old one)."""
        if self._cancelled():
            return  # cancelled by sleep: no result, no speech, no change of state
        self._last_activity = self.clock()
        self.step_text = ""
        chips = self._chips_for(result, tool)  # from the tool's own result: her framing below keeps only the words
        if tool is not None:
            self._last_fact = result  # what the tool itself said: "почему не работает?" explains this, not her remark
        # N is a he, and the tools speak of the assistant as a she ("Не нашла."): only THEIR words are turned, never her
        # own lines, which are written in her grammar already ("она сказала" in N's line about V stays as it is).
        grammar = self.reactions.own_grammar
        if tool is not None and self.reactions.profile is not None:
            raw = result.say
            framed = self.reactions.present(tool, params or {}, result.ok, raw)
            if tool and self.reactions.intensity > 0.0:  # a command ran: the session's moments (hidden.py), at most one remark, the fact kept
                framed = self.hidden.after(tool, params or {}, result.ok, raw, framed)
            if raw and raw in framed:
                framed = framed.replace(raw, grammar(raw), 1)
            result = Result(result.ok, framed, result.detail)
        elif tool is not None:
            result = Result(result.ok, grammar(result.say), result.detail)
        if self._say_first:
            first, self._say_first = self._say_first, ""
            result = Result(result.ok, f"{grammar(first)} {result.say}", result.detail)
        self.last_result = result
        self._show_mood()
        shown = result.say
        if not result.ok and result.detail and len(result.detail) <= 90:
            shown = f"{result.say}\nПричина: {result.detail}"  # the user sees why, not just that it failed
        self.ui.bubble(shown, "success" if result.ok else "error")
        chat_text = shown
        if result.ok and result.detail and tool in _READ_IN_FULL:
            chat_text = f"{shown}\n\n{result.detail.strip()}"  # a summary: the chat has room for all of it, the bubble does not
        self._chat({"type": "her", "text": chat_text, "kind": "success" if result.ok else "error", "chips": chips})
        if self.state is State.SLEEPING and not getattr(self._mine, "began_asleep", False):
            return  # she was put to sleep while the command ran: its result is shown, and she stays asleep
        # (A command typed while she slept is another matter: an instant answer of her own, "who are you?", changes no
        # state on the way, so it found her SLEEPING here and was shown but never said. Found 2026-12-20.)
        self._speak(result.say, append=append)
        self._after_reply(result.ok, spoke=True)

    def _after_reply(self, ok: bool, spoke: bool) -> None:
        self.awake_until = self.clock() + self.settings.wake.listen_window_s
        if not ok:
            self._set(State.ERROR)
        elif spoke and self._voiced():
            self._set(State.SPEAKING)
        else:
            self._settle()

    def speech_finished(self) -> None:
        """Speaker callback: playback ended (or was cut off).

        An event from an utterance that is already history must not end the current one, so
        this acts only when nothing is being said, queued or still generated; tick() is the
        backstop if the last event never arrives."""
        if self.state not in (State.SPEAKING, State.ERROR):
            return
        if self._speech_busy() or self._generating:
            return
        self._settle()
        if self.listener is not None:
            self.listener.reset()  # drop anything the mic caught of DroneDesk's own voice

    def shutdown(self) -> None:
        self._cancel_ai.set()
        self.speaker.stop()
        if self.listener is not None:
            self.listener.close_mic()
        self._set(State.OFF)
        if self._threaded:
            # The worker must get the word even with a full queue: what waits there is dropped (nothing new runs
            # while she is closing), then the sentinel goes in. A command already running finishes on its own.
            while True:
                try:
                    self._jobs.put_nowait(None)
                    break
                except queue.Full:
                    try:
                        self._jobs.get_nowait()
                    except queue.Empty:
                        pass
