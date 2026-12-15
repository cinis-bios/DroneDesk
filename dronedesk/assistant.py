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
from enum import Enum
from typing import Any, Callable, Protocol

from .ai import LocalAI, Proposal
from .calibration import MAX_LEARNED, NameCalibration
from . import i18n
from .commands import english
from .commands.engine import Ask, Call, Compound, Engine, NoMatch, Plan, Reply
from .commands.repair import repair
from .commands.normalize import normalize
from .config import Settings
from .idle import presence as _presence
from .productivity.permissions import Permissions
from .productivity.plan import Executor, PlanError
from .productivity.plan import check as check_plan
from .hidden import Beat, Hidden, Usage
from .reactions import Reactions, classify
from .tools.base import Registry, Result, Risk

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


def is_yes(norm: str) -> bool:
    """A clear yes. "да нет", "ага, не надо", "давай потом" start like one and are not; nor is a long sentence that happens to.
    In English: "yes", "sure", "go ahead"; "yes, no", "sure, not now" are not."""
    if i18n.en():
        t = english.normalize_en(norm)
        return bool(english.YES.match(t)) and not _NEGATION_EN.search(t) and len(t.split()) <= 4
    return bool(_YES.match(norm)) and not _NEGATION.search(norm) and len(norm.split()) <= 3


_NEGATION_EN = re.compile(r"\b(?:no|not|dont|do not|cancel|stop|later|wait|never)\b")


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


class Assistant:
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
        self.permissions = Permissions(getattr(getattr(settings, "productivity", None), "grants", ()) or ())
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
        self.reactions.set_character(self.character)
        self.reactions.intensity = self._personality()
        # The hidden events (hidden.py): the drones' world, the dialogue chains, the moments the session creates; the one
        # gate for everything she says unasked. The opt-in count of what she opens is kept only by the real application.
        from .config import data_dir

        self.hidden = Hidden(settings, self.reactions, clock, usage=Usage(data_dir() / "usage.json" if threaded else None))
        self._last_fact: Result | None = None  # the last command's result as the tool wrote it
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
        if self.settings.voice.quiet and not force:
            return
        now = self.clock()
        self._recent_said = [(t, s) for t, s in self._recent_said if now - t < 15][-6:] + [(now, text)]
        self._last_busy = now
        deliver = getattr(self.speaker, "set_delivery", None)
        if deliver is not None and not append:
            deliver(*self.reactions.delivery())  # her pace and pauses, with her mood in them (same voice model)
        say = getattr(self.speaker, "say_late", self.speaker.say) if force else self.speaker.say
        say(text, append=append)

    def _warm_models(self) -> None:
        """She was called: what rests in between (the language model, the voice model) comes back to memory meanwhile."""
        if self.ai is not None:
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
        if self.settings.voice.quiet and not announcing:
            return False
        return bool(getattr(self.speaker, "ready", True))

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
        if self.ai is not None and self.settings.ai.enabled:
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
        self._maybe_idle_remark(now)
        if self._held is not None and now > self._held[1]:
            held_text, _until, held_doubtful = self._held
            self._held = None
            self.submit(held_text, held_doubtful)  # nothing came after it: it was the whole command
        if state is State.LISTENING and now >= self.awake_until:
            if self._pending_confirm is not None:
                # A question that nobody answered must not stay armed: "да" said an hour later is not an answer to it.
                self._pending_confirm = None
                self.ui.bubble("Не услышала подтверждения, отменила.", "status")
            self._pending_ask = None
            self._set(State.WAITING if self._by_name() else State.SLEEPING)
            if not self._by_name() and self.listener is not None:
                self.listener.close_mic()
        elif state in (State.SPEAKING, State.ERROR):
            idle = not self._speech_busy() and not self._generating
            dwell = 2.0 if state is State.ERROR else 0.8  # an error stays readable even when silent
            # The hard limit only catches a lost end-of-speech event. It used to be 30 s, which cut
            # long answers off mid-sentence; while anything is still being said or composed it waits.
            if (idle and now - self._entered >= dwell) or (idle and now - self._entered > 30) or now - self._entered > 300:
                self._settle()
        elif state in (State.THINKING, State.EXECUTING) and now - self._entered > 60:
            log.warning("%s for over 60 s; giving up", state.name)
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
        quiet = getattr(getattr(self.settings, "productivity", None), "quiet_reminders", False)
        if quiet:
            self.ui.bubble(text, "success")
            return
        self._announce(text)

    def at_rest(self) -> bool:
        """Nothing is being said, heard or done, and she was not sent to sleep: a moment for a remark of her own."""
        return (self.state in (State.WAITING, State.SLEEPING) and not self._manual_sleep and not self._speech_busy()
                and not self._generating and self._pending_ask is None and self._pending_confirm is None)

    def greet(self, text: str) -> bool:
        """Her greeting when she steps out of the intro (ui/intro.py): said in her voice, unless quiet mode is on or she
        is in the middle of something. Not a command; the bubble is the application's. True: it is being said."""
        if not text or self.settings.voice.quiet or self._speech_busy() or self._generating:
            return False
        if self.state not in (State.SLEEPING, State.WAITING, State.OFF):
            return False
        self._speak(text)
        return True

    def _announce(self, text: str) -> None:
        """Words she was asked to say at a set time. Not a command: it opens no microphone and changes nothing she waits
        for. From sleep she says it and goes back to sleep; while she is busy it is queued behind what she is saying."""
        log.info("a timer fell due")
        self.ui.bubble(text, "success")
        busy = self.state not in (State.SLEEPING, State.WAITING, State.LISTENING) or self._speech_busy() or self._generating
        self._speak(text, append=busy, force=True)  # a timer is said aloud even in quiet mode
        if not busy and self._voiced(announcing=True) and self.state in (State.SLEEPING, State.WAITING):
            asleep = self.state is State.SLEEPING
            self._set(State.SPEAKING)
            if asleep:
                self._resume = State.SLEEPING

    def _maybe_idle_remark(self, now: float) -> None:
        """Now and then, in a long quiet stretch, one line of her own. Never while anything is said, composed, asked or
        running; never right after the user spoke; not when nobody is there or the screen is locked; never the same line
        twice in a row. Shown in the bubble; said aloud only with `ui.idle_voice` (off by default). `ui.idle_remarks`
        switches it off altogether."""
        if not self.settings.ui.idle_remarks or now < self._next_idle or self._personality() <= 0.0:
            return
        if (self.state is not State.WAITING or self._speech_busy() or self._generating or self.calibration is not None
                or self._pending_ask is not None or self._pending_confirm is not None or self.power_saver
                or self.hidden.quiet_now()
                or now - self._last_activity < IDLE_EVERY_S[0] / 3):
            return
        self._next_idle = now + random.uniform(*IDLE_EVERY_S) / max(0.3, self._personality())  # a calmer her speaks up less often
        idle, locked = self._presence()
        if locked or idle > 10 * 60:
            return  # nobody to say it to
        line = self.reactions.pick("idle") if self.reactions.profile is not None else ""
        if not line:
            return
        self.ui.bubble(line, "reply")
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
                if self.ai is not None and self.settings.ai.enabled:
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
            if is_stop(norm) or (strength == "strong" and is_stop(rest or "")):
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
            self._set(State.LISTENING)
            if not self._listening_shown:
                self._listening_shown = True
                self.ui.bubble("Слушаю...", "status")
            if self.ai is not None and self.settings.ai.enabled:
                self._warm_models()
            return
        command = self._refine(command, accurate, bool(strength))
        if self._should_hold(command):
            # "поставь музыку" with nothing after it may be a whole command or the first half of one: wait a moment
            # for the rest instead of running the half (the bug: the half ran and the rest was thrown away)
            self._held = (command, self.clock() + self.settings.wake.continue_window_s, dict(doubtful or {}))
            self._set(State.LISTENING)
            self.ui.bubble(f"{command} …", "heard")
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

    def submit(self, text: str, doubtful: dict | None = None) -> None:
        """Hand a command to the worker (also used for typed input). `doubtful` = {word: gap} of the
        words that sounded English-ish (speech/doubt.py), for the respelling of search queries."""
        now = self.clock()
        if normalize(text) == self._last_submit[0] and now - self._last_submit[1] < 2.0:
            log.info("the same command twice in a row: once")
            return
        self._last_submit = (normalize(text), now)
        self._last_activity = now
        self.hidden.note_phrase()
        self._warm_voice()
        self.ui.bubble(text, "heard")
        self._cancel_ai.set()
        if self._threaded:
            try:
                self._jobs.put_nowait((text, doubtful or {}, self._job_epoch))
            except queue.Full:
                self.ui.bubble("Подожди, я ещё занята прошлой командой.", "status")
        else:
            self._handle(text, doubtful or {})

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
        if self._cancelled():
            return
        norm = normalize(text)

        if self.settings.stt.diagnostic and self._pending_confirm is None and self._pending_ask is None:
            self._diagnose(text, doubtful or {})
            return

        if self._pending_confirm is not None:
            call, self._pending_confirm = self._pending_confirm, None
            if is_yes(norm):
                self._run(call, confirmed=True)
                return
            if is_no(norm) or (not i18n.en() and _NEGATION.search(norm)):
                self._finish(Result.done("Хорошо, не делаю."))
                return
            # Anything else is a new request; the old one is dropped, not executed.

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
                    self.ui.bubble(fixed, "heard")
                    text, outcome = fixed, again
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
        if self.reactions.profile is None:
            return False
        kind = classify(normalize(text))
        if kind is None:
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
                self.ui.bubble(shown, "heard")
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
        self.ui.bubble(fixed, "heard")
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
            if tool is None or self.permissions.needs_confirmation(tool):
                self._finish(Result.fail("Одну из этих команд я пока не могу выполнить, поэтому не делаю ни одной."))
                return
        self._set(State.EXECUTING)
        said: list[str] = []
        for call in compound.calls[:-1]:
            if self._cancelled():
                return  # put to sleep between the parts: the rest does not run
            if self.entities is not None and call.params.get("query"):
                found = self.entities.resolve(str(call.params["query"]), call.tool)
                if found.status in ("exact", "sound"):
                    call.params["query"] = found.query
            result = self.registry.execute(call.tool, call.params, self._plan_cancel)
            self._note(call, result)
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
            if self.permissions.needs_confirmation(tool):
                self._finish(Result.fail("Одну из этих команд нужно подтверждать отдельно, поэтому не делаю ни одной."))
                return
            reason = self.registry.unavailable(tool)
            if reason and not step.optional:
                self._finish(Result.fail(reason))
                return
        self._set(State.EXECUTING)
        result = Executor(self.registry).run(plan.steps, self._plan_cancel)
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
        if self._cancelled():
            return
        if call.tool.startswith("assistant."):
            self._assistant_tool(call.tool, call.params)
            return
        tool = self.registry.get(call.tool)
        if tool is None:
            self._finish(Result.fail("Эта команда пока не поддерживается."))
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
            if self.reactions.profile is not None and self.reactions.lines.get("confirm"):
                question = self.reactions.lead("confirm", question)  # her lead-in; the question itself is the permission's
            self._say(f"{question} Скажи «да» или «нет».", "status")
            self.awake_until = self.clock() + 20
            self._set(State.LISTENING)
            return
        self._set(State.EXECUTING)
        result = self.registry.execute(call.tool, call.params, self._plan_cancel)
        if self._cancelled():
            return  # it may have been done, but nobody waits for it any more
        if not result.ok and call.tool == "music.play" and self.latinizer is not None:
            # nothing found: the Russian spelling of an English name is the likely culprit, so respell every word once
            text, doubtful = self._heard
            fixed = self.latinizer.fix(text, doubtful, everything=True) if doubtful else text
            again = self.engine.match(fixed) if fixed != text else None
            if isinstance(again, Call) and again.tool == call.tool and again.params.get("query") != call.params.get("query"):
                self._keep_capitals(again, fixed)
                self.ui.bubble(fixed, "heard")
                result = self.registry.execute(again.tool, again.params, self._plan_cancel)
                call = again
        self._note(call, result)
        if call.intent == "ai" and result.ok and hasattr(self.ai, "acted"):
            self.ai.acted()  # it really happened: only now does it become part of the conversation
        self._finish(result, call.tool, call.params)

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
                self.set_character(character)
                if self.on_character is not None:
                    self.on_character(character.id)  # the application changes the avatar, the persona, the settings
                self.reactions.feel("switch")
                beat = self.hidden.switch_line()  # her first words: about the drone she replaced, the many switches, coming back
                first = beat.text
                if not first:
                    from .eggs import egg_line

                    arrive = egg_line(character.id, "arrive") if self.settings.ui.easter_eggs else ""
                    first = f"{character.line('greeting', f'Теперь я {character.name}.')} {arrive}".strip()
                self._finish(Result.done(first), tool=None)
                self._body(beat)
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
            self.settings.voice.quiet = on
            if on:
                self.speaker.stop()
            if self.on_quiet is not None:
                self.on_quiet(on)  # the application saves the setting and ticks the menu
            lead = self.character.line("quiet_on" if on else "quiet_off")
            self._finish(Result.done(f"{lead} Отвечаю только текстом. Таймеры и будильник всё равно скажу вслух.".strip() if on
                                     else (lead or "Снова говорю вслух.")))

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
        try:
            answer = self.ai.ask(text, on_sentence, cancel)
        finally:
            if self._talker is talker:  # a cancelled answer that ends late must not end the next one
                self._talker, self._generating = None, False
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

    def _say(self, text: str, kind: str, own: bool = False) -> None:
        """`own`: the text is her own line (her library), already in her grammar; otherwise it is the tools' or the
        engine's wording, which speaks of the assistant as a she, and N turns it into a he."""
        if self._cancelled():
            return
        if not own:
            text = self.reactions.own_grammar(text)
        self.ui.bubble(text, kind)
        self._speak(text)
        self._show_mood()

    def _finish(self, result: Result, tool: str | None = "", params: dict | None = None) -> None:
        """Say how it went. `tool`: the command that produced the result, so her manner can frame it (reactions.present;
        "" = no command, e.g. the engine's own reply); None = the text already is her own words, said as it is."""
        if self._cancelled():
            return  # cancelled by sleep: no result, no speech, no change of state
        self._last_activity = self.clock()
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
        if self.state is State.SLEEPING:
            return  # she was put to sleep while the command ran: its result is shown, and she stays asleep
        self._speak(result.say)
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
