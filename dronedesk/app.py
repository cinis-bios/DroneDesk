"""Starts DroneDesk: builds every part, wires them through Qt signals, and shuts down cleanly.

Startup never blocks on a model: the avatar appears at once, and the voice
(Piper, ~7 s), the recogniser (GigaAM, ~5 s) and the program list load on
background threads while DroneDesk already shows she is waking up.
"""

from __future__ import annotations

import hashlib
import math
import json
import logging
import logging.handlers
import random
import sys
import time
import threading
import winreg
from pathlib import Path

from PySide6.QtCore import QLockFile, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import QActionGroup, QCursor, QIcon
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import __version__
from .ai import LocalAI, build_context
from . import i18n, io_mode, tiers
from .i18n import T, state_label
from .assistant import Assistant, State
from .catalog import Catalog
from .chat_log import ChatLog
from .commands.custom import CustomStore
from .entities import EntityStore
from .latinize import Latinizer
from .commands.engine import Engine
from .config import APP_DIR, MODELS_DIR, Settings, data_dir
from .memory import AliasStore
from .speech.stt import Listener, SttError, input_devices
from .speech.rvc_client import RvcError
from .speech.tts import Speaker, VoiceError, check_voice
from .speech.xtts_client import XttsError
from .tools import build_registry
from .avatar.rig import Rig
from .brand import PRODUCT, TAGLINE, WAKE_NAME
from .ui.avatar import Avatar
from .ui.icons import app_icon
from .ui.bubble import Bubble
from .ui import dialogs as ui_dialogs, utility_motion
from .ui.dialogs import SettingsDialog, AliasDialog, CommandsDialog
from .ui.productivity_panels import MemoryPanel, ReminderCard, RemindersPanel
from .productivity import setup as productivity_setup
from .ui.live import Hub
from .ui.look_page import Place
from .ui.hotkey import CHAT_DEFAULTS, CHAT_SPARES, Hotkey, held_elsewhere, hotkey_label, norm
from .power import PowerSaver, read_power
from .knowledge import Knowledge
from .schedule import Schedule, load_ics_sources
from .timers import TimerBook, clock_text
from .ui.placement import CORNERS, SNAP, anchored, area_for, clamped, corner, corner_at, old_corner_at, reach, standing
from .ui.tray_popup import TrayPopup, TrayState
from .ui.uistate import UiState, to_ui

log = logging.getLogger("dronedesk")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


class Bridge(QObject):
    """Everything crossing from a worker thread into the GUI goes through these signals."""

    part_failed = Signal(str, str)  # ("voice" | "hearing", what broke): the crash catcher (health.py)

    state = Signal(object)
    bubble = Signal(str, str)
    mic_level = Signal(float)
    voice_level = Signal(float)
    speech_ended = Signal()
    heard_final = Signal(str, str, object)  # text, second recogniser's text ("" when there is none), {word: gap} of English-sounding words
    heard_partial = Signal(str)
    stt_ready = Signal()
    problem = Signal(str)
    slow_reply = Signal()  # the voice was slow to start several times (tts.Speaker.on_slow)
    voice_ready = Signal()
    character = Signal(str)  # the assistant switched the drone by voice ("переключись на Ви")
    event = Signal(str)  # the character should react: timer | alarm | charge
    quiet = Signal(bool)  # quiet mode was switched by voice ("тихий режим")
    reminder = Signal(int, str, str)  # a reminder was said: id, words, related file -> the reminder card
    chat = Signal(object)  # a message for the chat (docs/V3_PLAN.md Part B): {"type": "me" | "me_fix" | "her" | "stream", ...}
    status = Signal(str)  # her hands' own words for the status line: paused, a countdown, "say continue" ("" = back to the state)
    point = Signal(object, str, float)  # ring this screen rectangle (physical pixels) with this label for so many seconds
    later = Signal(object)  # a function to run on the interface's thread (dictation's words, read on the recogniser's worker)
    open = Signal(str)  # her answer opens a window: "memory" | "permissions" | "activity" (docs/V3_PLAN.md F3, F5, F6)


class _UiAdapter:
    """The Assistant's Ui protocol, delivered to the GUI thread as queued signals."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge

    def state_changed(self, state: State) -> None:
        self.bridge.state.emit(state)

    def bubble(self, text: str, kind: str) -> None:
        self.bridge.bubble.emit(text, kind)

    def chat(self, event: dict) -> None:
        self.bridge.chat.emit(dict(event))

    def open(self, where: str) -> None:
        self.bridge.open.emit(str(where))


def lowest_priority() -> None:
    """The calling thread runs at idle priority (Windows): a model coming back must not slow her hearing. Best effort."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentThread.restype = ctypes.c_void_p
        kernel32.SetThreadPriority.argtypes = [ctypes.c_void_p, ctypes.c_int]
        kernel32.SetThreadPriority(kernel32.GetCurrentThread(), -15)  # THREAD_PRIORITY_IDLE
    except Exception:  # noqa: BLE001 - not Windows, or refused: it simply loads at normal priority
        log.debug("could not lower the thread's priority", exc_info=True)


class SilentSpeaker:
    """Used when the configured voice is missing: DroneDesk answers in the bubble only,
    and never substitutes another voice."""

    speaking = False
    busy = False
    current_text = ""
    ready = False

    def say(self, text: str, append: bool = False) -> None:
        pass

    def stop(self) -> None:
        pass

    def load(self) -> None:
        pass

    def close(self) -> None:
        pass


_CRASH_LOG = None  # kept open for faulthandler


def _setup_logging() -> Path:
    logs = data_dir() / "logs"
    logs.mkdir(exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(logs / "nori.log", maxBytes=1_000_000, backupCount=3,
                                                   encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if sys.stderr is not None:
        root.addHandler(logging.StreamHandler())
    # A program started without a console (pythonw) loses every traceback and every native crash. Both now leave a
    # trace: Python exceptions go to the log, and a crash in native code (the audio library, a model runtime) leaves
    # the stack of every thread in crash.log next to it.
    def log_exception(kind, value, trace) -> None:
        logging.getLogger("dronedesk").critical("unhandled exception", exc_info=(kind, value, trace))

    sys.excepthook = log_exception
    threading.excepthook = lambda a: log_exception(a.exc_type, a.exc_value, a.exc_traceback)
    try:
        import faulthandler

        global _CRASH_LOG
        _CRASH_LOG = open(logs / "crash.log", "a", encoding="utf-8")
        _CRASH_LOG.write(f"\n--- started {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        _CRASH_LOG.flush()
        faulthandler.enable(_CRASH_LOG, all_threads=True)
    except OSError:
        pass
    return logs


def set_autostart(enabled: bool) -> None:
    """Opt-in only (a checkbox in Настройки); a per-user Run entry, no admin rights."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    command = f'"{pythonw}" "{APP_DIR / "start_dronedesk.pyw"}"'
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, PRODUCT, 0, winreg.REG_SZ, command)
        for name in ("NORI2",) if enabled else (PRODUCT, "NORI2"):  # "NORI2": the entry of earlier versions
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass


MODELS_AFTER_MS = 800  # the models start loading this long after her window is up (idea 15)
RESTART = 3  # exit code: start_dronedesk.pyw starts the program again (it restarts on any code but 0)


class DroneDeskApp:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self._born = time.perf_counter()  # for "interface ready in X s" (idea 15: she shows first, the models load after)
        self.settings = Settings.load()
        i18n.set_language(self.settings.ui.language, self.settings.ui.clock_format)  # before anything says a word
        try:  # the performance tier (Light / Medium / High) picks the voice engines before the voice is built
            self.tier, changed = tiers.settle(self.settings)
            if changed:
                self.settings.save()
        except Exception:  # noqa: BLE001 - the settings as they are still work
            log.exception("performance tier check failed")
            self.tier = "medium"
        self._slow_said = False  # "try Light" is suggested at most once a run
        self.bridge = Bridge()
        data = data_dir()
        self.aliases = AliasStore(data / "aliases.json")
        self.screenshot_dir = Path.home() / "Pictures" / "DroneDesk"
        self.catalog = Catalog(self.aliases, data / "apps-cache.json", self.screenshot_dir)
        self.timers = TimerBook(data / "timers.json")  # timers and reminders survive a restart
        self.knowledge = Knowledge(data / "knowledge.json")  # facts, tasks and notes the user told her to keep
        self.schedule = Schedule(data / "schedule.json")  # meetings and repeating reminders
        # The productivity layer (dronedesk/productivity): reminders with history, files, documents, memory, connectors, Google.
        self.productivity = productivity_setup.build(self.settings, data, save_settings=self.settings.save,
                                                     llm_check=lambda: self.ai.check())
        productivity_setup.google_suite(self.productivity, self.settings)  # its tools say "не подключён" until signed in
        try:
            self.productivity.reminders.import_legacy(self.timers, self.schedule)  # once: one list for every reminder
        except Exception:  # noqa: BLE001 - the old files stay as they were
            log.exception("importing the old reminders failed")
        self.registry = build_registry(self.aliases, self.screenshot_dir, self.settings.memory_enabled, timers=self.timers,
                                       knowledge=self.knowledge, schedule=self.schedule,
                                       remind_minutes=self.settings.calendar.remind_minutes,
                                       productivity=self.productivity, settings=self.settings)
        self.registry.log_sink = self.productivity.store.log_tool  # which tool ran, how long, ok or not; never the values
        from .tools import yandex_music
        # "включи <песню>" plays in the Yandex Music app when it is installed, otherwise on YouTube.
        self.engine = Engine(self.catalog, music="yandex" if yandex_music.installed() else "youtube")
        self.engine.projects = self.productivity.memory  # "открой проект AeroCash" resolves saved projects
        self.engine.connected = lambda name: not self.productivity.connectors.reason(name)
        self.ai = LocalAI(self.settings.ai, data / "chat.json")

        # ---------------------------------------------------------- body
        ui = self.settings.ui
        utility_motion.configure(ui.animation, saver=False)
        self.avatar = Avatar(ui.size, ui.animation, data, ui.avatar, size_for=ui.size_of)
        self._apply_worn()
        self.bubble = Bubble()
        self._place_avatar()
        self.avatar.setWindowFlag(Qt.WindowStaysOnTopHint, ui.always_on_top)
        self.avatar.personality = max(0, min(100, int(ui.personality))) / 100
        self.avatar.show()

        # --------------------------------------------------------- voice
        self.voice_problem = ""
        try:
            check_voice(self.settings.voice)
            self.speaker = Speaker(
                self.settings.voice,
                on_level=self.bridge.voice_level.emit,
                on_end=lambda _completed: self.bridge.speech_ended.emit(),
                on_problem=self.bridge.problem.emit,
                on_slow=self.bridge.slow_reply.emit,
            )
        except VoiceError as error:
            self.voice_problem = str(error)
            self.speaker = SilentSpeaker()
        from .health import Health

        self.health = Health()  # the crash catcher's record (IDEAS_PLAN item 20)
        self.speaker.on_crash = lambda text: self.bridge.part_failed.emit("voice", text)

        self.stt_problem = ""
        hearing_ready = threading.Event()  # the voice model loads after the recogniser: together they took five times as long
        self.speaker.start_gate = hearing_ready
        self._hearing_ready = hearing_ready
        self._heard_before = False  # the first "ready" greets; a later one (input back to voice) only says she hears again
        self.listener: Listener | None = None
        if io_mode.hears(self.settings):
            self.listener = self._make_listener()
        else:
            hearing_ready.set()  # typing only: the recogniser is never loaded (about 2.7 GB less)

        self.entities = EntityStore(data_dir() / "entities.json")
        self.engine.entities = self.entities
        self.custom = CustomStore(data / "commands.json")  # the user's own phrases: chains of ordinary commands
        self.engine.custom = self.custom
        self.assistant = Assistant(self.settings, self.engine, self.registry, self.speaker, self.listener,
                                   _UiAdapter(self.bridge), ai=self.ai,
                                   latinizer=Latinizer(self.settings.ai) if self.settings.ai.enabled else None, entities=self.entities,
                                   timers=self.timers, schedule=self.schedule)
        self.assistant.brief_path = data / "morning_brief.txt"  # the day of the last morning brief: once a day, restarts too
        # The chat (docs/V3_PLAN.md Part B): its history is written down only while memory is on, never sent anywhere.
        self.chat_log = ChatLog(data / "chat_log.json", keep=lambda: bool(self.settings.memory_enabled))
        from .media.history import PlayHistory
        from .tools import media as media_history_tools

        self.played = PlayHistory(data / "played.json", keep=lambda: bool(self.settings.memory_enabled))  # IDEAS_PLAN item 13
        media_history_tools.HISTORY = self.played
        self.chat_panel = None  # made the first time it opens
        self.type_box = None  # the typing box by her (ui/type_box.py), made the first time it opens
        self._typed_until = 0.0  # till then her answers show in the bubble even with the bubble off: she was typed to
        self._mouth_until, self._mouth_phase = 0.0, 0
        self._mouth_tick = QTimer(interval=70, timeout=self._mouth_step)
        # The Skydive layer (docs/V3_PLAN.md Part C): the status line under her, the ring she points with, and Esc twice.
        from .ui.pointer import Pointer
        from .ui.status_line import StatusLine

        self.status_line = StatusLine()
        self.status_line.avoid = lambda: self.type_box.geometry() if self.type_box is not None and self.type_box.isVisible() else None
        self.pointer = Pointer()
        self._hands_words = ""
        self._esc_presses: list[float] = []
        self._esc_down = False
        self._esc_watch = QTimer(interval=35, timeout=self._watch_esc)
        hands = getattr(self.registry, "hands", None)
        if hands is not None:
            hands.status = self.bridge.status.emit
            hands.show = lambda rect, label, seconds: self.bridge.point.emit(tuple(rect), label, float(seconds))
            hands.note = lambda text: self.bridge.chat.emit({"type": "her", "text": text, "kind": "status"})
        # Dictation anywhere (dronedesk/dictation.py, docs/V3_PLAN.md F1): its own keys; her microphone and recogniser.
        from .dictation import Dictation

        self._dictation_words = ""
        self.dictation = Dictation(
            lambda: self.listener if io_mode.hears(self.settings) else None,
            status=self._on_dictation_status, problem=lambda text: self._on_bubble(text, "error"),
            post=self.bridge.later.emit, started=self._dictation_started, ended=self._dictation_ended,
            words=lambda: list(self.settings.dictation.words or []), language=lambda: self.settings.dictation.language,
            sounds=lambda: bool(self.settings.dictation.sounds), longest=lambda: self.settings.dictation.max_seconds)
        self._dictation_tick = QTimer(interval=40, timeout=self.dictation.tick)

        # docs/V3_PLAN.md F4: watched folders and repeated commands (read-only looks every 10 s on a thread of their own)
        from .watches import Watches

        self.watches = Watches(data / "watches.json", resolve=self._folder_named, what=self._action_words)
        self.assistant.watches = self.watches
        self.watches.start()

        # docs/V3_PLAN.md F7: her questions answered on the phone; off until the user pairs a Telegram bot of their own
        from .phone import Phone
        from .productivity.credentials import default_vault

        self.phone = Phone(self.settings.phone, default_vault(), self.settings.save)
        self.assistant.phone = self.phone

        if self.listener is not None:
            self._wire_listener(self.listener)

        # ------------------------------------------------------- signals
        b = self.bridge
        b.state.connect(self._on_state)
        b.status.connect(self._on_hands_status)
        b.point.connect(self._on_point)
        b.later.connect(lambda fn: fn())
        b.open.connect(self._open_where)
        b.bubble.connect(self._on_bubble)
        b.mic_level.connect(lambda v: setattr(self.avatar, "mic_level", v))
        b.voice_level.connect(lambda v: setattr(self.avatar, "voice_level", v))
        b.speech_ended.connect(self.assistant.speech_finished)
        b.speech_ended.connect(lambda: self._own_voice() if self._foreign_voice.isActive() and not self.assistant._speech_busy() else None)
        b.heard_final.connect(self.assistant.on_final)
        b.heard_partial.connect(self.assistant.on_partial)
        b.stt_ready.connect(self._on_stt_ready)
        b.problem.connect(lambda text: self._on_bubble(text, "error"))
        b.part_failed.connect(self._part_failed)
        b.slow_reply.connect(self._on_slow_reply)
        b.voice_ready.connect(lambda: log.info("voice ready"))
        b.character.connect(self._apply_drone)
        b.quiet.connect(self._apply_quiet)
        b.event.connect(self.avatar.react)
        self.reminder_card = ReminderCard()
        self.reminder_card.acted.connect(self._on_reminder_card)
        b.reminder.connect(self._show_reminder_card)
        b.chat.connect(self._on_chat)
        self.assistant.on_reminder = lambda due: self.bridge.reminder.emit(due.reminder.id, due.words, due.reminder.related) \
            if self.settings.productivity.reminder_card else None
        self._panels: dict = {}
        self.window: SettingsDialog | None = None  # the main window (ui/dialogs.py), one at a time
        self._rigs: dict = {}  # the drawings its pages show, read once
        self._mic_test: tuple[bool, bool] | None = None  # (the hearing check, the microphone was open) before its test
        self._foreign_voice = QTimer(singleShot=True, interval=90_000, timeout=self._own_voice)  # another drone's voice is being shown
        self.avatar.annoyed.connect(self.assistant.annoyed)
        self.assistant.on_character = self._character_requested
        self.ai.context = lambda: build_context(time.time(), self.knowledge, self.timers, self.schedule, self.assistant.last_said)
        self.assistant.on_quiet = self.bridge.quiet.emit
        self.assistant.on_settings = self.settings.save
        # The agent (dronedesk/agent): its model is the user's own Ollama, its log the productivity database.
        from .agent.activity import ActivityLog
        from .agent.brain import SettingsBrain

        self.assistant.activity = ActivityLog(self.productivity.store, enabled=self.settings.agent.activity_log)
        self.assistant.brain = SettingsBrain(self.settings.ai, self.settings.agent)
        self.assistant.on_event = self.bridge.event.emit
        self.avatar.clicked.connect(self._call)
        self.avatar.moved.connect(self._on_moved)
        self.avatar.menu_requested.connect(lambda pos: self.popup.open_at(QRect(pos, QSize(1, 1))))

        self._ticks = 0
        self._next_glitch = __import__('time').time() + random.uniform(3, 6) * 3600
        self._missed_for = 0.0
        self.tick = QTimer(interval=250, timeout=self._on_tick)
        self.tick.start()
        self.power_policy = PowerSaver()
        self.power_timer = QTimer(interval=30_000, timeout=self._check_power)  # the charge is read twice a minute
        self.power_timer.timeout.connect(self._rest_voice)
        self.power_timer.start()
        QTimer.singleShot(4000, self._check_power)  # and once the assistant has started

        if 5 <= __import__('datetime').datetime.now().hour < 11:
            QTimer.singleShot(1500, lambda: self.avatar.react('charge'))  # the first appearance of the morning: a hop
        self.hotkey = self.chat_hotkey = self.dictation_hotkey = None
        self._start_hotkeys()
        self.bubble.on_click = lambda: self._open_box()  # a click on what she said: the typing box, to answer her
        self.bubble.beside = self._beside_her  # it steps aside from the player and the typing box, music on or off

        self.show_server = QLocalServer()  # a second start of the program brings this one forward
        QLocalServer.removeServer(_show_channel())
        self.show_server.listen(_show_channel())
        self.show_server.newConnection.connect(self._show_requested)

        self.player = None
        if self.settings.media.enabled:
            self._start_player()

        self._build_menu()
        self.tray = QSystemTrayIcon(self._icon())
        self.app.setWindowIcon(self._icon())  # the settings dialogs and the taskbar entry of any window we open
        self.avatar.setWindowIcon(self._icon())
        self.tray.setToolTip(PRODUCT)
        self.tray.activated.connect(self._on_tray)
        self.tray.show()

        self.avatar.set_state(State.SLEEPING)
        self._on_bubble("Просыпаюсь...", "status")
        for problem in (self.voice_problem, self.stt_problem):
            if problem:
                self._on_bubble(problem, "error")

        self._apply_drone(self.assistant.character.id, load_avatar=False)
        self._intro = None
        self._voice_loaded = False  # her greeting in the intro is said only once the voice is there
        self.bridge.voice_ready.connect(lambda: setattr(self, "_voice_loaded", True))
        if not self.settings.ui.intro_seen:  # the first start: the intro and the choice of a drone (the models load meanwhile)
            QTimer.singleShot(200, lambda: self._show_intro(skip_title=False))
        elif self.settings.ui.intro_on_start and self.settings.ui.animation not in ("reduced", "off"):
            self.avatar.hide()  # she arrives with the short intro, not before it
            QTimer.singleShot(0, lambda: self._show_intro(skip_title=False, short=True))
        QTimer.singleShot(0, self._interface_ready)
        # Idea 15: she, the tray and the bubble are on the screen first; the recogniser and the voice start loading a
        # beat later, so the first frames (and the intro) are not fighting tens of seconds of model loading for the CPU.
        QTimer.singleShot(MODELS_AFTER_MS, self._start_models)
        if self.listener is None and not io_mode.hears(self.settings):
            QTimer.singleShot(0, self._on_stt_ready)  # nothing to wait for: she waits for typed words at once

    def _interface_ready(self) -> None:
        log.info("interface ready in %.1f s (input %s, output %s)", time.perf_counter() - self._born,
                 io_mode.input_mode(self.settings), io_mode.output_mode(self.settings))

    def _start_models(self) -> None:
        threading.Thread(target=self._background_start, name="dronedesk-start", daemon=True).start()
        if self.listener is not None and not getattr(self.listener, "is_alive", lambda: False)():
            self.listener.start()

    # ------------------------------------------------------------ startup

    def _make_listener(self) -> Listener | None:
        """A new speech recogniser (it loads its models on its own thread). Callbacks from a listener that was shut down
        meanwhile (input switched to text) are ignored."""
        ready = self._hearing_ready
        listener = None

        def current() -> bool:
            return listener is not None and self.listener is listener

        try:
            listener = Listener(
                self.settings.stt,
                on_partial=lambda text: current() and self.bridge.heard_partial.emit(text),
                on_final=lambda *args: current() and self.bridge.heard_final.emit(*args),
                on_level=lambda level: current() and self.bridge.mic_level.emit(level),
                on_error=lambda text: (ready.set(), current() and self.bridge.problem.emit(text)),
                on_ready=lambda: (ready.set(), current() and self.bridge.stt_ready.emit()),
            )
        except SttError as error:
            self.stt_problem = str(error)
            ready.set()
            return None
        self.stt_problem = ""
        return listener

    def _background_start(self) -> None:
        if not io_mode.voice_wanted(self.settings):
            log.info("answers are text only: no voice is loaded")
        else:
            try:
                self.speaker.load()
                self.bridge.voice_ready.emit()
            except Exception as error:  # noqa: BLE001
                log.exception("voice failed to load")
                self.bridge.problem.emit(str(error) if isinstance(error, (VoiceError, RvcError, XttsError)) else "Не удалось загрузить голос.")
        if self.settings.calendar.ics:
            self._refresh_calendars()
        try:
            self.catalog.refresh_apps()
        except Exception:  # noqa: BLE001
            log.exception("program discovery failed")
        if self.settings.ai.enabled:
            status = self.ai.check()
            log.info("local AI: %s", status)
        try:
            self.productivity.connectors.refresh()  # the local model's state; Google is judged from the stored sign-in
        except Exception:  # noqa: BLE001
            log.exception("connector check failed")

    def _greeting(self) -> str:
        """Her greeting; on a few days of the year (New Year, 1 April) a special one."""
        import datetime

        from .eggs import date_line

        special = date_line(self.assistant.character.id, datetime.date.today()) if self.settings.ui.easter_eggs else ""
        return (special or self.assistant.hidden.startup()  # the time of day or, rarely, a line of its own (hidden.py)
                or self.assistant.reactions.pick("startup")
                or self.assistant.character.line("greeting", "Привет!"))  # a drone without a library (Nori)

    def _on_stt_ready(self) -> None:
        self.assistant.start()
        hotkey = hotkey_label(self.settings.wake.hotkey)
        again, self._heard_before = self._heard_before, True
        if again:
            self._on_bubble("Снова тебя слышу.", "status")
            return
        if not io_mode.hears(self.settings):
            self._on_bubble(f"{self._greeting()} Нажми {hotkey} или кликни по мне, чтобы написать.", "status")
            return
        if self.settings.stt.diagnostic:
            mic = getattr(self.listener, "active_device", "") or "по умолчанию"
            text = f"Проверка слуха включена. Микрофон: {mic}."
        elif self.settings.wake.enabled:
            text = f"{self._greeting()} Скажи «{self.assistant.character.call_name}» или нажми {hotkey}."
        else:
            text = f"Привет! Нажми {hotkey} или кликни по мне."
        self._on_bubble(text, "status")

    # ------------------------------------------------------------- events

    def _on_tick(self) -> None:
        self.assistant.tick()
        self._ticks += 1
        if self._ticks % 40 == 0:
            self._watch_parts()  # every 10 s: a hearing thread that ended without a word
        if self._ticks % 240 == 0:
            self._ambient()  # once a minute
        if self._ticks % 14400 == 0 and self.settings.calendar.ics:  # once an hour
            threading.Thread(target=self._refresh_calendars, name="dronedesk-calendars", daemon=True).start()
        if self._ticks % 4 == 0:  # once a second: the countdown on the chip
            nearest = self.timers.next()
            self.avatar.set_timer(clock_text(self.timers.remaining(nearest)) if nearest else "")

    def _show_requested(self) -> None:
        """The shortcut was double-clicked while she is running: here she is."""
        socket = self.show_server.nextPendingConnection()
        if socket is not None:
            socket.disconnectFromServer()
        self.avatar.show()
        self.avatar.raise_()
        self.avatar.react("charge")
        self._on_bubble("Я тут.", "status")

    def _refresh_calendars(self) -> None:
        """Read the calendars the user subscribed to (settings: calendar.ics). Never on the interface thread."""
        self.schedule.set_external(load_ics_sources(list(self.settings.calendar.ics), self.settings.calendar.remind_minutes))

    def _ambient(self) -> None:
        """Easter eggs that need no one to ask: a rare glitch of the picture (every 3-6 hours of work), and a few words when
        nobody has spoken to her for four hours. Only while she is idle, and only when the eggs are on."""
        import time as _time

        a = self.assistant
        if not self.settings.ui.easter_eggs or a.calibration is not None or a.state not in (State.WAITING, State.SLEEPING):
            return
        if a.hidden.quiet_now():
            return  # the minimal mode, or the night: nothing nobody asked for
        from .eggs import egg_line

        if a.state is State.WAITING:
            idle, locked = a._presence()
            beat = a.hidden.ambient(idle, locked)  # J's working day, the weekly count (hidden.py)
            if beat is not None and beat.text:
                self._on_bubble(beat.text, "status")
                if beat.react:
                    self.avatar.react(beat.react)
                if beat.voice and a._voiced():
                    a._speak(beat.text)
                return
        now = _time.time()
        if now >= self._next_glitch:
            self._next_glitch = now + random.uniform(3, 6) * 3600
            self.avatar.react("glitch")
            self._on_bubble(egg_line(a.character.id, "glitch"), "status")
            return
        last = max(a._born, a._last_submit[1])
        if now - last > 4 * 3600 and self._missed_for != last:
            self._missed_for = last
            self.avatar.react("charge")
            self._on_bubble(egg_line(a.character.id, "missed"), "status")

    def _on_state(self, state: State) -> None:
        self.avatar.set_state(state)
        self._show_status(state)
        self.bubble.hold(state is State.SPEAKING)
        reactions = getattr(getattr(self, "assistant", None), "reactions", None)
        mood = reactions.lasting.words(reactions.character_id) if reactions is not None else ""  # her lasting mood, softly: the tray's hint
        self.tray.setToolTip(f"{PRODUCT}: {state_label(state)}" + (f" · {mood}" if mood else ""))
        self._refresh_popup()
        if to_ui(state) is UiState.IDLE:
            # What the bubble said about listening or hearing is over; do not let it linger.
            self.bubble.dismiss_listening()

    def _on_bubble(self, text: str, kind: str) -> None:
        text = i18n.localize(text, kind)  # in English nothing Russian is shown (i18n.py)
        if kind in ("success", "error"):
            self.avatar.flash(kind == "success")
        # Typed words are answered in the bubble even when it is turned off: the typing box has no other place for it.
        if self.settings.ui.show_bubble or time.monotonic() < getattr(self, "_typed_until", 0.0):
            self.bubble.show_text(text, kind, self.avatar.frameGeometry())

    def _on_moved(self, pos: QPoint) -> None:
        """The user put her somewhere: near a corner she takes it and keeps it, anywhere else she stays where she was let go."""
        size = (self.avatar.width(), self.avatar.height())
        screen = self._screen_of(pos.x(), pos.y())
        area = self._ground(screen)
        self.settings.ui.corner = corner_at((pos.x(), pos.y()), size, area, reach=SNAP)
        x, y = corner(self.settings.ui.corner, size, area) if self.settings.ui.corner \
            else clamped((pos.x(), pos.y()), size, reach(self._edges(screen.geometry()), size))
        self.settings.ui.x, self.settings.ui.y = x, y
        self.settings.save()
        if (x, y) != (pos.x(), pos.y()):
            self._glide(x, y)
        self.bubble.reposition(self.avatar.frameGeometry())
        self.status_line.follow(self.avatar.frameGeometry())
        self._box_follow()
        if self.player is not None and self.player.isVisible():
            self.player.follow_avatar()

    def _start_player(self) -> None:
        """The compact media player left of the drone (dronedesk/ui/player.py); voice tools reach it through its hub."""
        from types import SimpleNamespace

        from .tools import media as media_tools
        from .ui import player as player_ui

        hub = player_ui.hub()  # created here, on the GUI thread
        self.player = player_ui.MediaPlayer(self.settings.media, self.avatar,
                                            speaking=lambda: bool(getattr(self.speaker, "busy", False)),
                                            save=self.settings.save)
        hub.player = self.player
        from .media.moods import MoodIndex

        self.player.moods = MoodIndex(data_dir() / "music_moods.json")  # "включи что-нибудь спокойное" (IDEAS_PLAN item 11)

        def on_library(albums) -> None:
            self.entities.set_library(player_ui.library.artists(albums, self.player.folders()))
            self.player.measure_moods()  # the songs not measured yet, in the background at Idle priority

        self.player.on_library = on_library
        if self.player.library_ready.is_set():
            self.player.on_library(self.player.albums)
        media_tools.PLAYER = SimpleNamespace(hub=hub, window=self.player)
        self.player.history = self.played
        self.player.set_character(self.assistant.character.id, animate=False)
        self.avatar.music_intensity = self._dance_strength()
        self.player.dance.connect(self.avatar.set_music)
        self.player.track_changed.connect(self.avatar.set_track)
        self.player.placed.connect(lambda: self.bubble.reposition(self.bubble.anchor))
        self.player.placed.connect(self._box_follow)
        self.player.song_started.connect(self._about_song)
        self.player.message.connect(lambda text: self._on_bubble(text, "error"))

    def _about_song(self, track, tries: int = 10) -> None:
        """A song of the show plays: the drone may have a word about it (hidden.py), as text, when she is free. After
        "play ..." she still answers and listens for a moment, so it waits for that, but not for long."""
        if self.player is None or self.player.track is not track or not self.player.local_playing():
            return
        if not self.assistant.at_rest() or self.assistant.calibration is not None:
            if tries > 0:
                QTimer.singleShot(2000, self.avatar, lambda: self._about_song(track, tries - 1))
            return
        beat = self.assistant.hidden.song(track.title)
        if beat is not None:
            self._on_bubble(beat.text, "status")
            self.avatar.react(beat.react)

    def _dance_strength(self) -> float:
        """How far she moves to the music (docs/IDEAS_PLAN.md item 12): the user's slider; with Windows' "Animation
        effects" off, or the app's reduced animation, 40 % of it; nothing with the app's animation off."""
        strength = self.settings.media.dance_intensity / 100
        if self.settings.ui.animation == "off":
            return 0.0
        try:
            from .tools import winapi

            calm = not winapi.animations_on()
        except Exception:  # noqa: BLE001 - not Windows, or the call failed: the slider alone
            calm = False
        return strength * 0.4 if calm or self.settings.ui.animation == "reduced" else strength

    def _apply_media_settings(self) -> None:
        """After the settings dialog: the player follows at once (folders are read again, nothing restarts)."""
        m = self.settings.media
        self.avatar.music_intensity = self._dance_strength()
        if self.player is None:
            if m.enabled:
                self._start_player()
            return
        if not m.enabled:
            self.player.set_mode("hidden", remember=False)
            self.player.player.pause()
            return
        self.player.set_on_top(m.always_on_top)
        if m.show_external:
            self.player.poll_timer.start()
        else:
            self.player.poll_timer.stop()
            self.player.sessions = []
        self.player.set_character(self.assistant.character.id, animate=False)
        self.player.rescan()
        self.player.follow_avatar()

    def _toggle_player(self) -> None:
        if self.player is None:
            self.settings.media.enabled = True
            self.settings.save()
            self._start_player()
            self.player.set_mode("mini")
        elif self.player.isVisible():
            self.player.set_mode("hidden")
        else:
            self.player.show_player()

    def _on_tray(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.avatar.setVisible(not self.avatar.isVisible())
        elif reason == QSystemTrayIcon.Context:
            icon = self.tray.geometry()
            self.popup.open_at(icon if icon.isValid() and not icon.isEmpty() else QRect(QCursor.pos(), QSize(1, 1)))

    def _tray_state(self) -> TrayState:
        """What the popup shows, read from what is really running."""
        return TrayState(self.assistant.character.display_name, self.assistant.state, hotkey_label(self.settings.wake.hotkey),
                         self.settings.voice.quiet, self.player is not None and self.player.isVisible(),
                         io_mode.summary(self.settings))

    def _refresh_popup(self) -> None:
        popup = getattr(self, "popup", None)
        if popup is not None and popup.isVisible():
            popup.refresh()

    def _place_avatar(self) -> None:
        """Where she stands: in the corner she keeps, or where the user left her, always on a screen that exists."""
        ui, size = self.settings.ui, (self.avatar.width(), self.avatar.height())
        here = next((s for s in QApplication.screens() if ui.x is not None and ui.y is not None
                     and s.geometry().contains(QPoint(ui.x + size[0] // 2, ui.y + size[1] // 2))), None)
        screen = here or QApplication.primaryScreen()
        area = self._ground(screen)
        if ui.corner == "auto":  # saved by an earlier version: which corner was it, if it was one?
            ui.corner = "bottom_right"
            if here is not None:
                at = clamped((ui.x, ui.y), size, area)
                ui.corner = old_corner_at((ui.x, ui.y), size, self._edges(screen.availableGeometry())) or corner_at(at, size, area, reach=100)
        if here is None and ui.corner not in CORNERS:
            ui.corner = "bottom_right"  # the screen she stood on is gone
        x, y = corner(ui.corner, size, area) if ui.corner in CORNERS else clamped((ui.x, ui.y), size, reach(self._edges(screen.geometry()), size))
        ui.x, ui.y = x, y
        self._glide(x, y)

    @staticmethod
    def _edges(rect) -> tuple[int, int, int, int]:
        return rect.left(), rect.top(), rect.right(), rect.bottom()

    def _ground(self, screen) -> tuple[int, int, int, int]:
        return standing(self._edges(screen.geometry()), self._edges(screen.availableGeometry()), self.avatar.below)

    def _screen_of(self, x: int, y: int):
        """The screen a window of hers with this top-left corner belongs to."""
        screens = QApplication.screens()
        return screens[area_for((x, y), (self.avatar.width(), self.avatar.height()), [self._edges(s.geometry()) for s in screens])]

    def _glide(self, x: int, y: int) -> None:
        """She moves there smoothly when she is in sight; what stands beside her comes along."""
        if getattr(self, "_avatar_way", None) is None:
            self._avatar_way = utility_motion.Track(self.avatar, QPointF(self.avatar.pos()), self._glided)
        way = self._avatar_way
        way.value = QPointF(self.avatar.pos())
        way.to(QPointF(x, y), 420, movement=True, curve=utility_motion.SETTLE)

    def _glided(self, at: QPointF) -> None:
        if self.avatar.held:  # the user took her on the way: she is theirs
            self._avatar_way.animation.stop()
            return
        self.avatar.move(at.toPoint())
        self.bubble.reposition(self.avatar.frameGeometry())
        self._box_follow()
        player = getattr(self, "player", None)  # at the very start there is none yet
        if player is not None and player.isVisible():
            player.follow_avatar()

    # --------------------------------------------------------------- menu

    def _build_menu(self) -> None:
        """The tray's popup (ui/tray_popup.py) with the everyday things, and the two lists it opens: the drones and the rest."""
        menu = QMenu()
        menu.setStyleSheet(ui_dialogs.menu_style())  # the same colours as the windows, in the active drone's accent
        # One place for the drone (it used to be three: "Выбрать дрона", "Персонаж", "Заставка")
        self.character_menu = QMenu()
        self.character_menu.setStyleSheet(ui_dialogs.menu_style())
        self.character_menu.aboutToShow.connect(self._fill_characters)
        look = menu.addMenu(T("Вид", "Look"))
        anim = look.addMenu(T("Анимация", "Animation"))
        group = QActionGroup(anim)
        self.animation_actions = {}
        for label, value in ((T("Яркая", "Vivid"), "enhanced"), (T("Обычная", "Normal"), "full"), (T("Сдержанная", "Subtle"), "reduced"), (T("Выключена", "Off"), "off")):
            action = anim.addAction(label, lambda v=value: self._set_animation(v))
            action.setCheckable(True)
            action.setChecked(self.settings.ui.animation == value)
            group.addAction(action)
            self.animation_actions[value] = action
        manner = look.addMenu(T("Характер", "Character"))
        manner_group = QActionGroup(manner)
        current = self.settings.ui.personality
        for label, value in ((T("Яркий", "Vivid"), 100), (T("Спокойный", "Calm"), 50), (T("Только по делу", "Facts only"), 0)):
            action = manner.addAction(label, lambda v=value: self._set_personality(v))
            action.setCheckable(True)
            action.setChecked(min((100, 50, 0), key=lambda v: abs(v - current)) == value)
            manner_group.addAction(action)
        self.on_top_action = look.addAction(T("Поверх всех окон", "Always on top"), self._toggle_on_top)
        self.on_top_action.setCheckable(True)
        self.on_top_action.setChecked(self.settings.ui.always_on_top)
        self.wear_menu = look.addMenu(T("Аксессуары", "Accessories"))
        self.wear_menu.aboutToShow.connect(self._fill_accessories)
        look.addSeparator()
        look.addAction(T("Своя картинка: открыть папку", "Own picture: open folder"), self._open_portrait_folder)
        look.addAction(T("Своя картинка: перечитать", "Own picture: reload"), self._reload_portrait)
        menu.addSeparator()
        menu.addAction(T("Мои названия…", "My names…"), lambda: AliasDialog(self.aliases).exec())
        menu.addAction(T("Мои команды…", "My commands…"), lambda: CommandsDialog(self.custom, self.engine.check_custom).exec())
        menu.addAction(T("Напоминания и задачи…", "Reminders and tasks…"), self._open_reminders)
        menu.addAction(T("История чата…", "Chat history…"), lambda: self._open_chat())  # the whole chat (V3 Part B)
        menu.addAction(T("Память…", "Memory…"), self._open_memory)
        menu.addAction(T("Подключения…", "Connections…"), self._open_connections)
        menu.addAction(T("Что она умеет…", "What she can do…"), self._show_help)
        extra = menu.addMenu(T("Дополнительно", "Advanced"))
        voice_menu = extra.addMenu(T("Голос", "Voice"))
        voice_group = QActionGroup(voice_menu)
        self.voice_actions = {}
        for key, label in (("xtts", T("XTTS-v2: живой голос дрона", "XTTS-v2: lively drone voice (Russian only)")), ("rvc", T("RVC: голос дрона, быстрее", "RVC: drone voice, faster")), ("piper", T("Обычный (Piper): мгновенно", "Plain (Piper): instant"))):
            action = voice_menu.addAction(label, lambda k=key: self._set_voice(k))
            action.setCheckable(True)
            action.setChecked(self.settings.voice.backend == key)
            voice_group.addAction(action)
            self.voice_actions[key] = action
        extra.addAction(T("Подобрать имя по голосу…", "Tune her name to my voice…"), self._calibrate_name)
        extra.addAction(T("Проверка готовности…", "Readiness check…"), self._selfcheck)
        extra.addAction(T("Настроить заново…", "Set up again…"), self._setup_again)
        self.power_action = extra.addAction(T("Экономить батарею", "Save battery"), self._toggle_power_saver)
        self.power_action.setCheckable(True)
        self.power_action.setChecked(self.settings.power.saver)
        self.diag_action = extra.addAction(T("Проверка слуха (ничего не выполнять)", "Hearing check (run nothing)"), self._toggle_diagnostic)
        self.diag_action.setCheckable(True)
        self.diag_action.setChecked(self.settings.stt.diagnostic)
        menu.addSeparator()
        menu.addAction(T(f"О программе {PRODUCT}…", f"About {PRODUCT}…"), self._about)
        menu.addAction(T("Выход", "Quit"), self.quit)
        self.menu = menu
        old = getattr(self, "popup", None)
        if old is not None:
            old.close()
            old.deleteLater()
        self.popup = TrayPopup(self._tray_state, {
            "listen": self._call, "type": self._type_command, "modes": self._fill_modes, "quiet": self._set_quiet, "player": self._toggle_player,
            "sleep": self._toggle_sleep, "settings": self._open_settings}, self.character_menu, menu)

    # --------------------------------------------------- characters, icon, about

    def _icon(self) -> QIcon:
        """The application icon, made from the character that is on screen (fallback: the plain mark)."""
        return app_icon(self.avatar.rig)

    def _fill_characters(self) -> None:
        """The drones (the active one ticked; switching also changes the name she answers to), the selection
        screen, and any other imported model (the big Uzi PNGTuber) as a picture for the active drone."""
        from .characters import ROSTER

        menu = self.character_menu
        menu.clear()
        group = QActionGroup(menu)
        for c in ROSTER:
            action = menu.addAction(c.display_name if c.selectable else T(f"{c.name} (аватар не готов)", f"{c.display_name} (avatar not ready)"),
                                    lambda i=c.id: self._switch_drone(i))
            action.setCheckable(True)
            action.setChecked(c.id == self.assistant.character.id)
            action.setEnabled(c.selectable)
            group.addAction(action)
        menu.addSeparator()
        menu.addAction(T("Экран выбора…", "Selection screen…"), lambda: self._show_intro(skip_title=True))
        menu.addAction(T("Заставка целиком", "Full intro"), lambda: self._show_intro(skip_title=False))
        roster = {c.avatar for c in ROSTER if c.avatar}
        others = sorted(p for p in (data_dir() / "avatar").glob("*") if (p / "avatar.json").is_file()
                        and p.suffix not in (".previous", ".importing") and p.name not in roster)
        if others:
            pictures = menu.addMenu(T("Другая модель", "Other model"))
            for folder in others:
                try:
                    title = json.loads((folder / "avatar.json").read_text(encoding="utf-8")).get("name") or folder.name
                except (OSError, ValueError):
                    continue
                action = pictures.addAction(title, lambda f=folder.name: self._set_character(f))
                action.setCheckable(True)
                action.setChecked(folder.name == self.settings.ui.avatar)

    ACCESSORY_NAMES = {"glasses": ("Очки", "Glasses")}

    def _fill_accessories(self) -> None:
        """What the active drone's model has to put on (V: her glasses), each with a tick. Nothing: one grey line."""
        menu = self.wear_menu
        menu.clear()
        have = sorted(self.avatar.rig.accessories) if self.avatar.rig is not None else []
        if not have:
            menu.addAction(T("У этого дрона их нет", "This drone has none")).setEnabled(False)
            return
        for name in have:
            ru, en = self.ACCESSORY_NAMES.get(name, (name.replace("_", " ").capitalize(),) * 2)
            action = menu.addAction(T(ru, en), lambda n=name: self._toggle_accessory(n))
            action.setCheckable(True)
            action.setChecked(name in self.avatar.worn)

    def _toggle_accessory(self, name: str) -> None:
        folder = self.settings.ui.avatar
        worn = [n for n in self.settings.ui.worn.get(folder, []) if n != name] if isinstance(self.settings.ui.worn, dict) else []
        if name not in self.avatar.worn:
            worn.append(name)
        self.settings.ui.worn = {**(self.settings.ui.worn if isinstance(self.settings.ui.worn, dict) else {}), folder: worn}
        self.settings.save()
        self._apply_worn()

    def _apply_worn(self) -> None:
        """After any change of the picture or of the choice: she wears what the user chose for THIS model."""
        worn = self.settings.ui.worn.get(self.settings.ui.avatar, []) if isinstance(self.settings.ui.worn, dict) else []
        self.avatar.set_worn(worn if isinstance(worn, list) else [])

    def _switch_drone(self, character_id: str) -> None:
        character = self._apply_drone(character_id)
        self._on_bubble(f"{character.line('greeting', 'Привет!')} Зови: «{character.call_name}».", "status")

    def _move_to_anchor(self, anchor: QPoint) -> None:
        """After her picture changed size: the same spot on the screen (the bottom centre, where the desk is), on
        its screen, and remembered. Each drone has a window of her own size, so the saved corner alone would move her."""
        w, h = self.avatar.width(), self.avatar.height()
        screen = next((s for s in QApplication.screens() if s.geometry().contains(anchor)), QApplication.primaryScreen())
        # the anchor is the desk; a model with a tail has room under it, which is part of the window but not of "where"
        x, y = anchored((anchor.x(), anchor.y() + self.avatar.below), (w, h), reach(self._edges(screen.geometry()), (w, h)))
        if self.settings.ui.corner in CORNERS:  # she keeps a corner: the new one stands in it just as well
            x, y = corner(self.settings.ui.corner, (w, h), self._ground(screen))
        self.avatar.move(x, y)
        self.settings.ui.x, self.settings.ui.y = x, y
        self.settings.save()

    def _set_character(self, folder: str, announce: bool = True) -> None:
        old = self.avatar.frameGeometry()
        anchor = QPoint(old.center().x(), old.bottom() - self.avatar.below)  # the desk's lower edge, not the window's
        name = self.avatar.load_avatar(data_dir() / "avatar" / folder)
        if not name:
            self._on_bubble("Не получилось загрузить этого персонажа.", "error")
            self.avatar.load_avatar(data_dir() / "avatar" / self.settings.ui.avatar)
            self._apply_worn()
            self._move_to_anchor(anchor)
            return
        self.settings.ui.avatar = folder
        self.settings.save()
        self._apply_worn()
        icon = self._icon()
        self.tray.setIcon(icon)
        self.app.setWindowIcon(icon)
        self.avatar.setWindowIcon(icon)
        self._move_to_anchor(anchor)
        self.bubble.reposition(self.avatar.frameGeometry())
        self._box_follow()
        if getattr(self, "player", None) is not None and self.player.isVisible():
            self.player.follow_avatar()
        if announce:
            self._on_bubble(f"Теперь это {name}.", "status")

    def _show_intro(self, skip_title: bool, short: bool = False) -> None:
        """The fullscreen intro and "SELECT YOUR DRONE" (short: the few seconds of every later start, no selection).
        Only one at a time; the avatar hides meanwhile and the intro's figure lands exactly where it is drawn."""
        if self._intro is not None:
            self._intro.raise_()
            self._intro.activateWindow()
            return
        from .characters import ART_CREDIT, ROSTER
        from .ui.intro import Intro

        rigs = {c.id: (Rig.load(data_dir() / "avatar" / c.avatar) if c.avatar else None) for c in ROSTER}
        try:
            intro = Intro(ROSTER, rigs, self.assistant.character.id, reduced=self.settings.ui.animation in ("reduced", "off"),
                          credit=ART_CREDIT, skip_title=skip_title, short=short)
        except Exception:  # noqa: BLE001 - the intro is a nicety: without it the desktop avatar stays as it was
            log.exception("intro could not start")
            self._end_intro()
            return
        self._intro = intro
        self._intro_line = ""
        self._aim_intro()
        intro.activating.connect(self._on_drone_activating)
        intro.chosen.connect(self._on_drone_chosen)
        intro.closed_without_choice.connect(self._end_intro)
        intro.destroyed.connect(lambda *_: setattr(self, "_intro", None))
        self.avatar.hide()
        self.bubble.hide()
        self._player_hidden_for_intro = self.player is not None and self.player.isVisible()
        if self._player_hidden_for_intro:
            self.player.hide()  # the player belongs next to her: it comes back when she is on the desktop
        intro.show()
        intro.raise_()
        intro.activateWindow()
        intro.setFocus()

    def _aim_intro(self) -> None:
        """Tell the intro where the desktop avatar draws her now (it changes with the drone: each has her own canvas)."""
        if self._intro is not None:
            place = self.avatar.canvas_on_screen()
            self._intro.set_target(*place) if place else self._intro.set_target(None)

    def _on_drone_activating(self, character_id: str) -> None:
        """The choice is made and she is stepping out: she is loaded behind the intro (the avatar stays hidden) and
        says her greeting in her own voice, if the voice is there. The bubble with the same words follows at the end."""
        character = self._apply_drone(character_id)
        self.avatar.hide()
        self._aim_intro()
        self._intro_line = self.assistant.hidden.switch_line().text or character.line("greeting", "Привет!")
        if self._voice_loaded:
            self.assistant.greet(self._intro_line)

    def _on_drone_chosen(self, character_id: str) -> None:
        line = getattr(self, "_intro_line", "")
        if self.assistant.character.id != character_id:  # the flight was cut short before she was loaded
            character = self._apply_drone(character_id)
            line = line or self.assistant.hidden.switch_line().text or character.line("greeting", "Привет!")
        self._end_intro()
        if line:
            self._on_bubble(line, "status")

    def _apply_drone(self, character_id: str, load_avatar: bool = True):
        """One place for a change of drone (intro, menu, voice): her avatar and motion, the name she answers to,
        her persona, the label on the bubble. Takes effect at once, no restart."""
        from .characters import BY_ID

        character = BY_ID[character_id]
        if self.settings.ui.character != character.id:
            self.settings.ui.character = character.id
            self.settings.save()
        if load_avatar and character.avatar and character.avatar != self.settings.ui.avatar:
            self._set_character(character.avatar, announce=False)
            self.avatar.react("swap")  # the new drone fades in
        if self.assistant.character.id != character.id:
            self.assistant.set_character(character)
        self.ai.persona = character.persona()
        self.bubble.name = character.display_name
        self._apply_accent(character.id)
        self.avatar.set_motion(character.motion)
        if getattr(self, "player", None) is not None:
            self.player.set_character(character.id)
        self._foreign_voice.stop()
        self._follow_voice(character)
        if self.window is not None and self.window.isVisible():
            self.window.follow_drone()
        return character

    def _apply_accent(self, character_id: str) -> None:
        """Her colour (media/theme.py: Uzi purple, the others gold) on everything that is hers on the screen: her name in
        the bubble, the menu's ticks, and every window opened from now on."""
        from .media.theme import accent_for

        color = accent_for(character_id, self.settings.media.nori_accent)
        ui_dialogs.set_accent(color)
        self.bubble.set_accent(color)
        self.avatar.set_accent(color)  # the notes over her while music plays
        panel = getattr(self, "chat_panel", None)
        if panel is not None:
            panel.set_drone(self.assistant.character.display_name, color, self._mood_words())
        box = getattr(self, "type_box", None)
        if box is not None:
            box.restyle(color)
            box.set_name(self.assistant.character.display_name)
        for overlay in (getattr(self, "status_line", None), getattr(self, "pointer", None)):
            if overlay is not None:
                overlay.set_accent(color)
        for menu in (getattr(self, "menu", None), getattr(self, "character_menu", None)):
            if menu is not None:
                menu.setStyleSheet(ui_dialogs.menu_style())
        self._refresh_popup()

    def _follow_voice(self, character) -> None:
        """Her own voice: this drone's RVC model (the plain Piper voice when she has none). Returns at once; speech
        waits for the model to load, so nothing is ever said in the previous drone's voice."""
        use = getattr(self.speaker, "use_voice", None)
        if use is None:
            return
        from .characters import voice_for

        folder, pitch = voice_for(character, self.settings.voice, MODELS_DIR)  # the model of the current language
        ref = MODELS_DIR / "voices" / character.id
        use(folder, pitch, str(ref) if (ref / "ref.wav").is_file() else None)

    def _character_requested(self, character_id: str) -> None:
        """Called on the assistant's thread when she is told "переключись на ...": the voice changes right here, before
        the answer is spoken (so the answer is already in the new voice); the rest follows on the GUI thread."""
        from .characters import BY_ID

        self._follow_voice(BY_ID[character_id])
        self.bridge.character.emit(character_id)

    def _end_intro(self) -> None:
        self._intro = None
        self.settings.ui.intro_seen = True
        self.settings.save()
        self.avatar.show()
        self.bubble.reposition(self.avatar.frameGeometry())
        self._box_follow()
        if getattr(self, "_player_hidden_for_intro", False) and self.player is not None:
            self._player_hidden_for_intro = False
            self.player.show()
            self.player.follow_avatar()

    def _about(self) -> None:
        if i18n.en():
            QMessageBox.about(
                None, f"About {PRODUCT}",
                f"<h3>{PRODUCT} {__version__}</h3><p>A local voice assistant for Windows.</p>"
                f"<p>Answers to “{self.assistant.character.call_name}”. Speech is recognised and spoken on this computer; "
                f"no sound is written to disk or sent anywhere.</p>"
                f"<p>Data folder: {data_dir()}</p>"
                f"<p>Character art: <b>MegBanned</b> (instagram.com/megbanned), used with the artist's permission.<br>"
                f"Murder Drones © Glitch Productions; DroneDesk is a fan project.</p>"
                f"<p style='color:gray'>Voices: fan-made RVC models, authors not stated (see THIRD_PARTY_NOTICES.md).</p>")
            return
        QMessageBox.about(
            None, f"О программе {PRODUCT}",
            f"<h3>{PRODUCT} {__version__}</h3><p>{TAGLINE}.</p>"
            f"<p>Откликается на имя «{WAKE_NAME}». Речь распознаётся и произносится на этом компьютере, "
            f"звук не записывается на диск и никуда не отправляется.</p>"
            f"<p>Папка данных: {data_dir()}</p>"
            f"<p>Арт персонажей: <b>MegBanned</b> (instagram.com/megbanned), с разрешения автора.<br>"
            f"Murder Drones © Glitch Productions; DroneDesk — фанатский проект.</p>"
            f"<p style='color:gray'>Голос: фан-модель RVC, автор не указан (см. THIRD_PARTY_NOTICES.md).</p>")

    def _call(self) -> None:
        """A click on her or the hotkey: listen for a command, or, when she is only typed to, the box to type it in."""
        if io_mode.hears(self.settings) and self.listener is not None:
            self.assistant.activate()
        else:
            self._type_command()

    # -------------------------------------------------- how you talk, how she answers

    def _set_io(self, kind: str, value: str) -> None:
        """The tray's quick switch: io.input or io.output."""
        if value not in io_mode.MODES:
            return
        setattr(self.settings.io, kind, value)
        self.settings.save()
        self._apply_io()
        self._refresh_popup()

    def _apply_io(self) -> None:
        """Memory follows the mode: what the mode does not use leaves memory, what it needs comes back in the background
        (at the lowest priority, so hearing keeps up). Never blocks the interface."""
        hears = io_mode.hears(self.settings)
        if hears and self.listener is None and not self.stt_problem_permanent():
            self._on_bubble("Слух возвращается…", "status")
            self.listener = self._make_listener()
            self.assistant.listener = self.listener
            if self.listener is not None:
                self._wire_listener(self.listener)
                self.listener.start()
            elif self.stt_problem:
                self._on_bubble(self.stt_problem, "error")
        elif not hears and self.listener is not None:
            self.dictation.cancel()  # its microphone and recogniser are going away
            listener, self.listener = self.listener, None
            self.assistant.listener = None
            listener.shutdown()  # its models go when its thread ends (stt.Listener._release)
            self.mic_level_reset()
            self.assistant.start()  # waiting for typed words, no microphone
            log.info("input is text only: the recogniser was shut down")
        voice = io_mode.voice_wanted(self.settings)
        speaker = self.speaker
        if not hasattr(speaker, "unload"):
            return  # the silent stand-in: nothing to load or unload
        if voice and speaker.off:
            self._on_bubble("Мой голос возвращается…", "status")

            def back() -> None:
                lowest_priority()
                try:
                    speaker.load()
                    self.bridge.voice_ready.emit()
                except Exception as error:  # noqa: BLE001
                    log.exception("voice failed to come back")
                    self.bridge.problem.emit(str(error) if isinstance(error, (VoiceError, RvcError, XttsError)) else "Не удалось загрузить голос.")

            threading.Thread(target=back, name="dronedesk-voice-back", daemon=True).start()
        elif not voice and not speaker.off:
            threading.Thread(target=speaker.unload, name="dronedesk-voice-off", daemon=True).start()  # closing workers takes seconds

    def stt_problem_permanent(self) -> bool:
        """A recogniser that cannot be made at all (its model is missing) is not tried again on every switch."""
        return bool(self.stt_problem) and "модел" in self.stt_problem.lower()

    def mic_level_reset(self) -> None:
        self.bridge.mic_level.emit(0.0)

    def _wire_listener(self, listener: Listener) -> None:
        """What the assistant tells a new recogniser (the same as at the start)."""
        listener.on_crash = lambda text: self.bridge.part_failed.emit("hearing", text)
        listener.deaf_source = self.assistant.is_deaf  # the microphone hears nothing while she talks
        listener.listening_source = lambda: self.assistant.state is State.LISTENING
        listener.wants_whole = self.assistant.wants_whole_phrase
        listener.calls_her = self.assistant.called_by_name

    def _fill_modes(self) -> QMenu:
        """The tray's quick switch: two groups of choices, ticked as they are now."""
        menu = QMenu()
        for kind, title in (("input", T("Как я говорю", "How I talk")), ("output", T("Как она отвечает", "How she answers"))):
            menu.addSection(title)
            group = QActionGroup(menu)
            for value in io_mode.MODES:
                action = menu.addAction(io_mode.label(kind, value))
                action.setCheckable(True)
                action.setChecked(getattr(self.settings.io, kind) == value)
                group.addAction(action)
                action.triggered.connect(lambda _on=False, k=kind, v=value: self._set_io(k, v))
        self._modes_menu = menu
        return menu

    def _type_command(self, words: str = "") -> None:
        """"Type a command" (the tray, a click when she is only typed to): the typing box by her, `words` ready in it."""
        self._open_box(words)

    # ------------------------------------------------------------ the typing box (the user's wish of 25.12.2026)

    TYPED_ANSWER_S = 120  # her answers to typed words show in the bubble this long, even with the bubble turned off

    def _box(self):
        if self.type_box is None:
            from .ui.type_box import TypeBox

            box = TypeBox(self._accent_now())
            box.send.connect(self._typed)
            box.setWindowIcon(self._icon())
            self.type_box = box
        return self.type_box

    def _beside_her(self) -> list:
        """What her bubble must not cover: the player and the typing box."""
        player, box = getattr(self, "player", None), getattr(self, "type_box", None)
        return [window.geometry() for window in (player, box) if window is not None and window.isVisible()]

    def _box_follow(self) -> None:
        """She moved, changed size or the player came or went: the typing box goes with her, the bubble steps aside."""
        box = getattr(self, "type_box", None)
        if box is not None and box.isVisible():
            player = getattr(self, "player", None)
            player = player if player is not None and player.isVisible() else None
            box.follow(self.avatar.frameGeometry(), self.avatar.below, [player.geometry()] if player is not None else [])
            self.bubble.reposition(self.bubble.anchor)
            self.status_line.follow(self.avatar.frameGeometry())

    def _open_box(self, words: str = "") -> None:
        """A small field by her: what is typed goes to her like a spoken command, her answer comes in her bubble."""
        box = self._box()
        if not box.isVisible():
            box.setWindowFlag(Qt.WindowStaysOnTopHint, bool(self.settings.ui.always_on_top))  # this hides a window
        box.restyle(self._accent_now())
        box.set_name(self.assistant.character.display_name)
        player = self.player if self.player is not None and self.player.isVisible() else None
        box.open_by(self.avatar.frameGeometry(), self.avatar.below, [player.geometry()] if player is not None else [], words)
        self.bubble.reposition(self.bubble.anchor)  # her bubble steps aside from it
        self.status_line.follow(self.avatar.frameGeometry())

    def _toggle_box(self) -> None:
        """The chat's keys (Ctrl+Alt+C): the typing box up, or away again."""
        if self.type_box is not None and self.type_box.isVisible():
            self.type_box.close_box()
        else:
            self._open_box()

    def _typed(self, text: str) -> None:
        self._typed_until = time.monotonic() + self.TYPED_ANSWER_S
        self._run_phrase(text)

    # ------------------------------------------------------------ the chat (docs/V3_PLAN.md Part B)

    NOTICE_AFTER_MS = 6000  # a notice of her own about the settings, after her waking up and the intro

    def _start_hotkeys(self) -> None:
        """Her keys (wake.hotkey: listen for a command) and the chat's, (re)started together: at startup and as soon as
        Settings change either (before 25.12.2026 hers waited for a restart)."""
        for keys in (self.chat_hotkey, self.hotkey, getattr(self, "dictation_hotkey", None)):
            if keys is not None:
                keys.stop()
        self.hotkey = self.chat_hotkey = self.dictation_hotkey = None
        self._her_keys = norm(self.settings.wake.hotkey)
        self.hotkey = Hotkey(self.settings.wake.hotkey)
        self.hotkey.pressed.connect(self._call)
        self.hotkey.failed.connect(lambda text: self._on_bubble(text, "error"))
        self.hotkey.start()
        self._start_chat_hotkey()
        self._start_dictation_hotkey()

    def _wanted_keys(self) -> tuple[str, str, str]:
        s = self.settings
        return norm(s.wake.hotkey), norm(s.chat.hotkey), norm(s.dictation.hotkey) if s.dictation.enabled else ""

    # ------------------------------------------------------------ dictation (docs/V3_PLAN.md F1)

    def _start_dictation_hotkey(self) -> None:
        """Dictation's own keys (dictation.hotkey, Ctrl+Alt+D): never hers or the typing box's."""
        from .ui.hotkey import parse

        spec = self._wanted_keys()[2]
        self._dictation_keys = spec
        if not spec or spec in (self._her_keys, getattr(self, "_chat_keys", "")):
            if spec:
                log.warning("the dictation hotkey is the same as another of hers: not registered")
            return
        parsed = parse(spec)
        self._dictation_vk = parsed[1] if parsed else 0  # held = a held dictation; let go = it is written
        self.dictation_hotkey = Hotkey(spec)
        self.dictation_hotkey.pressed.connect(self._dictation_pressed)
        self.dictation_hotkey.failed.connect(lambda text: self._on_bubble(text, "error"))
        self.dictation_hotkey.start()

    def _dictation_pressed(self) -> None:
        self.dictation.pressed(getattr(self, "_dictation_vk", 0))

    def _dictation_started(self) -> None:
        self.speaker.stop()  # while she talks the microphone is deaf: her voice would cut holes in the user's words
        self.avatar.set_state(State.LISTENING)
        self._dictation_tick.start()

    def _dictation_ended(self) -> None:
        self._dictation_tick.stop()
        self.avatar.set_state(self.assistant.state)

    def _on_dictation_status(self, text: str) -> None:
        """The line under her while dictating; a last word ("Written.", "Cancelled.") stays a moment and goes."""
        self._dictation_words = text
        self._show_status()
        if text and not self.dictation.active and self.dictation.state != "reading":
            QTimer.singleShot(1800, lambda shown=text: self._on_dictation_status("") if self._dictation_words == shown else None)

    def _free_chat_keys(self, spec: str) -> str:
        """The chat's default keys held by another program (Ctrl+Alt+Space by the Claude app on the user's laptop, which
        opened instead of the chat): the first spare that is free, kept in Settings and said once. Keys the user chose
        stay as they are (she says they are taken)."""
        if spec not in CHAT_DEFAULTS or not held_elsewhere(spec):
            return spec
        spare = next((k for k in CHAT_SPARES if k not in (spec, self._her_keys) and not held_elsewhere(k)), "")
        if not spare:
            return spec
        log.info("chat hotkey %s is held by another program: moved to %s", spec, spare)
        self.settings.chat.hotkey = spare
        self.settings.save()
        words = T(f"{hotkey_label(spec)} занято другой программой, поэтому написать мне теперь можно на {hotkey_label(spare)}. "
                  "Поменять можно в Настройках → «Голос и микрофон».",
                  f"{hotkey_label(spec)} is used by another program, so you type to me with {hotkey_label(spare)} now. "
                  "You can change it in Settings → Voice Setup.")
        # Later: at startup "Просыпаюсь…" and the intro come right after this and would cover it at once.
        QTimer.singleShot(self.NOTICE_AFTER_MS, lambda: self._on_bubble(words, "reply"))
        return spare

    def _start_chat_hotkey(self) -> None:
        """The typing box's own hotkey (chat.hotkey, Ctrl+Alt+C): never the one that calls her, which would answer first."""
        if self.chat_hotkey is not None:
            self.chat_hotkey.stop()
            self.chat_hotkey = None
        spec = norm(self.settings.chat.hotkey)
        if not spec or spec == norm(self.settings.wake.hotkey):
            self._chat_keys = spec
            if spec:
                log.warning("the chat hotkey is the same as hers: not registered")
            return
        spec = self._free_chat_keys(spec)
        self._chat_keys = spec
        self.chat_hotkey = Hotkey(spec)
        self.chat_hotkey.pressed.connect(self._toggle_box)
        self.chat_hotkey.failed.connect(lambda text: self._on_bubble(text, "error"))
        self.chat_hotkey.start()

    def _chat_window(self):
        if self.chat_panel is None:
            from . import capabilities
            from .ui.chat import ChatPanel

            panel = ChatPanel(self.chat_log,
                              suggest=lambda typed: capabilities.suggest(typed, custom=self._custom_phrases()),
                              can_say=self._can_say, name_of=self._drone_name, accent=self._accent_now())
            panel.send.connect(self._run_phrase)
            panel.chip.connect(self._on_chip)
            panel.say_again.connect(self._say_again)
            panel.pin.connect(lambda message_id, on: self.chat_log.set_pinned(message_id, on))
            panel.cleared.connect(self.chat_log.clear)
            panel.talking.connect(self._mouth)
            panel.attach.connect(self._attach_file)
            panel.setWindowIcon(self._icon())
            self.chat_log.on_change = panel.on_change
            self.chat_panel = panel
        return self.chat_panel

    def _open_chat(self, words: str = "") -> None:
        panel = self._chat_window()
        panel.set_drone(self.assistant.character.display_name, self._accent_now(), self._mood_words())
        if not panel.isVisible():
            panel.setWindowFlag(Qt.WindowStaysOnTopHint, bool(self.settings.ui.always_on_top))
        player = self.player if self.player is not None and self.player.isVisible() else None
        panel.open_beside(self.avatar.frameGeometry(), player.frameGeometry() if player is not None else None)
        if words:
            panel.input.setText(words)
            panel.input.setCursorPosition(len(words))

    # ------------------------------------------------------------ the Skydive layer (docs/V3_PLAN.md Part C)

    def _status_words(self, state: State) -> str:
        """C1: what the line under her says. Dictation first, her hands' own words next (paused, a countdown), then the
        state."""
        if getattr(self, "_dictation_words", ""):
            return self._dictation_words
        if self._hands_words:
            return self._hands_words
        a = self.assistant
        if a._pending_confirm is not None or a._pending_ask is not None:
            return T("Жду тебя…", "Waiting for you…")
        if state is State.LISTENING:
            return T("Слушаю…", "Listening…")
        if state is State.THINKING:
            return T("Думаю…", "Thinking…")
        if state is State.EXECUTING:
            return a.step_text or T("Делаю…", "Working…")
        return ""

    def _show_status(self, state: State | None = None) -> None:
        state = state or self.assistant.state
        words = self._status_words(state)
        busy = state in (State.THINKING, State.EXECUTING) or self.assistant.agent_running or bool(self._hands_words)
        if busy and not self._esc_watch.isActive():
            self._esc_presses.clear()
            self._esc_down = True  # an Esc already held (the chat's own) is not a press
            self._esc_watch.start()
        if not words or not self.avatar.isVisible():
            self.status_line.clear()
            return
        self.status_line.set_accent(self._accent_now())
        self.status_line.show_text(words, self.avatar.frameGeometry())

    def _on_hands_status(self, text: str) -> None:
        self._hands_words = text
        self._show_status()

    def _on_point(self, rect, label: str, seconds: float) -> None:
        """C2: the ring around what she is about to press, in her colour."""
        from .ui.pointer import to_logical

        self.pointer.set_accent(self._accent_now())
        self.pointer.point_at(to_logical(tuple(rect)), label, seconds)

    def _watch_esc(self) -> None:
        """C4: Esc twice within a second stops whatever she is doing, in any app; one Esc cancels a countdown. Only
        watched while she works (GetAsyncKeyState: read, never taken from the app the key was meant for)."""
        import ctypes

        a = self.assistant
        hands = getattr(self.registry, "hands", None)
        busy = a.state in (State.THINKING, State.EXECUTING) or a.agent_running or bool(self._hands_words) \
            or (hands is not None and (hands.counting or hands.waiting_continue))
        if not busy:
            self._esc_watch.stop()
            return
        down = bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)
        pressed, self._esc_down = down and not self._esc_down, down
        if not pressed:
            return
        now = time.monotonic()
        self._esc_presses = [t for t in self._esc_presses if now - t < 1.0] + [now]
        if hands is not None and hands.counting and hands.abort_countdown():
            self._esc_presses.clear()
            return
        if len(self._esc_presses) >= 2:
            self._esc_presses.clear()
            a.halt()

    def _accent_now(self) -> str:
        from .media.theme import accent_for

        return accent_for(self.assistant.character.id, self.settings.media.nori_accent)

    def _mood_words(self) -> str:
        reactions = getattr(self.assistant, "reactions", None)
        try:
            return reactions.lasting.words(reactions.character_id) if reactions is not None else ""
        except Exception:  # noqa: BLE001 - a mood is a nicety
            return ""

    def _drone_name(self, drone_id: str) -> str:
        from .characters import ROSTER

        found = next((c for c in ROSTER if c.id == drone_id), None)
        return (found or self.assistant.character).display_name

    def _custom_phrases(self) -> list[str]:
        try:
            return [command.phrase for command in self.custom.all()][:50]
        except Exception:  # noqa: BLE001 - suggestions only
            return []

    def _can_say(self) -> bool:
        return io_mode.voice_wanted(self.settings) and not getattr(self.speaker, "off", False) \
            and not isinstance(self.speaker, SilentSpeaker)

    def _say_again(self, text: str) -> None:
        if not self.assistant.say_again(text):
            self._on_bubble(T("Голоса сейчас нет: ответы только текстом.", "No voice right now: answers are text only."), "status")

    def _on_chip(self, chip: dict) -> None:
        """A reply chip: words go the way typed words go; an action goes through the assistant (permissions apply)."""
        label = str(chip.get("label", ""))
        if chip.get("say"):
            self._run_phrase(str(chip["say"]))
        elif isinstance(chip.get("call"), dict) and chip["call"].get("tool"):
            from .commands.outcomes import Call

            call = chip["call"]
            self.assistant.run_call(Call(str(call["tool"]), dict(call.get("params") or {}), "chip"), shown=label)

    def _on_chat(self, event: dict) -> None:
        """The assistant's messages for the chat (on the GUI thread): into the history, and her mouth moves with her
        words when they are not said aloud."""
        kind = event.get("type")
        log_ = self.chat_log
        drone = self.assistant.character.id
        if kind == "me":
            log_.me(str(event.get("text", "")), str(event.get("via", "")))
        elif kind == "me_fix":
            log_.fix_me(str(event.get("text", "")))
        elif kind == "her":
            text = i18n.localize(str(event.get("text", "")), str(event.get("kind", "")))
            if log_.her(text, str(event.get("kind", "reply")), drone, list(event.get("chips") or []), self._mood_words()) is not None:
                if self.chat_panel is None or not self.chat_panel.isVisible():
                    self._mouth(len(text))
        elif kind == "stream":
            phase = event.get("phase")
            if phase == "start":
                log_.stream_start(drone, self._mood_words())
            elif phase == "piece":
                log_.stream_piece(str(event.get("text", "")))
                if self.chat_panel is None or not self.chat_panel.isVisible():
                    self._mouth(len(str(event.get("text", ""))))
            elif phase == "end":
                log_.stream_end(i18n.localize(str(event.get("text", "")), "reply"))
            elif phase == "abort":
                log_.stream_abort()
        elif kind == "forget":
            log_.clear()

    def _mouth(self, chars: int) -> None:
        """Her talking animation driven by her words appearing, when no voice says them (text output, quiet, night text):
        docs/V3_PLAN.md Part B. With a voice, the sound itself moves her mouth."""
        if chars <= 0 or self.assistant._voiced():
            return
        now = time.monotonic()
        self._mouth_until = max(self._mouth_until, now + min(1.6, 0.18 + chars * 0.03))
        if self.avatar.state is not State.SPEAKING:
            self.avatar.set_state(State.SPEAKING)
        if not self._mouth_tick.isActive():
            self._mouth_tick.start()

    def _mouth_step(self) -> None:
        if time.monotonic() >= self._mouth_until or self.assistant.state is State.SPEAKING:
            self._mouth_tick.stop()
            self.avatar.voice_level = 0.0
            if self.assistant.state is not State.SPEAKING:
                self.avatar.set_state(self.assistant.state)
            return
        if self.avatar.state is not State.SPEAKING:  # her state changed meanwhile: the words are still appearing
            self.avatar.set_state(State.SPEAKING)
        self._mouth_phase += 1
        self.avatar.voice_level = 0.2 + 0.6 * abs(math.sin(self._mouth_phase * 1.3))

    def _attach_file(self, path: str) -> None:
        """Part D: a file for her to sum up with the local model (dronedesk/attach.py)."""
        from . import attach

        attach.run(self, path)

    def _toggle_sleep(self) -> None:
        if self.assistant.state is State.SLEEPING:
            self.assistant.wake_up()
            self._on_bubble("Я здесь.", "status")
        else:
            self.assistant.sleep()
            self._on_bubble("Сплю. Микрофон выключен.", "status")

    def _set_personality(self, percent: int) -> None:
        """How much of her character shows: her remarks, her idle lines, her idle numbers (0 = only the facts)."""
        self.assistant.set_personality(percent)
        self.avatar.personality = self.settings.ui.personality / 100
        self.settings.save()

    def _set_animation(self, mode: str) -> None:
        self.settings.ui.animation = mode
        self.settings.save()
        utility_motion.configure(mode)
        self.avatar.set_animation(mode)
        self.avatar.music_intensity = self._dance_strength()

    def _set_voice(self, name: str) -> None:
        """The voice engine: XTTS-v2, RVC or plain Piper. Loading a model takes half a minute, so in a thread."""
        if not hasattr(self.speaker, "use_backend"):
            self._mark_voice(self.settings.voice.backend)
            self._on_bubble(self.voice_problem or "Голос не загружен.", "error")
            return
        who = self.assistant.character.name
        self._on_bubble(f"Загружаю голос: {who}..." if name != "piper" else "Возвращаю обычный голос.", "status")

        def work() -> None:
            self.speaker.use_backend(name)
            ok = self.speaker.ready and self.settings.voice.backend == name
            if ok:
                self.settings.save()
            self.bridge.bubble.emit(f"Голос: {who}." if ok and name != "piper" else "Голос: обычный." if ok else
                                    "Голос не переключился (причина выше).", "status" if ok else "error")

        threading.Thread(target=work, name="dronedesk-voice-switch", daemon=True).start()

    def _apply_tier(self) -> None:
        """The performance tier was changed in Settings: its voices now, without a restart (a model load can take half a
        minute, so in a thread). Chatterbox or XTTS that the new tier does not use leave memory."""
        self.tier = tiers.resolve(self.settings)
        tiers.apply(self.settings, self.tier)
        self.settings.save()
        self._mark_voice(self.settings.voice.backend)
        label = tiers.label(self.tier)
        if not hasattr(self.speaker, "use_backend"):
            return

        def work() -> None:
            try:
                self.speaker.use_backend(self.settings.voice.backend)
                self.speaker.follow_chatterbox()
            except Exception:  # noqa: BLE001 - the voice keeps what it had
                log.exception("performance tier switch failed")
            self.bridge.bubble.emit(T(f"Производительность: {label[0]}.", f"Performance: {label[1]}."), "status")

        threading.Thread(target=work, name="dronedesk-tier-switch", daemon=True).start()

    def _on_slow_reply(self) -> None:
        """Several live replies in a row were slow to start: a lighter tier is suggested once. It never switches itself."""
        lower = tiers.lower(self.tier)
        if self._slow_said or lower is None:
            return
        self._slow_said = True
        name = tiers.label(lower)
        self._on_bubble(T(f"Голос отвечает медленно на этом компьютере. Можно выбрать «{name[0]}» в Настройках, Производительность.",
                          f"My voice is slow to start on this PC. You can pick \"{name[1]}\" in Settings, Performance."), "status")

    def _mark_voice(self, name: str) -> None:
        for key, action in self.voice_actions.items():
            action.setChecked(key == name)

    def _calibrate_name(self) -> None:
        """The active drone's name as it is written on THIS voice (dronedesk/calibration.py)."""
        from .ui.calibration_dialog import NameCalibrationDialog

        if self.assistant.calibration is not None:
            return  # one at a time
        NameCalibrationDialog(self.assistant, self.settings).exec()

    def _set_quiet(self, on: bool) -> None:
        """The tray switch: the same as saying "тихий режим" / "говори вслух"."""
        self.settings.voice.quiet = on
        self.settings.save()
        if on:
            self.speaker.stop()
        self._on_bubble("Тихий режим: отвечаю только текстом. Таймеры и будильник скажу вслух." if on else "Снова говорю вслух.", "status")

    def _apply_quiet(self, on: bool) -> None:
        """Quiet mode was switched by voice (on the GUI thread): save it; the popup, if it is open, shows it at once."""
        self.settings.voice.quiet = on
        self.settings.save()
        self._refresh_popup()

    def _show_help(self) -> None:
        self._open_settings("commands")

    def _setup_again(self) -> None:
        """The welcome setup again (dronedesk/ui/welcome.py), answers filled in: add or change models. What it installs is
        loaded by a restart (the launcher starts DroneDesk again on exit code RESTART)."""
        from .ui import welcome

        if welcome.run(self.app, self.settings, again=True):
            self.quit(restart=True)

    def _selfcheck(self) -> None:
        """What is installed and what is not (dronedesk/selfcheck.py); the local AI's state is asked fresh each time."""
        from .selfcheck import run_checks
        from .ui.selfcheck_dialog import SelfCheckDialog

        SelfCheckDialog(lambda: run_checks(self.settings, character=self.assistant.character, ai_status=self.ai.check,
                                           health=self.health), fix=self.fix).exec()

    def _toggle_power_saver(self) -> None:
        self.settings.power.saver = self.power_action.isChecked()
        self.settings.save()
        self._check_power()

    # ------------------------------------------------------------- the crash catcher (IDEAS_PLAN item 20)

    def _part_failed(self, part: str, error: str) -> None:
        """Her voice or her hearing stopped: said once, started again quietly; past health.LIMIT failures in ten minutes
        she stops trying and points to the readiness check."""
        decision = self.health.failed(part, error)
        log.warning("%s failed (%s): %s", part, error, "restarting" if decision.restart else "not restarting")
        if decision.say:
            self._on_bubble(decision.say, "error")
        if decision.restart:
            self._restart_part(part)
        elif part == "voice" and hasattr(self.speaker, "hold"):
            self.speaker.hold(True)  # answers in the bubble only, nothing waits for a voice that keeps failing

    def _restart_part(self, part: str) -> str:
        """Start a part again (the crash catcher, or the readiness check's Fix button). The words of the result."""
        if part == "hearing":
            old, self.listener = self.listener, None
            self.assistant.listener = None
            if old is not None:
                old.shutdown()
            if io_mode.hears(self.settings) and not self.stt_problem_permanent():
                self.listener = self._make_listener()
                self.assistant.listener = self.listener
                if self.listener is not None:
                    self._wire_listener(self.listener)
                    self.listener.start()
                    return T("Слух перезапущен.", "Hearing restarted.")
            return T("Слух сейчас не нужен: вы пишете текстом.", "Hearing is not needed now: you type.")
        speaker = self.speaker
        if hasattr(speaker, "hold"):
            speaker.hold(False)
        if not hasattr(speaker, "unload") or not io_mode.voice_wanted(self.settings):
            return T("Голос сейчас не нужен: ответы текстом.", "The voice is not needed now: answers are text.")

        def again() -> None:
            try:
                speaker.unload()
                speaker.load()
                self.bridge.voice_ready.emit()
            except Exception as error:  # noqa: BLE001 - reported like any other failure of the voice
                log.exception("the voice did not come back")
                self.bridge.part_failed.emit("voice", f"{type(error).__name__}: {error}")

        threading.Thread(target=again, name="dronedesk-voice-restart", daemon=True).start()
        return T("Голос перезапускается: пара секунд.", "The voice is restarting: a couple of seconds.")

    def _watch_parts(self) -> None:
        """A hearing thread that ended on its own (not shut down, and not reported by its own crash report)."""
        listener = self.listener
        alive, stop = getattr(listener, "is_alive", None), getattr(listener, "_stop", None)
        if listener is None or alive is None or stop is None or getattr(listener, "ident", None) is None:
            return  # none, a stand-in, or not started yet
        if not alive() and not stop.is_set():
            stop.set()  # reported once
            self._part_failed("hearing", T("поток слуха завершился", "the hearing thread ended"))

    def fix(self, action: str) -> str:
        """The readiness check's one-click fixes (selfcheck.py, IDEAS_PLAN item 19). The words of the result."""
        from . import selfcheck

        if action in ("restart_voice", "restart_hearing"):
            part = action.removeprefix("restart_")
            self.health.reset(part)
            return self._restart_part(part)
        if action == "mic_default":
            self.settings.stt.input_device = ""
            self.settings.save()
            if self.listener is not None:
                self._restart_part("hearing")  # the new listener opens the default one
            return T("Теперь слушаю микрофон по умолчанию.", "I use the default microphone now.")
        if action == "setup":
            self._setup_again()
            return ""
        return selfcheck.run_fix(action, self.settings)

    def _rest_voice(self) -> None:
        """On the same half-minute timer: a voice model nobody has needed for a while leaves memory (speech/tts.py), and is
        back in time for whatever is due to be said."""
        if getattr(self.speaker, "rest", None) is None:
            return

        def go() -> None:
            try:
                self.speaker.warm_up() if self._said_soon(120) else self.speaker.rest()
            except Exception:  # noqa: BLE001 - a memory measure must never break anything
                log.exception("resting the voice failed")

        threading.Thread(target=go, name="dronedesk-voice-rest", daemon=True).start()  # ending the worker can take seconds

    def _said_soon(self, seconds: float) -> bool:
        """Will a timer, a reminder or a meeting's warning be said within this time?"""
        now = time.time()
        moments = [t.due for t in (self.timers.next(),) if t is not None] + [r.due for r in self.productivity.reminders.pending()[:1]]
        meeting = self.schedule.next_one()
        if meeting is not None:
            moments.append(meeting[0] - self.settings.calendar.remind_minutes * 60)
        return any(moment - now < seconds for moment in moments)

    def _check_power(self) -> None:
        """Low battery (and not plugged in): listen only after a click. Plugged in again: back to the name."""
        power = read_power()
        changed = self.power_policy.update(power, self.settings.power.saver, self.settings.power.below_percent)
        if changed is None:
            return
        self.assistant.set_power_saver(changed, power.low_reason)
        utility_motion.configure(saver=changed)
        self.avatar.set_power_saver(changed)
        self.tray.setToolTip(f"{PRODUCT}: экономия батареи" if changed else PRODUCT)

    def _toggle_diagnostic(self) -> None:
        on = self.diag_action.isChecked()
        self.settings.stt.diagnostic = on
        self.settings.save()
        if on:
            mic = getattr(self.listener, "active_device", "") or "микрофон по умолчанию"
            opened = "открыт" if self.listener is not None and self.listener.mic_open else "закрыт"
            self._on_bubble(
                f"Микрофон: {mic}\nЗапись: {opened}\nГовори — я покажу, что услышала, но ничего не выполню.", "diag")
        else:
            self._on_bubble("Проверка слуха выключена. Команды выполняются.", "status")

    def _open_portrait_folder(self) -> None:
        import os

        os.startfile(str(data_dir()))  # noqa: S606 - opens the user's own data folder

    def _reload_portrait(self) -> None:
        name = self.avatar.load_avatar(data_dir() / "avatar" / self.settings.ui.avatar)
        self._apply_worn()
        found = self.avatar.load_portraits(data_dir())
        if name:
            text = f"Образ загружен: {name}."
        elif found:
            text = "Нашла: " + ", ".join(found)
        else:
            text = "Своей картинки нет — показываю встроенный портрет."
        self._on_bubble(text, "status")

    def _toggle_on_top(self) -> None:
        self.settings.ui.always_on_top = self.on_top_action.isChecked()
        self.settings.save()
        self.avatar.setWindowFlag(Qt.WindowStaysOnTopHint, self.settings.ui.always_on_top)
        self.avatar.show()

    def _apply_language(self) -> None:
        """The language or the clock changed in the settings: everything follows now, without a restart. Commands and
        her lines at once; the menu is rebuilt; the voice (Piper base + the drone's model of that language) and the
        recogniser reload in the background, and nothing is said until the new voice is ready."""
        i18n.set_language(self.settings.ui.language, self.settings.ui.clock_format)
        character = self.assistant.character
        self.assistant.reactions.set_character(character, force=True)
        self.ai.persona = character.persona()
        self.bubble.name = character.display_name
        self._build_menu()
        if self.listener is not None and hasattr(self.listener, "set_language"):
            self.listener.set_language()

        def voice() -> None:
            switch = getattr(self.speaker, "set_language", None)
            if switch is not None:
                switch()
            self._follow_voice(character)

        threading.Thread(target=voice, name="dronedesk-language", daemon=True).start()

    def _apply_size(self) -> None:
        """Her size from the settings. Where the user left her, her desk stays on its spot; a corner is kept by _place_avatar."""
        ui, old = self.settings.ui, self.avatar.frameGeometry()
        if self.avatar.scale == ui.size_of(ui.avatar) / 100:
            return
        anchor = QPoint(old.center().x(), old.bottom() - self.avatar.below)
        untouched = (ui.x, ui.y) == (old.x(), old.y())  # else the settings have a new place, meant for the new size
        self.avatar.load_avatar(data_dir() / "avatar" / ui.avatar)
        self._apply_worn()
        if untouched:
            self._move_to_anchor(anchor)

    def _apply_look(self) -> None:
        """The look and the place from the settings, shown now: on the desktop, in the menu's ticks, and by what stands next to her."""
        ui = self.settings.ui
        utility_motion.configure(ui.animation)
        self.avatar.set_animation(ui.animation)
        self.avatar.music_intensity = self._dance_strength()
        if bool(self.avatar.windowFlags() & Qt.WindowStaysOnTopHint) != ui.always_on_top:
            self.avatar.setWindowFlag(Qt.WindowStaysOnTopHint, ui.always_on_top)  # this hides a window
        self.avatar.show()
        self._apply_size()
        self._place_avatar()
        self.bubble.reposition(self.avatar.frameGeometry())
        self._box_follow()
        if self.player is not None:
            self.player.set_size(self.settings.media.size)
            if self.player.isVisible():
                self.player.follow_avatar()
        self.on_top_action.setChecked(ui.always_on_top)
        if ui.animation in self.animation_actions:
            self.animation_actions[ui.animation].setChecked(True)

    def _hub(self) -> Hub:
        """What the pages of the main window may ask and do (ui/live.py)."""
        zone = self.settings.productivity.timezone or T(f"как в Windows ({time.strftime('%Z')})", "as in Windows")
        return Hub(
            current=lambda: self.assistant.character.id, state=lambda: self.assistant.state, level=lambda: self.avatar.mic_level,
            rig=self._rig_of, use=self._switch_drone, preview_voice=self._preview_voice, run=self._run_phrase,
            type=self._type_command, listen=self.assistant.activate, test_mic=self._test_mic, tune=self._calibrate_name,
            place=lambda: Place.of(self.avatar), connectors=self.productivity.connectors, auth=self.productivity.auth,
            settings=self.settings, save=self.settings.save, google=self._google_account, zone=zone,
            registry=self.registry, permissions=self.assistant.permissions, activity=self.assistant.activity,
            stop_agent=self.assistant.stop_agent, agent_running=lambda: self.assistant.agent_running,
            custom=self._custom_phrases, phone=self.phone)

    def _rig_of(self, character_id: str):
        """The drawing of one drone as it is installed on this computer; None when she has none."""
        from .avatar.rig import Rig
        from .characters import BY_ID

        folder = BY_ID[character_id].avatar
        if not folder:
            return None
        if folder not in self._rigs:
            self._rigs[folder] = Rig.load(data_dir() / "avatar" / folder)
        return self._rigs[folder]

    def _preview_voice(self, character_id: str) -> None:
        """A line in the voice of a drone who may not be the active one; afterwards the active one has hers back."""
        from .characters import BY_ID

        if self.settings.voice.quiet:
            self._on_bubble(T("Сейчас тихий режим: голос не звучит.", "Quiet mode is on: there is no sound."), "status")
            return
        character = BY_ID[character_id]
        if character_id != self.assistant.character.id:
            self._follow_voice(character)
            self._foreign_voice.start()
        line = character.line("greeting", character.display_name)
        if self.assistant.greet(line):
            self._on_bubble(line, "status")
        else:
            self._own_voice()
            self._on_bubble(T("Сейчас она занята. Попробуйте через минуту.", "She is busy now. Try again in a minute."), "status")

    def _own_voice(self) -> None:
        self._foreign_voice.stop()
        self._follow_voice(self.assistant.character)

    def _run_phrase(self, text: str) -> None:
        """Typed in the chat, a chip or a button: a request in text (at night with night text on, answered in text)."""
        self.assistant.awake_until = self.assistant.clock() + self.settings.wake.listen_window_s
        self.assistant.submit(text, via="text")

    def _test_mic(self, on: bool) -> str:
        """The level of the microphone for the voice page. Meanwhile what is heard is shown and not run (the hearing check,
        for this moment only: it is not saved)."""
        if self.listener is None:
            return T("Микрофон недоступен: распознавание речи не запущено.", "The microphone is not available: speech recognition isn't running.")
        if on and self._mic_test is None:
            self._mic_test = (self.settings.stt.diagnostic, self.listener.mic_open)
            self.settings.stt.diagnostic = True
            if not self.listener.mic_open:
                self.listener.open_mic()
        elif not on and self._mic_test is not None:
            (self.settings.stt.diagnostic, was_open), self._mic_test = self._mic_test, None
            if not was_open and self.assistant.state is State.SLEEPING:
                self.listener.close_mic()
        return ""

    def _folder_named(self, words: str) -> tuple[str, str] | None:
        """A folder the user named by one of their own names ("папка проекта"): (path, label) from the command catalog."""
        target = self.catalog.resolve(words)
        return (target.value, target.label) if target is not None and target.kind == "folder" else None

    def _action_words(self, tool_id: str) -> str:
        """An action as she names it in a sentence ("сделать снимок экрана"), in the current language."""
        from .ui.agent_pages import title_of

        tool = self.registry.get(tool_id)
        text = title_of(tool) if tool is not None else ""
        return text[:1].lower() + text[1:]

    def _open_where(self, where: str) -> None:
        """A window her answer opens (docs/V3_PLAN.md Part F): her memory, the Permissions page, the Activity log."""
        if where == "memory":
            self._open_memory()
        elif where in ("permissions", "agent"):
            self._open_settings("permissions_page")
        elif where == "activity":
            self._open_settings("activity_page")
        else:
            log.warning("no window called %r", where)

    def _open_settings(self, page: str = "") -> None:
        """The main window: the drones, the settings, the commands, the connections. One at a time; `page` opens it there."""
        if self.window is None or not self.window.isVisible():
            try:
                mics = input_devices()
            except Exception:  # noqa: BLE001
                mics = []
            voice_status = T("Голос загружен", "Voice loaded") if getattr(self.speaker, "ready", False) else (self.voice_problem or T("Загружается", "Loading"))
            from .ui.player_spot import Spot

            self.window = SettingsDialog(self.settings, mics, voice_status, self.ai.probe, place=Place.of(self.avatar), hub=self._hub(),
                                         spot=lambda: Spot.of(self.player))
            self.window.setWindowIcon(self._icon())
            self.window.look_applied.connect(self._apply_look)
            self.window.applied.connect(lambda window=self.window: self._settings_saved(window))
            self.window.accepted.connect(lambda window=self.window: self._settings_saved(window))
        if page:
            self.window.open_page(getattr(self.window, page))
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _settings_saved(self, window: SettingsDialog) -> None:
        language_before = (self.settings.ui.language, self.settings.ui.clock_format)
        tier_before = self.settings.performance.tier
        window.apply()
        if self.settings.performance.tier != tier_before:
            self._apply_tier()
        self.assistant.activity.enabled = self.settings.agent.activity_log
        self._apply_io()
        if (getattr(self, "_her_keys", ""), getattr(self, "_chat_keys", ""), getattr(self, "_dictation_keys", "")) \
                != self._wanted_keys():
            self._start_hotkeys()  # at once, all: keys moved from one to another must be let go before they are taken
        self._apply_look()
        self._apply_media_settings()
        try:
            set_autostart(self.settings.start_with_windows)
        except Exception:  # never let it stop the rest of the save (the language, the calendars) as it once did
            log.exception("autostart change failed")
        self.ai.status = "unknown"
        if self.settings.calendar.ics:
            threading.Thread(target=self._refresh_calendars, name="dronedesk-calendars", daemon=True).start()
        else:
            self.schedule.set_external([])
        self.power_action.setChecked(self.settings.power.saver)
        self._check_power()  # a new threshold may apply at once
        if (self.settings.ui.language, self.settings.ui.clock_format) != language_before:
            self._apply_language()
        self._on_bubble("Настройки сохранены.", "success")

    # ------------------------------------------------------------- quit

    # -------------------------------------------------------- productivity

    def _show_reminder_card(self, reminder_id: int, words: str, related: str) -> None:
        self.reminder_card.push(reminder_id, words, related, self.avatar.frameGeometry())

    def _on_reminder_card(self, action: str, reminder_id: int) -> None:
        book = self.productivity.reminders
        reminder = book.get(reminder_id)
        if reminder is None:
            return
        try:
            if action == "done":
                book.complete(reminder)
            elif action == "snooze":
                book.snooze(reminder, 10)
                self._on_bubble(f"Отложила: {reminder.text}, через 10 минут.", "status")
            elif action == "dismiss":
                book.dismiss(reminder)
            elif action == "open" and reminder.related:
                self.productivity.files.open(reminder.related)
        except Exception as error:  # noqa: BLE001 - a card button never takes the program down
            log.exception("reminder card action failed")
            self._on_bubble(f"Не получилось: {type(error).__name__}", "error")

    def _open_panel(self, key: str, make) -> None:
        panel = self._panels.get(key)
        if panel is None or not panel.isVisible():
            panel = make()
            self._panels[key] = panel
            panel.setWindowIcon(self._icon())
        panel.show()
        panel.raise_()
        panel.activateWindow()

    def _open_reminders(self) -> None:
        self._open_panel("reminders", lambda: RemindersPanel(self.productivity.reminders, self.knowledge))

    def _open_memory(self) -> None:
        services = self.registry.services
        self._open_panel("memory", lambda: MemoryPanel(self.productivity.memory, self.knowledge, self.settings,
                                                       self.settings.save, services.output_dir))

    def _open_connections(self) -> None:
        self._open_settings("connections")

    def _google_account(self, connect: bool) -> None:
        """Sign in or out on a worker thread (a browser round trip); the answer comes back as a bubble."""
        def work() -> None:
            try:
                text = (productivity_setup.connect_google if connect else productivity_setup.disconnect_google)(self.productivity)
            except Exception as error:  # noqa: BLE001
                log.exception("google account change failed")
                text = f"Не получилось: {type(error).__name__}"
            self.bridge.bubble.emit(text, "status")

        if connect:
            self._on_bubble("Открываю страницу входа Google в браузере…", "status")
        threading.Thread(target=work, name="google-account", daemon=True).start()  # the open window notices the change itself

    def quit(self, restart: bool = False) -> None:
        log.info("shutting down%s", " to restart" if restart else "")
        if self.window is not None:
            self.window.reject()
        self.power_timer.stop()
        self.tick.stop()
        self.dictation.cancel()  # nothing half-dictated is written while the program closes
        self._dictation_tick.stop()
        self.watches.close()
        self.phone.close()
        self.assistant.shutdown()
        if self.listener is not None:
            self.listener.shutdown()
        self.speaker.close()
        for keys in (self.hotkey, self.chat_hotkey, self.dictation_hotkey):
            if keys is not None:
                keys.stop()
        if self.chat_panel is not None:
            self.chat_panel.hide()
        if self.type_box is not None:
            self.type_box.hide()
        self._esc_watch.stop()
        if self.player is not None and getattr(self.player, "moods", None) is not None:
            self.player.moods.stop()
        self.status_line.hide()
        self.pointer.hide()
        self.chat_log.save()
        self.reminder_card.hide()
        if self.player is not None:
            self.player.close_player()
        try:
            from .media import sessions as media_sessions

            media_sessions.close()
        except Exception:  # noqa: BLE001
            log.exception("closing the media thread failed")
        try:
            self.productivity.store.close()
        except Exception:  # noqa: BLE001
            log.exception("closing productivity.db failed")
        self.tray.hide()
        self.app.exit(RESTART if restart else 0)


def _show_channel() -> str:
    """One per data folder: a copy running on another data folder is another copy."""
    return "DroneDesk-" + hashlib.sha1(str(data_dir()).encode("utf-8")).hexdigest()[:12]


def ask_running_to_show() -> None:
    socket = QLocalSocket()
    socket.connectToServer(_show_channel())
    if socket.waitForConnected(500):
        socket.write(b"show")
        socket.waitForBytesWritten(200)
        socket.disconnectFromServer()


def main() -> int:
    logs = _setup_logging()
    app = QApplication(sys.argv)
    from PySide6.QtGui import QFontDatabase

    for font in (data_dir() / "fonts").glob("*.tt[fc]"):  # the user's own fonts, not part of the project
        QFontDatabase.addApplicationFont(str(font))
    app.setApplicationName(PRODUCT)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(str(data_dir() / "nori.lock"))  # the lock file keeps its old name: internal
    if not lock.tryLock(100):
        log.info("another %s is already running: asking it to come forward", PRODUCT)
        ask_running_to_show()  # a second double-click on the shortcut must not look like nothing happened
        return 0
    log.info("%s %s starting (logs in %s)", PRODUCT, __version__, logs)
    first = Settings.load()
    if not first.profile.welcome_done:  # a new install: who they are, what this PC can run, only the models they need
        from .ui import welcome

        try:
            welcome.run(app, first)
        except Exception:  # noqa: BLE001 - DroneDesk still starts with what is there; the welcome comes back next time
            log.exception("the welcome setup failed")
    dronedesk = DroneDeskApp(app)  # noqa: F841 - kept alive for the event loop
    return app.exec()
