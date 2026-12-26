"""Settings: one JSON file, one source of truth, never silently reset.

The voice section is the fix for NORI 1's voice substitution: the TTS engine
and the exact model file live here and nowhere else, and there is no
automatic fallback - a missing voice is an error the user sees, not a cue to
pick some other voice.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

log = logging.getLogger("dronedesk.config")

APP_DIR = Path(__file__).resolve().parents[1]
MODELS_DIR = APP_DIR / "models"


def repair_paths(settings: "Settings", exists=os.path.exists) -> list[str]:
    """The settings file keeps the full path of every model, so a program folder that was moved (or copied to another
    computer along with its data) pointed at models that are not there any more. A path that is gone, while the same
    model sits where this installation keeps it, is taken from there. Returns what was changed."""
    changed: list[str] = []
    for section, names in (("voice", ("model_path", "model_path_en", "rvc_python", "xtts_python", "xtts_model_dir")), ("stt", ("model_path", "qwen_model_path", "english_model_path"))):
        current, fresh = getattr(settings, section), type(getattr(settings, section))()
        for name in names:
            stored, default = getattr(current, name), getattr(fresh, name)
            if stored and stored != default and not exists(stored) and exists(default):
                setattr(current, name, default)
                changed.append(f"{section}.{name}")
                log.warning("%s.%s: %s is gone, using %s", section, name, stored, default)
    return changed


def data_dir() -> Path:
    base = os.environ.get("DRONEDESK_DATA_DIR") or os.path.join(os.environ.get("APPDATA", str(Path.home())), "NORI2")
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class VoiceConfig:
    backend: str = "piper"  # "piper" | "rvc" (Piper re-voiced) | "xtts" (XTTS-v2); there is deliberately no "auto"
    model_path: str = str(MODELS_DIR / "piper" / "ru_RU-dmitri-medium.onnx")
    # The base voice in English (ui.language = "en"): under the drones' English RVC models (models/rvc/en/<id>).
    model_path_en: str = str(MODELS_DIR / "piper" / "en_US-amy-low.onnx")
    language: str = "ru_RU"
    speed: float = 1.0  # 1.0 = model default; >1 faster (maps to Piper length_scale = 1/speed)
    volume: float = 1.0  # 0..1, applied to samples before playback
    quiet: bool = False  # answers only in the bubble; a timer or an alarm is still said aloud
    allow_fallback: bool = False  # kept explicit so nobody "helpfully" adds one later
    # Where the drone's voice is computed: "auto" = an NVIDIA card when the voice environment has the GPU build of torch
    # (scripts/setup_hardware.py installs it) and the card has room, else the processor; "cpu" = never the card.
    device: str = "auto"
    # backend "rvc": Piper speaks (model_path above is the base voice) and an RVC model re-voices it.
    rvc_model_dir: str = str(MODELS_DIR / "rvc" / "uzi")  # holds the .pth and .index of the character voice
    rvc_python: str = str(APP_DIR / ".venv-rvc" / "Scripts" / "python.exe")  # the environment with torch
    rvc_pitch: int = 3  # semitones up from the base voice (a male base voice -> Uzi measured at ~233 Hz)
    rvc_threads: int = 3  # this laptop has 4 physical cores: the voice, the recogniser and the language model must not all take every one
    # backend "xtts": XTTS-v2 speaks in the drone's voice (models/voices/<id>/ref.wav). Its own environment, like RVC's.
    xtts_python: str = str(APP_DIR / ".venv-xtts" / "Scripts" / "python.exe")
    xtts_model_dir: str = str(MODELS_DIR / "xtts")
    # 6 again (2026-12-17): the chat model runs on the Intel GPU now, and measured with the recogniser running at the same time
    # the voice is about 1.8x faster (real-time factor 2.4 instead of 4.3) while a phrase takes 3.0 s to read instead of 2.5 s.
    # It was lowered from 6 to 3 once, when the chat model still shared the processor and a phrase took 41 s to read.
    xtts_threads: int = 6
    xtts_temperature: float = 0.65
    xtts_rest_min: int = 15  # silent this long: the voice model (3-4 GB) is unloaded until she is called again. 0 = never
    # The same for her RVC voice converter (~1.8 GB: torch, HuBERT, the pitch model and her voice). Back in ~10 s, started
    # the moment she hears her name, so it loads while the phrase is read and the answer thought of; stored phrases play
    # meanwhile without it. 0 = never (2026-12-24).
    rvc_rest_min: int = 15
    # The model and pitch follow the active character (dronedesk/characters.py); this table only overrides her pitch,
    # {"v": 5}: semitones, for tuning by ear without touching the code.
    rvc_pitch_by_character: dict = field(default_factory=dict)
    rvc_pitch_by_character_en: dict = field(default_factory=dict)  # the same for the English models
    # EXPERIMENT 2026-12-20: Uzi's English voice made live by Chatterbox on the Intel GPU (speech/chatterbox_client.py).
    # "off" | "new" (only what is not rendered ahead of time) | "all" (every sentence live: the speed test)
    chatterbox: str = "off"
    chatterbox_dir: str = str(APP_DIR.parent / "chatterbox-cpp")
    chatterbox_rest_min: int = 0  # >0: silent this long, Chatterbox (1.8 GB) leaves memory until called. Off: the user found the ~20 s return too slow (2026-12-22)
    chatterbox_model: str = "turbo"  # "turbo" (faster, chosen 2026-12-21) or "mtl" (the multilingual model used before)
    chatterbox_one_voice: bool = True  # one loaded model that swaps the voice clip per tone: leaves the GPU to the chat model
    chatterbox_rvc: bool = True  # her RVC model over Chatterbox (variant K); off: Chatterbox's own clone of her clip, 3-7 s sooner a piece
    chatterbox_piece_chars: int = 48  # longer sentences are made in pieces of at most this many characters
    chatterbox_cfm_steps: int = 5  # refinement steps of the voice decoder: 10 is the model's own, 5 measured ~1.7x faster


@dataclass
class SttConfig:
    backend: str = "gigaam"  # "gigaam" (GigaAM-Multilingual + Whisper second reader) or "qwen" (Qwen3-ASR-1.7B alone)
    qwen_model_path: str = str(MODELS_DIR / "qwen3-asr-17")
    qwen_language: str = ""  # "" = the model decides per phrase; "Russian" forces it
    # Tell the model which words to expect (speech/qwen_asr.py). Off: measured on natural voices it helps little (commands 95 ->
    # 98 of 105, names 20 -> 21 of 30) and costs almost a second on every phrase. Try it if she mishears your commands.
    qwen_hint: bool = False
    qwen_threads: int = 3  # ONNX Runtime threads of the recogniser: three of the four physical cores, one stays for the interface
    model_path: str = str(MODELS_DIR / "gigaam-ml")
    input_device: str | None = None  # None = Windows default microphone
    sensitivity: int = 85  # 0..100; lower ignores quiet background sound
    # The longest one phrase may be, in seconds (3..10). In a noisy room the pause that ends a phrase may never come: the phrase
    # is cut here and read as it is. Shorter answers sooner in noise; longer leaves room for long dictation.
    max_phrase_s: float = 7.0
    diagnostic: bool = False  # hearing check: show what was heard and understood, execute nothing
    english_pass: bool = True  # Whisper reads phrases where GigaAM doubts words (English names in a Russian sentence)
    english_model_path: str = str(MODELS_DIR / "whisper-ov")
    english_device: str = "GPU"  # OpenVINO device: the Iris Xe; "CPU" is ~4x slower
    # The second reader holds ~1.0 GB while loaded (measured 2026-12-24 on the Iris Xe: +1.46 GB loaded, 1.0 GB back when
    # released; 12.7 s to load). Unused this many minutes, it rests; the next speech brings it back in the background.
    # 0 = it never rests. The model itself never changes.
    english_rest_min: int = 15


@dataclass
class WakeConfig:
    # Strong forms are how the small Vosk model actually transcribes "Нори"
    # (measured); any one of them at the start of a phrase wakes DroneDesk.
    strong: list[str] = field(default_factory=lambda: ["нори", "норе", "нору", "нора", "норри", "нория"])
    # Real words Vosk *also* produces for "Нори" - accepted only when the rest of
    # the phrase is a recognised command, so ordinary speech never wakes DroneDesk.
    weak: list[str] = field(default_factory=lambda: ["но", "море"])
    # Ctrl+Alt+Space was measured as already taken by another program on the
    # target laptop (RegisterHotKey error 1409); N comes from NORI 1.
    hotkey: str = "ctrl+alt+n"
    listen_window_s: float = 8.0  # the short follow-up window after an answer
    # A command that stops at a verb or at a word like "на" ("поставь музыку ...") waits this long for the rest: a pause
    # in the middle of a sentence is not the end of it. 0 = run at once.
    continue_window_s: float = 1.5
    click_window_s: float = 30.0  # how long she listens after a click on the avatar or the hotkey (a click again stops it)
    # After DroneDesk stops talking the microphone stays deaf this long: the room still rings, the
    # recogniser finishes phrases late, and her own last word would otherwise come back as a "command".
    echo_guard_s: float = 1.1
    enabled: bool = True
    extra: dict = field(default_factory=dict)  # character id -> the user's own extra ways to call her
    # character id -> the ways the name calibration heard HER name written on the user's voice. Weak forms: they count
    # only in front of a command that would run, so an ordinary word that a recogniser makes of "Ви" never wakes her alone.
    learned: dict = field(default_factory=dict)
    # No keyboard or mouse input for this long, or a locked screen: she goes to sleep (microphone closed) by herself,
    # and wakes by herself when the user is back. 0 = never (a laptop that is always in use).
    auto_sleep_minutes: int = 10


@dataclass
class PowerConfig:
    saver: bool = True  # on a low battery she listens only after a click or the hotkey (dronedesk/power.py)
    below_percent: int = 20  # "low": at or below this, and not plugged in


@dataclass
class PerformanceConfig:
    # Which voices and chat model this PC gets (dronedesk/tiers.py): "auto" (found from the PC) | "light" | "medium" | "high"
    tier: str = "auto"
    detected: str = ""  # what "auto" found on this PC, kept so the check runs once
    applied: str = ""  # the tier last put into the settings: a hand-picked voice stays until the tier changes


@dataclass
class ProfileConfig:
    """The welcome setup's answers (dronedesk/setup). Kept on this PC only; nothing here is ever sent anywhere."""
    welcome_done: bool = False  # a new install shows the welcome setup once; settings from before it existed count as done
    name: str = ""  # what the drones call the user ("" = no name)
    fandom: str = ""  # "fan" | "some" | "new": how well the user knows Murder Drones
    source: str = ""  # where they heard of DroneDesk (friend, youtube, ...)
    uses: list = field(default_factory=list)  # what they said they will use her for


@dataclass
class CalendarConfig:
    remind_minutes: int = 10  # how long before a meeting she says so
    # The first time she is called by name alone after 5 a.m. (until noon), she gives the morning brief instead of
    # "Слушаю..." (briefing.morning). Once a day; "доброе утро" asks for it any time.
    morning_brief: bool = False
    # Calendars to read (read-only): a path to an .ics file or an address, e.g. the "private address in iCal format" of a
    # Google calendar. The address is a secret of the user's: it stays in this file and goes nowhere else.
    ics: list = field(default_factory=list)


@dataclass
class ProductivityConfig:
    """The productivity layer (dronedesk/productivity): reminders, files, documents, memory, connectors."""
    timezone: str = ""  # an IANA name ("Asia/Tashkent"); "" = the Windows time zone, shown in the Connections panel
    missed: str = "announce"  # reminders that fell due while DroneDesk was off: "announce" | "summary" | "silent"
    quiet_reminders: bool = False  # a reminder shows its card and the bubble but is not said aloud
    reminder_card: bool = True  # the small card next to the character with Готово / Отложить / Закрыть
    grants: list = field(default_factory=list)  # SENSITIVE tool ids that run without asking ("files.move")
    # The Permissions page: tool id -> "allow" | "ask" | "never" (productivity/permissions.py). Only the choices that differ
    # from the standard are kept; a HIGH tool is never "allow".
    rules: dict = field(default_factory=dict)
    # Tool ids whose Allow came from an "always" answer to her question (docs/V3_PLAN.md F2): the Permissions page marks
    # them and can forget them (back to the standard rule).
    always: list = field(default_factory=list)
    folders: list = field(default_factory=list)  # extra approved folders for file search and changes
    disabled: list = field(default_factory=list)  # connectors switched off by the user ("google.drive")
    google_client_file: str = ""  # the OAuth client JSON from Google Cloud Console (docs/GOOGLE_SETUP.md)
    search_provider: str = "browser"  # "browser" | "duckduckgo" | "searxng"
    searxng_url: str = ""
    output_dir: str = ""  # where new documents go; "" = Documents\DroneDesk


@dataclass
class AgentConfig:
    """The agent (dronedesk/agent): a task in several steps that the language model plans and DroneDesk carries out through
    its own tools, under the rules of the Permissions page. No keyword: it takes the requests to do something that the
    commands did not understand, and those of several actions."""
    enabled: bool = True
    max_steps: int = 6  # actions in one task; then she stops and says what was done
    max_seconds: int = 180  # the whole task, the model's thinking included
    model: str = ""  # an Ollama model for the agent (hard tasks); "" = the conversation's model (ai.model)
    # A smaller, faster model for simple tasks (one action, nothing to read first); "" = the model above for everything.
    # A hard task, or a fumble of the fast model, goes to the model above (agent/brain.py TwoModelBrain).
    fast_model: str = ""
    # Where the agent's model runs: "local" (Ollama, the two models above) or "cloud" (Claude, agent/cloud.py; the key is
    # in Windows Credential Manager). The actions always run on this computer, under the same rules.
    backend: str = "local"
    cloud_model: str = "claude-opus-5-5"  # hard tasks
    cloud_fast_model: str = "claude-haiku-5-5"  # simple tasks; "" = the model above for everything
    activity_log: bool = True  # every action, who asked for it and what came of it, on the Activity page
    # How fast her hands move on the screen (docs/V3_PLAN.md C3): "careful" | "normal" | "fast"; each target is shown first.
    speed: str = "normal"
    # The sandbox for code the agent writes (dronedesk/sandbox): limits of one run
    sandbox_memory_mb: int = 512
    sandbox_cpu_s: int = 30  # processor time
    sandbox_wall_s: int = 60  # clock time, waiting included


# How long Ollama keeps the language model in memory after the last answer. The model takes 2-4 GB of a 16 GB laptop; it is
# warmed up again the moment she is called, so a longer stay only held memory nobody used.
KEEP_ALIVE = "3m"


@dataclass
class AiConfig:
    enabled: bool = True
    backend: str = "ollama"
    url: str = "http://127.0.0.1:11434"
    model: str = "granite4.1:3b"
    threads: int = 3  # Ollama num_thread; 0 = let Ollama decide (it takes every physical core and fights the voice)
    max_tokens: int = 90  # a voice answer longer than two sentences is a monologue (and takes long to voice)
    remember_chat: bool = True  # the last exchanges with the model stay in chat.json between runs
    timeout_s: float = 90.0


AVATAR_SIZES, PLAYER_SIZES = (60, 200), (70, 150)  # percent: the smallest and the largest


def percent(value, low: int, high: int) -> int:
    """A size from the settings file, whatever somebody wrote there."""
    return min(high, max(low, round(value))) if isinstance(value, (int, float)) and value == value else 100


@dataclass
class UiConfig:
    x: int | None = None
    y: int | None = None
    # the corner she keeps whatever her size is: "bottom_right"...; "" = where the user dragged her; "auto" = not decided
    # yet (a first start, or settings from before this existed)
    corner: str = "auto"
    size: int = 150  # avatar width in pixels (a layered character is shown at least 170 wide)
    sizes: dict = field(default_factory=dict)  # avatar folder -> percent of that (60..200), for each drone her own
    avatar: str = "uzi"  # folder under <data>/avatar holding the layered character
    animation: str = "full"  # "enhanced" | "full" | "reduced" | "off"
    always_on_top: bool = True
    show_bubble: bool = True
    character: str = ""  # which drone (characters.py); "" = derived from `avatar` (settings from before the roster)
    easter_eggs: bool = True  # small surprises in her own manner (dronedesk/eggs.py)
    # How much of her character shows, 0..100: her remarks around a result, her idle lines and her idle numbers.
    # 100 = as written; 50 = half as often; 0 = only the facts (the tools' own sentences), no remarks, no numbers.
    personality: int = 100
    idle_remarks: bool = True  # now and then (15-30 min, in a quiet stretch) one line of her own in the bubble
    idle_voice: bool = False  # ...and said aloud, not only shown (off: a remark nobody asked for should not talk over anything)
    egg_mode: str = "full"  # "full" | "minimal": minimal = hidden lines only as answers to a direct phrase, nothing unasked
    night_quiet: bool = True  # 23:00-05:00 (local time): no remarks unasked, answers without her extra words
    usage_stats: bool = False  # count what SHE opens (names and numbers only, data folder) and tell it once a week
    intro_seen: bool = False  # the full intro and the drone selection run once; the tray reopens them
    worn: dict = field(default_factory=dict)  # avatar folder -> the accessories the user put on her (["glasses"])
    intro_on_start: bool = True  # every later start: the short intro (ui/intro.py), about 3 s, any key ends it
    language: str = "ru"  # "ru" | "en": commands, her lines, the voice, the interface (dronedesk/i18n.py)
    clock_format: str = "auto"  # "auto" (24 h in Russian, 12 h in English) | "24h" | "12h"

    def size_of(self, folder: str) -> int:
        """How large this drone is drawn, in percent."""
        return percent(self.sizes.get(folder, 100) if isinstance(self.sizes, dict) else 100, *AVATAR_SIZES)


@dataclass
class MediaConfig:
    """The compact media player (dronedesk/ui/player.py)."""
    enabled: bool = True
    folders: list = field(default_factory=list)  # the user's music/video folders; [] = Music, Videos and <data>/Media
    include_video: bool = True
    mode: str = "mini"  # "mini" | "expanded" | "collapsed" | "hidden" (an old "video" opens as "mini")
    size: int = 100  # percent (70..150) of the small player; the full-screen one fills the screen anyway
    placement: str = "follow"  # "follow" (left of the avatar) | "manual" (where the user dragged it)
    x: int | None = None
    y: int | None = None
    always_on_top: bool = False  # a desktop widget by default, not over every window
    auto_hide: bool = False  # collapse to the small button after a while without the mouse
    auto_hide_s: int = 10
    volume: int = 70  # the player's own volume 0..100 (never the Windows volume)
    shuffle: bool = False
    repeat: str = "off"  # "off" | "all" | "one"
    resume: bool = True  # remember the track and position between runs
    source: str = "auto"  # "auto" | "local" | "yandex" | "spotify" | "browser": what the player shows and controls
    show_external: bool = True  # show Yandex Music / Spotify / browsers through Windows media sessions
    duck: bool = True  # lower the player's own volume while the drone speaks
    duck_level: int = 30  # percent of the volume kept while she speaks
    duck_external: bool = False  # also lower the external app's own mixer slider (never the master volume)
    dance: bool = True  # the avatar listens to the music (gentle moves of her own pictures)
    dance_intensity: int = 50  # 0..100
    nori_accent: str = "#6fd0ff"
    lyrics_online: bool = True  # ask lrclib.net for the words of the songs (it is told the title and the artist)
    show_look: bool = True  # the soundtrack of the show dresses the player in its albums' colours
    song_remarks: bool = True  # a drone says a few words (as text) when a song of the soundtrack is about her


@dataclass
class IoConfig:
    """How the user talks to her and how she answers (docs/V3_PLAN.md, Part A). "voice" | "text" | "both" each.
    What a mode does not use is never loaded: text in only = no speech recogniser; text out only = no voice models."""
    input: str = "both"  # voice: her name and the hotkey; text: typing; both: either, in one conversation
    output: str = "voice"  # voice: today's behaviour (she speaks, the bubble shows it); text: shown, never said; both
    night_text: bool = False  # during night quiet (ui.night_quiet, 23:00-05:00), answers are shown, not said


@dataclass
class FocusConfig:
    """Focus mode (dronedesk/focus.py). `distractions`: words of window titles she mentions once per session ("YouTube",
    "Steam"); empty by default: she warns about nothing the user did not name."""
    distractions: list[str] = field(default_factory=list)


@dataclass
class ChatConfig:
    """Typing to her (docs/V3_PLAN.md, Part B). The chat's history is kept only while memory is on (memory_enabled)."""
    # Opens and closes the typing box by her (ui/type_box.py; since 25.12.2026, before: the whole chat); never the same as
    # wake.hotkey. Ctrl+Alt+Space until 25.12.2026: the Claude app holds it on the user's laptop, so pressing it opened
    # Claude; that old default moves to a free spare by itself (app._free_chat_keys).
    hotkey: str = "ctrl+alt+c"


@dataclass
class DictationConfig:
    """Dictation anywhere (dronedesk/dictation.py, docs/V3_PLAN.md F1): hold the keys and speak; let go and the words are
    written where the cursor is. A short tap starts it and a second tap ends it; Esc throws it away."""
    enabled: bool = True
    hotkey: str = "ctrl+alt+d"  # never the same as wake.hotkey or chat.hotkey
    language: str = "auto"  # "auto" (the recogniser decides, piece by piece) | "ru" | "en"
    words: list = field(default_factory=list)  # the user's own words (names, terms): a close reading is written their way
    sounds: bool = True  # a soft chime when it starts and when it ends
    max_seconds: int = 120  # one dictation at most; then it is written as if the keys were let go


@dataclass
class PhoneConfig:
    """Approvals on the phone (dronedesk/phone.py, docs/V3_PLAN.md F7). Off until the user pairs a Telegram bot of their own;
    its token is kept in Windows Credential Manager, never in this file."""
    enabled: bool = False
    chat_id: int = 0  # the user's own chat with the bot, confirmed at this computer when it was paired
    wait_s: int = 30  # a question left unanswered at the computer this long goes to the phone too


@dataclass
class Settings:
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    stt: SttConfig = field(default_factory=SttConfig)
    wake: WakeConfig = field(default_factory=WakeConfig)
    ai: AiConfig = field(default_factory=AiConfig)
    ui: UiConfig = field(default_factory=UiConfig)
    power: PowerConfig = field(default_factory=PowerConfig)
    performance: PerformanceConfig = field(default_factory=PerformanceConfig)
    profile: ProfileConfig = field(default_factory=ProfileConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    productivity: ProductivityConfig = field(default_factory=ProductivityConfig)
    media: MediaConfig = field(default_factory=MediaConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    io: IoConfig = field(default_factory=IoConfig)
    chat: ChatConfig = field(default_factory=ChatConfig)
    focus: FocusConfig = field(default_factory=FocusConfig)
    dictation: DictationConfig = field(default_factory=DictationConfig)
    phone: PhoneConfig = field(default_factory=PhoneConfig)
    memory_enabled: bool = True
    start_with_windows: bool = False
    version: int = 2  # 2: the search for lyrics is on

    # ---------------------------------------------------------- persistence

    @classmethod
    def path(cls) -> Path:
        return data_dir() / "settings.json"

    @classmethod
    def load(cls) -> "Settings":
        path = cls.path()
        if not path.exists():
            settings = cls()
            settings.ui.language = "en"  # a new install starts in English; "ru" is one choice away (Settings, General)
            settings._migrate_from_nori1()
            settings._pick_recogniser()
            settings.save()
            return settings
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            # Never overwrite an unreadable file: keep it for the user, start from defaults.
            backup = path.with_suffix(f".broken-{int(time.time())}.json")
            shutil.copy2(path, backup)
            log.error("settings unreadable (%s), kept a copy at %s", error, backup)
            return cls()
        if not isinstance(raw, dict):
            backup = path.with_suffix(f".broken-{int(time.time())}.json")
            shutil.copy2(path, backup)
            log.error("settings are not an object, kept a copy at %s", backup)
            return cls()
        return cls._from_dict(raw)

    @classmethod
    def _from_dict(cls, raw: dict) -> "Settings":
        def section(kind, key):
            values = dict(raw.get(key) or {})
            if key == "stt" and values.get("backend") not in ("gigaam", "qwen"):
                # a settings file from the Vosk days: keep the microphone choice, take the new recogniser
                values = {k: v for k, v in values.items() if k in ("input_device", "sensitivity", "diagnostic")}
            known = {k: v for k, v in values.items() if k in kind.__dataclass_fields__}
            return kind(**known)

        top = {k: raw[k] for k in ("memory_enabled", "start_with_windows", "version") if k in raw}
        if not isinstance(top.get("version"), int):
            top["version"] = 1
        settings = cls(
            voice=section(VoiceConfig, "voice"),
            stt=section(SttConfig, "stt"),
            wake=section(WakeConfig, "wake"),
            ai=section(AiConfig, "ai"),
            ui=section(UiConfig, "ui"),
            power=section(PowerConfig, "power"),
            performance=section(PerformanceConfig, "performance"),
            profile=section(ProfileConfig, "profile") if "profile" in raw else ProfileConfig(welcome_done=True),
            calendar=section(CalendarConfig, "calendar"),
            productivity=section(ProductivityConfig, "productivity"),
            media=section(MediaConfig, "media"),
            agent=section(AgentConfig, "agent"),
            io=section(IoConfig, "io"), chat=section(ChatConfig, "chat"), focus=section(FocusConfig, "focus"),
            dictation=section(DictationConfig, "dictation"), phone=section(PhoneConfig, "phone"),
            **top,
        )
        if settings.version < 2:  # "off" was only what the program came with before the user asked for it to be on
            settings.media.lyrics_online, settings.version = True, 2
        repair_paths(settings)
        return settings

    def _pick_recogniser(self) -> None:
        """A first run (no settings file yet): the recogniser that is actually installed. Qwen3-ASR is the one this
        program was tuned on; GigaAM is what remains when only it was installed (setup_models.py asks which)."""
        from .speech import qwen_asr

        if qwen_asr.available(self.stt.qwen_model_path):
            self.stt.backend, self.stt.qwen_language = "qwen", "Russian"

    def _migrate_from_nori1(self) -> None:
        """First run only: carry over NORI 1's local-model choice from nori/.env.

        Reads exactly two non-secret keys. That file also holds API keys; they
        are never read, copied or used - DroneDesk has no cloud providers at all.
        """
        env = APP_DIR.parent / "_archive" / "nori" / ".env"
        if not env.is_file():
            return
        try:
            for line in env.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                key, value = key.strip(), value.strip().strip('"')
                if key == "OLLAMA_MODEL" and value:
                    self.ai.model = value
                elif key == "OLLAMA_BASE_URL" and value.startswith(("http://127.0.0.1", "http://localhost")):
                    self.ai.url = value
        except OSError:
            pass

    def save(self) -> None:
        path = self.path()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
