"""Starts DroneDesk: builds every part, wires them through Qt signals, and shuts down cleanly.

Startup never blocks on a model: the avatar appears at once, and the voice
(Piper, ~7 s), the recogniser (GigaAM, ~5 s) and the program list load on
background threads while DroneDesk already shows she is waking up.
"""

from __future__ import annotations

import hashlib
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
from PySide6.QtWidgets import QApplication, QInputDialog, QMenu, QMessageBox, QSystemTrayIcon

from . import __version__
from .ai import LocalAI, build_context
from . import i18n
from .i18n import T, state_label
from .assistant import Assistant, State
from .catalog import Catalog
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
from .ui.hotkey import Hotkey, hotkey_label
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

    state = Signal(object)
    bubble = Signal(str, str)
    mic_level = Signal(float)
    voice_level = Signal(float)
    speech_ended = Signal()
    heard_final = Signal(str, str, object)  # text, second recogniser's text ("" when there is none), {word: gap} of English-sounding words
    heard_partial = Signal(str)
    stt_ready = Signal()
    problem = Signal(str)
    voice_ready = Signal()
    character = Signal(str)  # the assistant switched the drone by voice ("переключись на Ви")
    event = Signal(str)  # the character should react: timer | alarm | charge
    quiet = Signal(bool)  # quiet mode was switched by voice ("тихий режим")
    reminder = Signal(int, str, str)  # a reminder was said: id, words, related file -> the reminder card


class _UiAdapter:
    """The Assistant's Ui protocol, delivered to the GUI thread as queued signals."""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge

    def state_changed(self, state: State) -> None:
        self.bridge.state.emit(state)

    def bubble(self, text: str, kind: str) -> None:
        self.bridge.bubble.emit(text, kind)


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


class DroneDeskApp:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.settings = Settings.load()
        i18n.set_language(self.settings.ui.language, self.settings.ui.clock_format)  # before anything says a word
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
            )
        except VoiceError as error:
            self.voice_problem = str(error)
            self.speaker = SilentSpeaker()

        self.stt_problem = ""
        hearing_ready = threading.Event()  # the voice model loads after the recogniser: together they took five times as long
        self.speaker.start_gate = hearing_ready
        try:
            self.listener: Listener | None = Listener(
                self.settings.stt,
                on_partial=self.bridge.heard_partial.emit,
                on_final=self.bridge.heard_final.emit,
                on_level=self.bridge.mic_level.emit,
                on_error=lambda text: (hearing_ready.set(), self.bridge.problem.emit(text)),
                on_ready=lambda: (hearing_ready.set(), self.bridge.stt_ready.emit()),
            )
        except SttError as error:
            self.stt_problem = str(error)
            self.listener = None
            hearing_ready.set()

        self.entities = EntityStore(data_dir() / "entities.json")
        self.engine.entities = self.entities
        self.custom = CustomStore(data / "commands.json")  # the user's own phrases: chains of ordinary commands
        self.engine.custom = self.custom
        self.assistant = Assistant(self.settings, self.engine, self.registry, self.speaker, self.listener,
                                   _UiAdapter(self.bridge), ai=self.ai,
                                   latinizer=Latinizer(self.settings.ai) if self.settings.ai.enabled else None, entities=self.entities,
                                   timers=self.timers, schedule=self.schedule)

        if self.listener is not None:
            self.listener.deaf_source = self.assistant.is_deaf  # the microphone hears nothing while she talks
            self.listener.listening_source = lambda: self.assistant.state is State.LISTENING

        # ------------------------------------------------------- signals
        b = self.bridge
        b.state.connect(self._on_state)
        b.bubble.connect(self._on_bubble)
        b.mic_level.connect(lambda v: setattr(self.avatar, "mic_level", v))
        b.voice_level.connect(lambda v: setattr(self.avatar, "voice_level", v))
        b.speech_ended.connect(self.assistant.speech_finished)
        b.speech_ended.connect(lambda: self._own_voice() if self._foreign_voice.isActive() and not self.assistant._speech_busy() else None)
        b.heard_final.connect(self.assistant.on_final)
        b.heard_partial.connect(self.assistant.on_partial)
        b.stt_ready.connect(self._on_stt_ready)
        b.problem.connect(lambda text: self._on_bubble(text, "error"))
        b.voice_ready.connect(lambda: log.info("voice ready"))
        b.character.connect(self._apply_drone)
        b.quiet.connect(self._apply_quiet)
        b.event.connect(self.avatar.react)
        self.reminder_card = ReminderCard()
        self.reminder_card.acted.connect(self._on_reminder_card)
        b.reminder.connect(self._show_reminder_card)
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
        self.assistant.on_event = self.bridge.event.emit
        self.avatar.clicked.connect(self.assistant.activate)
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
        self.hotkey = Hotkey(self.settings.wake.hotkey)
        self.hotkey.pressed.connect(self.assistant.activate)
        self.hotkey.failed.connect(lambda text: self._on_bubble(text, "error"))
        self.hotkey.start()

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

        threading.Thread(target=self._background_start, name="dronedesk-start", daemon=True).start()
        self._apply_drone(self.assistant.character.id, load_avatar=False)
        self._intro = None
        self._voice_loaded = False  # her greeting in the intro is said only once the voice is there
        self.bridge.voice_ready.connect(lambda: setattr(self, "_voice_loaded", True))
        if not self.settings.ui.intro_seen:  # the first start: the intro and the choice of a drone (the models load meanwhile)
            QTimer.singleShot(200, lambda: self._show_intro(skip_title=False))
        elif self.settings.ui.intro_on_start and self.settings.ui.animation not in ("reduced", "off"):
            self.avatar.hide()  # she arrives with the short intro, not before it
            QTimer.singleShot(0, lambda: self._show_intro(skip_title=False, short=True))
        if self.listener is not None:
            self.listener.start()

    # ------------------------------------------------------------ startup

    def _background_start(self) -> None:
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
        self.bubble.hold(state is State.SPEAKING)
        self.tray.setToolTip(f"{PRODUCT}: {state_label(state)}")
        self._refresh_popup()
        if to_ui(state) is UiState.IDLE:
            # What the bubble said about listening or hearing is over; do not let it linger.
            self.bubble.dismiss_listening()

    def _on_bubble(self, text: str, kind: str) -> None:
        text = i18n.localize(text, kind)  # in English nothing Russian is shown (i18n.py)
        if kind in ("success", "error"):
            self.avatar.flash(kind == "success")
        if self.settings.ui.show_bubble:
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
        self.player.on_library = lambda albums: self.entities.set_library(player_ui.library.artists(albums, self.player.folders()))
        if self.player.library_ready.is_set():
            self.player.on_library(self.player.albums)
        media_tools.PLAYER = SimpleNamespace(hub=hub, window=self.player)
        self.player.set_character(self.assistant.character.id, animate=False)
        self.avatar.music_intensity = self.settings.media.dance_intensity / 100
        self.player.dance.connect(self.avatar.set_music)
        self.player.track_changed.connect(self.avatar.set_track)
        self.bubble.beside = lambda: self.player.geometry() if self.player is not None and self.player.isVisible() else None
        self.player.placed.connect(lambda: self.bubble.reposition(self.bubble.anchor))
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

    def _apply_media_settings(self) -> None:
        """After the settings dialog: the player follows at once (folders are read again, nothing restarts)."""
        m = self.settings.media
        self.avatar.music_intensity = m.dance_intensity / 100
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
                         self.settings.voice.quiet, self.player is not None and self.player.isVisible())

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
            "listen": self.assistant.activate, "type": self._type_command, "quiet": self._set_quiet, "player": self._toggle_player,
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

    def _type_command(self, words: str = "") -> None:
        text, ok = QInputDialog.getText(None, PRODUCT, T("Команда или вопрос:", "A command or a question:"), text=words)
        if ok and text.strip():
            self._run_phrase(text.strip())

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

    def _selfcheck(self) -> None:
        """What is installed and what is not (dronedesk/selfcheck.py); the local AI's state is asked fresh each time."""
        from .selfcheck import run_checks
        from .ui.selfcheck_dialog import SelfCheckDialog

        SelfCheckDialog(lambda: run_checks(self.settings, character=self.assistant.character, ai_status=self.ai.check)).exec()

    def _toggle_power_saver(self) -> None:
        self.settings.power.saver = self.power_action.isChecked()
        self.settings.save()
        self._check_power()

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
        if bool(self.avatar.windowFlags() & Qt.WindowStaysOnTopHint) != ui.always_on_top:
            self.avatar.setWindowFlag(Qt.WindowStaysOnTopHint, ui.always_on_top)  # this hides a window
        self.avatar.show()
        self._apply_size()
        self._place_avatar()
        self.bubble.reposition(self.avatar.frameGeometry())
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
            settings=self.settings, save=self.settings.save, google=self._google_account, zone=zone)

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
        self.assistant.awake_until = self.assistant.clock() + self.settings.wake.listen_window_s
        self.assistant.submit(text)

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

    def _open_settings(self, page: str = "") -> None:
        """The main window: the drones, the settings, the commands, the connections. One at a time; `page` opens it there."""
        if self.window is None or not self.window.isVisible():
            try:
                mics = input_devices()
            except Exception:  # noqa: BLE001
                mics = []
            voice_status = T("Голос загружен", "Voice loaded") if getattr(self.speaker, "ready", False) else (self.voice_problem or T("Загружается", "Loading"))
            self.window = SettingsDialog(self.settings, mics, voice_status, self.ai.probe, place=Place.of(self.avatar), hub=self._hub())
            self.window.setWindowIcon(self._icon())
            self.window.look_applied.connect(self._apply_look)
            self.window.accepted.connect(lambda window=self.window: self._settings_saved(window))
        if page:
            self.window.open_page(getattr(self.window, page))
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()

    def _settings_saved(self, window: SettingsDialog) -> None:
        language_before = (self.settings.ui.language, self.settings.ui.clock_format)
        window.apply()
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

    def quit(self) -> None:
        log.info("shutting down")
        if self.window is not None:
            self.window.reject()
        self.power_timer.stop()
        self.tick.stop()
        self.assistant.shutdown()
        if self.listener is not None:
            self.listener.shutdown()
        self.speaker.close()
        self.hotkey.stop()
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
        self.app.quit()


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
    dronedesk = DroneDeskApp(app)  # noqa: F841 - kept alive for the event loop
    return app.exec()
